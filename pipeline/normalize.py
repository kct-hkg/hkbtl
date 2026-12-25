"""Normalize raw Buildings Department CSV into typed Parquet records."""

from __future__ import annotations

import csv
import json
import re
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from pipeline.config import (
    HK_LAT_MAX,
    HK_LAT_MIN,
    HK_LNG_MAX,
    HK_LNG_MIN,
    MAX_VALID_YEAR,
    MIN_VALID_YEAR,
    PROCESSED_DIR,
)

DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


def parse_permit_date(raw: str | None) -> tuple[str | None, int | None, str]:
    """Parse occupation permit date strictly without timezone shifts.

    Returns (normalized_iso_date, permit_year, status) where status is one of:
    'valid', 'missing', 'malformed', 'out_of_range'.
    """
    if raw is None:
        return None, None, "missing"
    s = raw.strip()
    if not s:
        return None, None, "missing"
    m = DATE_RE.match(s)
    if not m:
        return None, None, "malformed"
    y, mo, da = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        parsed = date(y, mo, da)
    except ValueError:
        return None, None, "malformed"
    if not (MIN_VALID_YEAR <= y <= MAX_VALID_YEAR):
        return None, None, "out_of_range"
    return parsed.isoformat(), y, "valid"


def _clean_text(val: str | None) -> str | None:
    if val is None:
        return None
    s = " ".join(val.split())
    return s if s else None


def _parse_coord(val: str | None) -> float | None:
    if val is None:
        return None
    s = val.strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def is_valid_hk_coord(lat: float | None, lng: float | None) -> bool:
    if lat is None or lng is None:
        return False
    return HK_LAT_MIN <= lat <= HK_LAT_MAX and HK_LNG_MIN <= lng <= HK_LNG_MAX


def normalize_bd_csv(
    csv_path: Path,
    output_path: Path = PROCESSED_DIR / "building-records.parquet",
) -> pd.DataFrame:
    """Normalize BD CSV into a clean DataFrame and persist as Parquet."""
    manifest_path = csv_path.parent / "download-manifest.json"
    encoding = "utf-8-sig"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        encoding = manifest.get("encoding", encoding)

    records: list[dict[str, Any]] = []
    skipped_coords = 0
    seen_ids: set[str] = set()
    duplicate_ids = 0

    with csv_path.open("r", encoding=encoding, newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            lat = _parse_coord(row.get("LATITUDE"))
            lng = _parse_coord(row.get("LONGITUDE"))
            if not is_valid_hk_coord(lat, lng):
                skipped_coords += 1
                continue

            source_id = _clean_text(row.get("OBJECTID")) or ""
            block_id = _clean_text(row.get("NSEARCH1_E")) or _clean_text(row.get("NSEARCH1_C"))
            record_id = block_id or f"obj-{source_id}"
            if record_id in seen_ids:
                duplicate_ids += 1
                record_id = f"{record_id}-{source_id}"
            seen_ids.add(record_id)

            raw_date = _clean_text(row.get("NSEARCH3_E")) or _clean_text(row.get("NSEARCH3_C"))
            permit_date, permit_year, date_status = parse_permit_date(raw_date)

            district_en = _clean_text(row.get("SEARCH1_E"))
            district_zh = _clean_text(row.get("SEARCH1_C"))
            if district_zh is None and district_en == "Out Of District":
                district_zh = "分區以外"

            records.append(
                {
                    "id": record_id,
                    "sourceId": source_id,
                    "blockId": block_id,
                    "nameEn": None,
                    "nameZh": None,
                    "addressEn": _clean_text(row.get("ADDRESS_E")),
                    "addressZh": _clean_text(row.get("ADDRESS_C")),
                    "districtEn": district_en,
                    "districtZh": district_zh,
                    "regionEn": _clean_text(row.get("SEARCH2_E")),
                    "regionZh": _clean_text(row.get("SEARCH2_C")),
                    "latitude": lat,
                    "longitude": lng,
                    "permitNumber": _clean_text(row.get("NSEARCH2_E")) or _clean_text(row.get("NSEARCH2_C")),
                    "permitDateRaw": raw_date,
                    "permitDate": permit_date,
                    "permitYear": permit_year,
                    "dateStatus": date_status,
                    "buildingType": _clean_text(row.get("NSEARCH4_E")),
                    "buildingTypeZh": _clean_text(row.get("NSEARCH4_C")),
                    "usageEn": _clean_text(row.get("NSEARCH5_E")),
                    "usageZh": _clean_text(row.get("NSEARCH5_C")),
                    "heightMeters": None,
                    "baseElevation": None,
                    "roofElevation": None,
                    "storeys": None,
                    "footprintId": None,
                    "matchMethod": "unmatched",
                    "matchConfidence": "unknown",
                }
            )

    df = pd.DataFrame(records)
    # Enforce nullable integer dtype for permitYear so NaN never turns into 0 or 1970
    df["permitYear"] = pd.array(df["permitYear"], dtype="Int64")
    df["storeys"] = pd.array(df["storeys"], dtype="Int64")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(output_path, index=False)

    dated = int(df["permitYear"].notna().sum())
    print(
        f"[normalize] {len(df):,} records saved ({dated:,} dated, {len(df) - dated:,} undated, "
        f"{skipped_coords} invalid-coord skipped, {duplicate_ids} dup-id resolved) → {output_path}"
    )
    return df
