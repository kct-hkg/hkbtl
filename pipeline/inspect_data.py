"""Profile raw Buildings Department CSV and generate data-profile.json + DATA_QUALITY.md."""

from __future__ import annotations

import csv
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pipeline.config import (
    DOCS_DIR,
    HK_LAT_MAX,
    HK_LAT_MIN,
    HK_LNG_MAX,
    HK_LNG_MIN,
    MAX_VALID_YEAR,
    MIN_VALID_YEAR,
    RAW_BD_DIR,
    REPORTS_DIR,
)

DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


def _parse_float(value: str | None) -> float | None:
    if value is None:
        return None
    s = value.strip()
    if not s:
        return None
    try:
        num = float(s)
    except ValueError:
        return None
    return num


def profile_bd_csv(
    csv_path: Path,
    report_path: Path = REPORTS_DIR / "data-profile.json",
    quality_doc_path: Path = DOCS_DIR / "DATA_QUALITY.md",
) -> dict[str, Any]:
    """Read raw BD CSV and compute exact verified data quality metrics."""
    manifest_path = csv_path.parent / "download-manifest.json"
    manifest: dict[str, Any] = {}
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    encoding = manifest.get("encoding", "utf-8-sig")

    total = 0
    valid_coords = 0
    missing_coords = 0
    out_of_bounds_coords = 0
    valid_dates = 0
    missing_dates = 0
    malformed_dates = 0
    future_or_invalid_years = 0
    malformed_samples: list[str] = []

    years: list[int] = []
    block_ids: list[str] = []
    permit_numbers: list[str] = []
    coord_pairs: Counter[tuple[float, float]] = Counter()
    districts: Counter[str] = Counter()
    regions: Counter[str] = Counter()
    building_types: Counter[str] = Counter()
    building_usages: Counter[str] = Counter()

    lats: list[float] = []
    lngs: list[float] = []
    headers: list[str] = []
    sample_rows: list[dict[str, str]] = []

    with csv_path.open("r", encoding=encoding, newline="") as fh:
        reader = csv.DictReader(fh)
        headers = list(reader.fieldnames or [])
        for row in reader:
            total += 1
            if len(sample_rows) < 5:
                sample_rows.append(dict(row))

            lat = _parse_float(row.get("LATITUDE"))
            lng = _parse_float(row.get("LONGITUDE"))
            if lat is None or lng is None:
                missing_coords += 1
            elif HK_LAT_MIN <= lat <= HK_LAT_MAX and HK_LNG_MIN <= lng <= HK_LNG_MAX:
                valid_coords += 1
                lats.append(lat)
                lngs.append(lng)
                coord_pairs[(round(lat, 6), round(lng, 6))] += 1
            else:
                out_of_bounds_coords += 1

            raw_date = (row.get("NSEARCH3_E") or "").strip()
            if not raw_date:
                missing_dates += 1
            else:
                m = DATE_RE.match(raw_date)
                if not m:
                    malformed_dates += 1
                    if len(malformed_samples) < 10:
                        malformed_samples.append(raw_date)
                else:
                    y, mo, da = int(m.group(1)), int(m.group(2)), int(m.group(3))
                    if MIN_VALID_YEAR <= y <= MAX_VALID_YEAR and 1 <= mo <= 12 and 1 <= da <= 31:
                        valid_dates += 1
                        years.append(y)
                    else:
                        future_or_invalid_years += 1
                        if len(malformed_samples) < 10:
                            malformed_samples.append(raw_date)

            bid = (row.get("NSEARCH1_E") or "").strip()
            if bid:
                block_ids.append(bid)
            pno = (row.get("NSEARCH2_E") or "").strip()
            if pno:
                permit_numbers.append(pno)

            districts[(row.get("SEARCH1_E") or "Unknown").strip() or "Unknown"] += 1
            regions[(row.get("SEARCH2_E") or "Unknown").strip() or "Unknown"] += 1
            building_types[(row.get("NSEARCH4_E") or "Unknown").strip() or "Unknown"] += 1
            building_usages[(row.get("NSEARCH5_E") or "Unknown").strip() or "Unknown"] += 1

    unique_block_ids = len(set(block_ids))
    colocated_coords = sum(1 for c in coord_pairs.values() if c > 1)
    colocated_records = sum(c for c in coord_pairs.values() if c > 1)

    profile: dict[str, Any] = {
        "source": "Buildings Department (BDBIAR)",
        "profiledAt": datetime.now(timezone.utc).isoformat(),
        "downloadedAt": manifest.get("downloadedAt"),
        "encoding": encoding,
        "csvFile": csv_path.name,
        "headers": headers,
        "totalRecords": total,
        "validCoordinates": valid_coords,
        "missingCoordinates": missing_coords,
        "outOfBoundsCoordinates": out_of_bounds_coords,
        "validPermitDates": valid_dates,
        "missingPermitDates": missing_dates,
        "malformedPermitDates": malformed_dates,
        "futureOrInvalidYears": future_or_invalid_years,
        "malformedDateSamples": malformed_samples,
        "earliestPermitYear": min(years) if years else None,
        "latestPermitYear": max(years) if years else None,
        "uniqueBlockIds": unique_block_ids,
        "duplicateBlockIds": len(block_ids) - unique_block_ids,
        "uniquePermitNumbers": len(set(permit_numbers)),
        "colocatedCoordinateGroups": colocated_coords,
        "colocatedRecords": colocated_records,
        "buildingTypes": dict(building_types.most_common()),
        "buildingUsages": dict(building_usages.most_common()),
        "regions": dict(regions.most_common()),
        "districts": dict(districts.most_common()),
        "coordinateBounds": {
            "minLat": min(lats) if lats else None,
            "maxLat": max(lats) if lats else None,
            "minLng": min(lngs) if lngs else None,
            "maxLng": max(lngs) if lngs else None,
        },
        "sampleRecords": sample_rows[:3],
    }

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(profile, indent=2, ensure_ascii=False), encoding="utf-8")

    # Write human-readable DATA_QUALITY.md
    _write_quality_markdown(profile, quality_doc_path)
    print(
        f"[profile] {total:,} records | {valid_coords:,} valid coords | "
        f"{valid_dates:,} dated ({profile['earliestPermitYear']}–{profile['latestPermitYear']}) | "
        f"{missing_dates:,} undated → {report_path}"
    )
    return profile


def _write_quality_markdown(profile: dict[str, Any], path: Path) -> None:
    def _table(mapping: dict[str, int]) -> str:
        lines = ["| Category | Records |", "| --- | ---: |"]
        for k, v in mapping.items():
            lines.append(f"| {k} | {v:,} |")
        return "\n".join(lines)

    bounds = profile["coordinateBounds"]
    md = f"""# Data Quality Report — Buildings Department (`BDBIAR`)

Generated automatically by `pipeline/inspect_data.py` on `{profile['profiledAt']}`.

## Summary Metrics

| Metric | Value |
| --- | ---: |
| Source CSV | `{profile['csvFile']}` |
| Detected encoding | `{profile['encoding']}` |
| Downloaded at | `{profile['downloadedAt']}` |
| Total records | {profile['totalRecords']:,} |
| Valid HK WGS84 coordinates | {profile['validCoordinates']:,} |
| Missing coordinates | {profile['missingCoordinates']:,} |
| Out-of-bounds coordinates | {profile['outOfBoundsCoordinates']:,} |
| Valid `YYYY-MM-DD` permit dates | {profile['validPermitDates']:,} |
| Missing permit dates | {profile['missingPermitDates']:,} |
| Malformed permit dates | {profile['malformedPermitDates']:,} |
| Future / invalid years | {profile['futureOrInvalidYears']:,} |
| Earliest permit year | {profile['earliestPermitYear']} |
| Latest permit year | {profile['latestPermitYear']} |
| Unique Block IDs (`NSEARCH1_E`) | {profile['uniqueBlockIds']:,} |
| Duplicate Block IDs | {profile['duplicateBlockIds']:,} |
| Unique permit numbers (`NSEARCH2_E`) | {profile['uniquePermitNumbers']:,} |
| Co-located coordinate groups (rounded 1e-6°) | {profile['colocatedCoordinateGroups']:,} ({profile['colocatedRecords']:,} records) |

## Coordinate Bounds (WGS84)

- Latitude: `{bounds['minLat']}` to `{bounds['maxLat']}`
- Longitude: `{bounds['minLng']}` to `{bounds['maxLng']}`

## Building Types (`NSEARCH4_E`)

{_table(profile['buildingTypes'])}

## Building Usages (`NSEARCH5_E`)

{_table(profile['buildingUsages'])}

## Regions (`SEARCH2_E`)

{_table(profile['regions'])}

## Districts (`SEARCH1_E`)

{_table(profile['districts'])}

## Observed Caveats

- Missing permit dates (`{profile['missingPermitDates']:,}` records, `{profile['missingPermitDates'] / max(profile['totalRecords'], 1) * 100:.2f}%`) are preserved as `null` and excluded from timeline playback unless the user enables the "Show unknown age" toggle.
- `NSEARCH1_E` is a 7-digit unique Block ID per row; it is NOT directly interchangeable with Lands Department's 10-digit `BuildingID`.
- Co-located records often occur where a tower and podium share a parcel centroid or multiple wings share a permit. Spatial matching handles these explicitly.
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(md, encoding="utf-8")


if __name__ == "__main__":
    csv_files = sorted(RAW_BD_DIR.glob("*.csv"))
    if not csv_files:
        raise SystemExit("No BD CSV found. Run download stage first.")
    profile_bd_csv(csv_files[0])
