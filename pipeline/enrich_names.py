"""Enrich building records with current RVD names, 2020-2026 rename history, and stale-podium fixes."""

from __future__ import annotations

import json
import re
import unicodedata
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd
import requests

from pipeline.config import (
    CRS_HK1980,
    HISTORICAL_ARCHIVE_GET_URL,
    HISTORICAL_ARCHIVE_LIST_URL,
    HTTP_TIMEOUT_S,
    HTTP_USER_AGENT,
    PROCESSED_DIR,
    RAW_RVD_DIR,
    REPORTS_DIR,
    RVD_ARCHIVE_START,
    RVD_NT_ARCHIVE_KEY,
    RVD_NT_URL,
    RVD_URBAN_ARCHIVE_KEY,
    RVD_URBAN_URL,
)

STREET_ABBR = {
    "STREET": "ST",
    "ROAD": "RD",
    "AVENUE": "AVE",
    "LANE": "LN",
    "PATH": "PATH",
    "DRIVE": "DR",
    "COURT": "CT",
    "SQUARE": "SQ",
    "PLACE": "PL",
    "TERRACE": "TER",
    "CRESCENT": "CRES",
    "CIRCUIT": "CIR",
    "BOULEVARD": "BLVD",
    "PROMENADE": "PROM",
    "CENTRAL": "C",
    "EAST": "E",
    "WEST": "W",
    "NORTH": "N",
    "SOUTH": "S",
}

ZH_ADDR_RE = re.compile(
    r"([\u4e00-\u9fff]{2,12}(?:道[東西南北中]?|街[東西南北中]?|路[東西南北中]?|里|坊|徑|廣場|圍|台|臺|軒|巷|彎|涌|堤|坪|山道|公路|馬路))"
    r"(\d+[A-Za-z]?(?:[-/&]\d+[A-Za-z]?)?號)"
)

EN_ADDR_RE = re.compile(
    r"\b(\d+[A-Z]?(?:[-/&]\d+[A-Z]?)?)\s+"
    r"([A-Z0-9\s']+?\b(?:ST|RD|AVE|LN|DR|PL|SQ|TER|CRES|PATH|WAY|WALK|RISE|ROW|LINK|VIEW|BAY|PARADE|QUEENSWAY)(?:\s+[CEWNS])?)\b"
)

BD_NOISE_EN_RE = re.compile(
    r"^(?:LOT\b|NKIL\b|IL\b|KIL\b|RBL\b|SIL\b|DD\b|STT\b|BLOCK\b|BLK\b|PHASE\b|TOWER\b|"
    r"KWUN TONG|KOWLOON|HONG KONG|NEW TERRITORIES|LANTAU|TSUEN WAN|SHA TIN|SHATIN|"
    r"YUEN LONG|TUEN MUN|FANLING|SHEUNG SHUI|TAI PO|SAI KUNG|TSING YI|KWAI CHUNG|"
    r"NORTH POINT|WAN CHAI|CENTRAL|ADMIRALTY|CAUSEWAY BAY|MONG KOK|TSIM SHA TSUI|"
    r"FORMERLY\b|SITE\b|PORTION\b|SUB-?STATION|PUMPING STATION|PUBLIC TOILET|REFUSE COLLECTION)"
)

BD_NOISE_ZH_RE = re.compile(
    r"(?:丈量約份|地段|短期租約|電力支站|變電站|垃圾站|公廁|泵房|香港|九龍|新界|大嶼山)"
)


def normalize_name_key(text: str | None) -> str:
    """Normalize name for comparison so case/punctuation/fullwidth differences aren't flagged as renames."""
    if not text:
        return ""
    s = unicodedata.normalize("NFKC", str(text)).upper()
    s = re.sub(r"[^A-Z0-9\u4e00-\u9fff]+", "", s)
    return s


_BD_ABBR_EXPAND = {
    "BLK": "BLOCK",
    "BLDG": "BUILDING",
    "HSE": "HOUSE",
    "CT": "COURT",
    "CTR": "CENTRE",
    "CENTER": "CENTRE",
    "RD": "ROAD",
    "ST": "STREET",
    "AVE": "AVENUE",
    "LN": "LANE",
    "GDN": "GARDEN",
    "GDNS": "GARDENS",
    "IND": "INDUSTRIAL",
    "INDL": "INDUSTRIAL",
    "COMM": "COMMERCIAL",
    "COMML": "COMMERCIAL",
    "MANS": "MANSION",
    "EST": "ESTATE",
    "PL": "PLACE",
    "SQ": "SQUARE",
    "TER": "TERRACE",
    "DR": "DRIVE",
    "MKT": "MARKET",
    "TWR": "TOWER",
}


def normalize_bd_compare_key(text: str | None) -> str:
    """Normalize name aggressively for bd-record vs canonical comparison (suppresses BLK/CT/RD/第1座 noise)."""
    if not text:
        return ""
    s = unicodedata.normalize("NFKC", str(text)).upper()
    # Strip trailing block / tower suffixes in EN & ZH
    s = re.sub(r"\b(?:BLK|BLOCK|TOWER|TWR|PHASE)\s*(?:NO\.?\s*)?(?:[0-9]+|[A-Z]|ONE|TWO|THREE|FOUR|FIVE|SIX|SEVEN|EIGHT|NINE|TEN|I|II|III|IV|V)\b", " ", s)
    s = re.sub(r"(?:第?[0-9A-Za-z一二三四五六七八九十]+座|第[一二三四五六七八九十0-9]+期)", "", s)
    tokens = re.split(r"[^A-Z0-9\u4e00-\u9fff]+", s)
    expanded = [_BD_ABBR_EXPAND.get(t, t) for t in tokens if t]
    return "".join(expanded)


def is_all_caps_name(name: Any) -> bool:
    if not isinstance(name, str) or not name:
        return False
    letters = [c for c in name if c.isalpha()]
    return bool(letters) and name == name.upper()


def _parse_year_from_datestamp(val: Any) -> int | None:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    m = re.search(r"\b(19\d{2}|20\d{2})\b", str(val))
    return int(m.group(1)) if m else None


def normalize_addr_zh(text: str | None) -> str:
    if not text:
        return ""
    s = unicodedata.normalize("NFKC", str(text))
    s = re.sub(r"\s+", "", s).replace("至", "-")
    m = ZH_ADDR_RE.search(s)
    if not m:
        return ""
    return (m.group(1) + m.group(2).replace("/", "-").replace("&", "-")).upper()


def normalize_addr_en(text: str | None) -> str:
    if not text:
        return ""
    s = unicodedata.normalize("NFKC", str(text)).upper()
    s = s.replace(".", " ").replace(",", " ")
    s = re.sub(r"\bUPPER FLOORS?\s*:", " ", s)
    s = re.sub(r"\bGROUND FLOOR\s*:", " ", s)
    tokens = [STREET_ABBR.get(t, t) for t in re.split(r"\s+", s) if t]
    joined = " ".join(tokens)
    # Use last match when "GROUND FLOOR: ... UPPER FLOORS: ..." prefixes exist, else first
    matches = list(EN_ADDR_RE.finditer(joined))
    if not matches:
        return ""
    m = matches[-1] if "UPPER" in str(text).upper() else matches[0]
    num = m.group(1).replace("/", "-").replace("&", "-")
    st = re.sub(r"\s+", " ", m.group(2)).strip()
    return f"{num} {st}"


def extract_bd_legacy_name_en(address_en: str | None) -> str | None:
    """Extract embedded building name after stripping street+number prefix in BD ADDRESS_E."""
    if not address_en:
        return None
    raw = unicodedata.normalize("NFKC", str(address_en)).strip()
    # Remove parenthetical notes like (FORMERLY KNOWN AS 7-14)
    cleaned = re.sub(r"\([^)]*\)", " ", raw)
    # Expand tokens while keeping positions simple by scanning for street token
    upper = cleaned.upper().replace(".", " ").replace(",", " ")
    tokens = upper.split()
    norm_tokens = [STREET_ABBR.get(t, t) for t in tokens]
    joined = " ".join(norm_tokens)
    m = EN_ADDR_RE.search(joined)
    if not m:
        return None
    # Trailing portion after matched street+number
    remainder = joined[m.end():].strip(" -/,:")
    # Strip trailing/leading noise words
    remainder = re.sub(r"\s+", " ", remainder).strip()
    # Require meaningful length and exclude lot/district/generic suffixes
    if len(remainder) < 4:
        return None
    if not any(c.isalpha() for c in remainder):
        return None
    if BD_NOISE_EN_RE.search(remainder):
        return None
    # Exclude if remainder starts with another street number right away (multi-frontage address only)
    if re.match(r"^\d+[A-Z]?(?:[-/&]\d+[A-Z]?)?\s+(?:[A-Z]+\s+){1,3}(?:ST|RD|AVE|LN|DR|PL|SQ|TER|CRES|PATH|WAY)$", remainder):
        return None
    # Reject bare building/phase codes like "BLK A" or "PHASE 1"
    if re.match(r"^(?:BLK|BLOCK|TOWER|PHASE|NO|UNIT)\s*[A-Z0-9-]+$", remainder):
        return None
    return remainder


def extract_bd_legacy_name_zh(address_zh: str | None) -> str | None:
    """Extract embedded Chinese building name after stripping street+number prefix in BD ADDRESS_C."""
    if not address_zh:
        return None
    raw = unicodedata.normalize("NFKC", str(address_zh)).strip()
    raw = re.sub(r"\([^)]*\)", "", raw)
    m = ZH_ADDR_RE.search(raw)
    if not m:
        return None
    remainder = raw[m.end():].strip(" 　,-、")
    remainder = re.sub(r"\s+", " ", remainder).strip()
    if len(remainder) < 2:
        return None
    if BD_NOISE_ZH_RE.search(remainder):
        return None
    # Reject bare block/street suffixes like "A座" or "第1座"
    if re.match(r"^(?:第?[0-9A-Za-z一二三四五六七八九十]+座|平台)$", remainder):
        return None
    # Require at least one CJK character
    if not re.search(r"[\u4e00-\u9fff]", remainder):
        return None
    return remainder


def parse_rvd_xml(xml_bytes: bytes) -> list[dict[str, str]]:
    """Parse an RVD Names of Buildings XML snapshot into flat record dicts."""
    root = ET.fromstring(xml_bytes)
    rows: list[dict[str, str]] = []
    for rec in root.findall("Record"):
        rows.append({el.tag: (el.text or "").strip() for el in rec})
    return rows


def _rvd_row_name(row: dict[str, str]) -> tuple[str | None, str | None]:
    ne = " ".join(x for x in [row.get("EnglishBuildingName1"), row.get("EnglishBuildingName2"), row.get("EnglishBuildingName3")] if x).strip()
    nt = "".join(x for x in [row.get("ChineseBuildingName1"), row.get("ChineseBuildingName2"), row.get("ChineseBuildingName3")] if x).strip()
    return (ne or None), (nt or None)


def index_rvd_snapshot(rows: list[dict[str, str]]) -> tuple[dict[tuple[str, int], tuple[str | None, str | None]], dict[tuple[str, int], tuple[str | None, str | None]]]:
    """Index unambiguous (addr_key, YearBuild) -> (nameEn, nameZh) maps for ZH and EN."""
    zh_cands: dict[tuple[str, int], list[tuple[str | None, str | None]]] = defaultdict(list)
    en_cands: dict[tuple[str, int], list[tuple[str | None, str | None]]] = defaultdict(list)

    for r in rows:
        yr_str = (r.get("YearBuild") or "").strip()
        if not yr_str.isdigit():
            continue
        yr = int(yr_str)
        ne, nt = _rvd_row_name(r)
        if not (ne or nt):
            continue
        for col in ("ChineseAddress1", "ChineseAddress2", "ChineseAddress3"):
            kz = normalize_addr_zh(r.get(col))
            if kz:
                zh_cands[(kz, yr)].append((ne, nt))
        for col in ("EnglishAddress1", "EnglishAddress2", "EnglishAddress3"):
            ke = normalize_addr_en(r.get(col))
            if ke:
                en_cands[(ke, yr)].append((ne, nt))

    def _keep_unambiguous(cands: dict[tuple[str, int], list[tuple[str | None, str | None]]]) -> dict[tuple[str, int], tuple[str | None, str | None]]:
        out: dict[tuple[str, int], tuple[str | None, str | None]] = {}
        for k, vals in cands.items():
            uniq = {(normalize_name_key(ne), normalize_name_key(nt)): (ne, nt) for ne, nt in vals}
            if len(uniq) == 1:
                out[k] = next(iter(uniq.values()))
        return out

    return _keep_unambiguous(zh_cands), _keep_unambiguous(en_cands)


def compute_rvd_history(
    snapshots: list[tuple[str, list[dict[str, str]]]],
) -> tuple[
    dict[tuple[str, int], tuple[str | None, str | None]],
    dict[tuple[str, int], tuple[str | None, str | None]],
    dict[tuple[str, int], list[dict[str, Any]]],
    dict[tuple[str, int], list[dict[str, Any]]],
]:
    """Diff chronological RVD snapshots to build current name maps and former name histories.

    snapshots: list of (label_year_str, rows) ordered oldest -> newest (last is current).
    """
    if not snapshots:
        return {}, {}, {}, {}

    indexed: list[tuple[str, dict[tuple[str, int], tuple[str | None, str | None]], dict[tuple[str, int], tuple[str | None, str | None]]]] = []
    for label, rows in snapshots:
        zh_idx, en_idx = index_rvd_snapshot(rows)
        indexed.append((label, zh_idx, en_idx))

    _, cur_zh, cur_en = indexed[-1]

    def _diff_lang(idx_pos: int, current_map: dict[tuple[str, int], tuple[str | None, str | None]]) -> dict[tuple[str, int], list[dict[str, Any]]]:
        hist: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
        for key, (cur_ne, cur_nt) in current_map.items():
            cur_norm = (normalize_name_key(cur_ne), normalize_name_key(cur_nt))
            seen_years: dict[tuple[str, str], dict[str, Any]] = {}
            for label, zh_idx, en_idx in indexed[:-1]:
                snap_map = zh_idx if idx_pos == 0 else en_idx
                old = snap_map.get(key)
                if not old:
                    continue
                old_ne, old_nt = old
                old_norm = (normalize_name_key(old_ne), normalize_name_key(old_nt))
                # Skip if both EN and ZH normalize to the exact same strings (formatting-only difference)
                if old_norm == cur_norm:
                    continue
                # Also skip if EN matches and only one side was empty
                if old_norm[0] and old_norm[0] == cur_norm[0] and (not old_norm[1] or not cur_norm[1]):
                    continue
                if old_norm[1] and old_norm[1] == cur_norm[1] and (not old_norm[0] or not cur_norm[0]):
                    continue
                yr = label[:4]
                if old_norm not in seen_years:
                    seen_years[old_norm] = {"nameEn": old_ne, "nameZh": old_nt, "years": [yr]}
                else:
                    if yr not in seen_years[old_norm]["years"]:
                        seen_years[old_norm]["years"].append(yr)
            for rec in seen_years.values():
                ys = sorted(rec["years"])
                period = ys[0] if len(ys) == 1 else f"{ys[0]}–{ys[-1]}"
                hist[key].append(
                    {
                        "nameEn": rec["nameEn"],
                        "nameZh": rec["nameZh"],
                        "period": period,
                        "source": "rvd-archive",
                    }
                )
        return hist

    return cur_zh, cur_en, _diff_lang(0, cur_zh), _diff_lang(1, cur_en)


def _select_yearly_timestamps(timestamps: list[str]) -> list[str]:
    """Select earliest snapshot per calendar year to keep archive downloads compact and clean."""
    by_year: dict[str, str] = {}
    for ts in sorted(timestamps):
        yr = ts[:4]
        if yr not in by_year:
            by_year[yr] = ts
    return [by_year[y] for y in sorted(by_year.keys())]


def download_rvd_snapshots(
    force: bool = False,
    output_dir: Path = RAW_RVD_DIR,
) -> tuple[list[tuple[str, list[dict[str, str]]]], dict[str, Any]]:
    """Download & cache current RVD XMLs plus one archived snapshot per year (2020-present)."""
    output_dir.mkdir(parents=True, exist_ok=True)
    archive_dir = output_dir / "archive"
    archive_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / "rvd-manifest.json"
    headers = {"User-Agent": HTTP_USER_AGENT}

    def _fetch_bytes(url: str, dest: Path) -> bytes | None:
        if not force and dest.is_file() and dest.stat().st_size > 1000:
            return dest.read_bytes()
        try:
            r = requests.get(url, headers=headers, timeout=HTTP_TIMEOUT_S)
            r.raise_for_status()
            if len(r.content) < 1000 or b"<Record" not in r.content[:2000]:
                raise ValueError(f"Unexpected XML payload from {url}")
            dest.write_bytes(r.content)
            return r.content
        except Exception as exc:  # noqa: BLE001
            print(f"[enrich] Warning: failed to fetch {url}: {exc}")
            if dest.is_file() and dest.stat().st_size > 1000:
                return dest.read_bytes()
            return None

    # 1. Current files
    cur_urban_bytes = _fetch_bytes(RVD_URBAN_URL, output_dir / "bnb-u-current.xml")
    cur_nt_bytes = _fetch_bytes(RVD_NT_URL, output_dir / "bnb-nt-current.xml")
    if not cur_urban_bytes and not cur_nt_bytes:
        raise RuntimeError("Could not download current RVD Names of Buildings XML files.")

    current_rows: list[dict[str, str]] = []
    if cur_urban_bytes:
        current_rows.extend(parse_rvd_xml(cur_urban_bytes))
    if cur_nt_bytes:
        current_rows.extend(parse_rvd_xml(cur_nt_bytes))

    # 2. Archived snapshots (one earliest per year; API rejects today/future end dates)
    today_str = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y%m%d")
    archive_by_year: dict[str, list[dict[str, str]]] = defaultdict(list)
    archive_meta: dict[str, list[str]] = {"urban": [], "nt": []}
    archive_failures = 0

    for label, archive_key in (("urban", RVD_URBAN_ARCHIVE_KEY), ("nt", RVD_NT_ARCHIVE_KEY)):
        try:
            resp = requests.get(
                HISTORICAL_ARCHIVE_LIST_URL,
                params={"url": archive_key, "start": RVD_ARCHIVE_START, "end": today_str},
                headers=headers,
                timeout=30,
            )
            resp.raise_for_status()
            timestamps = _select_yearly_timestamps(resp.json().get("timestamps", []))
        except Exception as exc:  # noqa: BLE001
            print(f"[enrich] Warning: failed to list archive versions for {label}: {exc}")
            timestamps = []

        for ts in timestamps:
            dest = archive_dir / f"{label}-{ts}.xml"
            b = _fetch_bytes(
                f"{HISTORICAL_ARCHIVE_GET_URL}?url={requests.utils.quote(archive_key, safe='')}&time={ts}",
                dest,
            )
            if b:
                try:
                    archive_by_year[ts[:4]].extend(parse_rvd_xml(b))
                    archive_meta[label].append(ts)
                except ET.ParseError as exc:
                    print(f"[enrich] Warning: XML parse failed for {dest.name}: {exc}")
                    archive_failures += 1
            else:
                archive_failures += 1

    snapshots: list[tuple[str, list[dict[str, str]]]] = [
        (yr, archive_by_year[yr]) for yr in sorted(archive_by_year.keys())
    ]
    snapshots.append(("current", current_rows))

    meta = {
        "downloadedAt": datetime.now(timezone.utc).isoformat(),
        "currentRecordCount": len(current_rows),
        "urbanCurrentUrl": RVD_URBAN_URL,
        "ntCurrentUrl": RVD_NT_URL,
        "archiveYears": sorted(archive_by_year.keys()),
        "archiveTimestamps": archive_meta,
        "archiveFailures": archive_failures,
    }
    manifest_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        f"[enrich] Loaded RVD current ({len(current_rows):,} rows) + "
        f"{len(archive_by_year)} archive year(s) ({', '.join(sorted(archive_by_year.keys()))})"
    )
    return snapshots, meta


def fix_stale_podium_names(
    footprints_gdf: gpd.GeoDataFrame,
) -> tuple[gpd.GeoDataFrame, dict[str, list[dict[str, Any]]], int]:
    """Override stale ALL-CAPS LandsD Podium names using intersecting mixed-case Tower names."""
    fps = footprints_gdf.copy()
    podium_former: dict[str, list[dict[str, Any]]] = {}
    if len(fps) == 0 or "blockType" not in fps.columns:
        return fps, podium_former, 0

    fps_proj = fps.to_crs(CRS_HK1980)
    is_podium = fps["blockType"].astype(str).str.strip().str.lower() == "podium"
    is_tower = fps["blockType"].astype(str).str.strip().str.lower() == "tower"

    # Candidate towers: named with mixed-case English name (actively maintained by LandsD)
    tower_mask = is_tower & fps["nameEn"].notna() & (~fps["nameEn"].apply(is_all_caps_name))
    podium_mask = is_podium & (fps["nameEn"].isna() | fps["nameEn"].apply(is_all_caps_name))

    towers = fps_proj[tower_mask][["footprintId", "nameEn", "nameZh", "geometry"]]
    podiums = fps_proj[podium_mask][["footprintId", "nameEn", "nameZh", "geometry"]]

    if len(towers) == 0 or len(podiums) == 0:
        return fps, podium_former, 0

    hits = gpd.sjoin(podiums, towers, how="inner", predicate="intersects", lsuffix="pod", rsuffix="tow")
    fixed = 0

    for pod_idx, grp in hits.groupby(level=0):
        pod_fid = str(fps.at[pod_idx, "footprintId"])
        old_en = None if pd.isna(fps.at[pod_idx, "nameEn"]) else str(fps.at[pod_idx, "nameEn"]).strip()
        old_zh = None if pd.isna(fps.at[pod_idx, "nameZh"]) else str(fps.at[pod_idx, "nameZh"]).strip()

        # Check unique tower names intersecting this podium
        uniq_towers = {}
        for _, hr in grp.iterrows():
            t_en = None if pd.isna(hr["nameEn_tow"]) else str(hr["nameEn_tow"]).strip()
            t_zh = None if pd.isna(hr["nameZh_tow"]) else str(hr["nameZh_tow"]).strip()
            k = (normalize_name_key(t_en), normalize_name_key(t_zh))
            if k[0]:
                uniq_towers[k] = (t_en, t_zh)

        # Only override when intersecting named Towers agree on ONE canonical name
        if len(uniq_towers) != 1:
            continue
        new_en, new_zh = next(iter(uniq_towers.values()))
        new_key_en = normalize_name_key(new_en)
        old_key_en = normalize_name_key(old_en)

        # Record former name if podium actually had a different building name
        if old_en and old_key_en and old_key_en != new_key_en:
            podium_former[pod_fid] = [
                {
                    "nameEn": old_en,
                    "nameZh": old_zh,
                    "period": None,
                    "source": "landsd-podium",
                }
            ]
        fps.at[pod_idx, "nameEn"] = new_en
        if new_zh:
            fps.at[pod_idx, "nameZh"] = new_zh
        fixed += 1

    print(f"[enrich] Fixed {fixed:,} stale/blank LandsD podium names ({len(podium_former):,} renamed from Tower)")
    return fps, podium_former, fixed


def _dedupe_former_names(
    entries: list[dict[str, Any]],
    current_en: str | None,
    current_zh: str | None,
) -> list[dict[str, Any]]:
    cur_en_k = normalize_name_key(current_en)
    cur_zh_k = normalize_name_key(current_zh)
    cur_pair = (cur_en_k, cur_zh_k)

    out: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    # Priority order: rvd-archive (has dates!) > landsd-podium > bd-record
    src_priority = {"rvd-archive": 0, "landsd-podium": 1, "bd-record": 2}
    ordered = sorted(entries, key=lambda e: (src_priority.get(e.get("source", ""), 9), 0 if e.get("period") else 1))

    for e in ordered:
        en = (e.get("nameEn") or "").strip() or None
        zh = (e.get("nameZh") or "").strip() or None
        ek = normalize_name_key(en)
        zk = normalize_name_key(zh)
        if not ek and not zk:
            continue
        # Exclude if it matches current canonical name
        if (ek, zk) == cur_pair:
            continue
        if ek and cur_en_k and ek == cur_en_k and (not zk or not cur_zh_k or zk == cur_zh_k):
            continue
        if zk and cur_zh_k and zk == cur_zh_k and (not ek or not cur_en_k or ek == cur_en_k):
            continue
        # Also exclude if English matches current English even if Chinese differs slightly? No, keep if Chinese changed cleanly.
        sig = f"{ek}|{zk}"
        if sig in seen_keys or (ek and ek in seen_keys and not zk) or (zk and zk in seen_keys and not ek):
            continue
        seen_keys.add(sig)
        if ek:
            seen_keys.add(ek)
        if zk:
            seen_keys.add(zk)
        out.append(
            {
                "nameEn": en,
                "nameZh": zh,
                "period": e.get("period"),
                "source": e.get("source"),
            }
        )
    return out


def enrich_building_names(
    records_df: pd.DataFrame,
    footprints_gdf: gpd.GeoDataFrame | None = None,
    snapshots: list[tuple[str, list[dict[str, str]]]] | None = None,
    rvd_meta: dict[str, Any] | None = None,
    force_download: bool = False,
    output_records_parquet: Path = PROCESSED_DIR / "matched-buildings.parquet",
    output_footprints_parquet: Path = PROCESSED_DIR / "matched-footprints.parquet",
    report_path: Path = REPORTS_DIR / "name-enrichment-report.json",
) -> tuple[pd.DataFrame, gpd.GeoDataFrame | None, dict[str, Any]]:
    """Enrich BD records and matched LandsD footprints with current RVD names and former names."""
    if snapshots is None:
        snapshots, rvd_meta = download_rvd_snapshots(force=force_download)

    cur_zh, cur_en, hist_zh, hist_en = compute_rvd_history(snapshots)

    records = records_df.copy().reset_index(drop=True)
    if "nameSource" not in records.columns:
        records["nameSource"] = None
    if "formerNamesJson" not in records.columns:
        records["formerNamesJson"] = None

    fps = footprints_gdf.copy() if footprints_gdf is not None else None
    podium_former_by_fid: dict[str, list[dict[str, Any]]] = {}
    stale_podiums_fixed = 0
    fp_datestamp_year: dict[str, int | None] = {}
    fp_orig_name: dict[str, tuple[str | None, str | None]] = {}

    fp_fixed_name: dict[str, tuple[str | None, str | None]] = {}
    if fps is not None and len(fps) > 0:
        for fid_val, ds_val, ne_val, nt_val in zip(
            fps["footprintId"].astype(str).tolist(),
            fps["dateStamp"].tolist() if "dateStamp" in fps.columns else [None] * len(fps),
            fps["nameEn"].tolist() if "nameEn" in fps.columns else [None] * len(fps),
            fps["nameZh"].tolist() if "nameZh" in fps.columns else [None] * len(fps),
        ):
            fp_datestamp_year[fid_val] = _parse_year_from_datestamp(ds_val)
            fp_orig_name[fid_val] = (
                None if pd.isna(ne_val) else str(ne_val).strip(),
                None if pd.isna(nt_val) else str(nt_val).strip(),
            )
        fps, podium_former_by_fid, stale_podiums_fixed = fix_stale_podium_names(fps)
        for fid_val, ne_val, nt_val in zip(
            fps["footprintId"].astype(str).tolist(),
            fps["nameEn"].tolist() if "nameEn" in fps.columns else [None] * len(fps),
            fps["nameZh"].tolist() if "nameZh" in fps.columns else [None] * len(fps),
        ):
            fp_fixed_name[fid_val] = (
                None if pd.isna(ne_val) else str(ne_val).strip(),
                None if pd.isna(nt_val) else str(nt_val).strip(),
            )

    rvd_matched_count = 0
    records_with_former = 0
    rvd_archive_former_count = 0
    bd_legacy_former_count = 0
    podium_former_applied = 0

    for i in range(len(records)):
        yr_val = records.at[i, "permitYear"]
        yr = None if pd.isna(yr_val) else int(yr_val)

        addr_zh = None if pd.isna(records.at[i, "addressZh"]) else str(records.at[i, "addressZh"])
        addr_en = None if pd.isna(records.at[i, "addressEn"]) else str(records.at[i, "addressEn"])
        ld_en = None if pd.isna(records.at[i, "nameEn"]) else str(records.at[i, "nameEn"]).strip()
        ld_zh = None if pd.isna(records.at[i, "nameZh"]) else str(records.at[i, "nameZh"]).strip()
        fid = None if pd.isna(records.at[i, "footprintId"]) else str(records.at[i, "footprintId"])

        kz = normalize_addr_zh(addr_zh)
        ke = normalize_addr_en(addr_en)

        rvd_match: tuple[str | None, str | None] | None = None
        rvd_hist: list[dict[str, Any]] = []
        if yr is not None:
            if kz and (kz, yr) in cur_zh:
                rvd_match = cur_zh[(kz, yr)]
                rvd_hist = list(hist_zh.get((kz, yr), []))
            elif ke and (ke, yr) in cur_en:
                rvd_match = cur_en[(ke, yr)]
                rvd_hist = list(hist_en.get((ke, yr), []))

        former_candidates: list[dict[str, Any]] = []
        canonical_en: str | None = ld_en
        canonical_zh: str | None = ld_zh
        name_source: str | None = "landsd" if (ld_en or ld_zh) else None

        if fid and fid in podium_former_by_fid:
            former_candidates.extend(podium_former_by_fid[fid])
            podium_former_applied += 1

        if rvd_match is not None:
            rvd_matched_count += 1
            rvd_ne, rvd_nt = rvd_match
            ld_year = fp_datestamp_year.get(fid) if fid else None
            ld_is_fresh_tower = bool(
                ld_en
                and not is_all_caps_name(ld_en)
                and ld_year is not None
                and ld_year >= 2026
            )
            if ld_is_fresh_tower and normalize_name_key(ld_en) != normalize_name_key(rvd_ne):
                canonical_en = ld_en
                canonical_zh = ld_zh or rvd_nt
                name_source = "landsd-tower"
            else:
                # If LandsD had an older/different name (e.g. stale podium), preserve it as former name
                if ld_en and rvd_ne and normalize_name_key(ld_en) != normalize_name_key(rvd_ne):
                    if not (fid and fid in podium_former_by_fid):
                        former_candidates.append(
                            {
                                "nameEn": ld_en,
                                "nameZh": ld_zh,
                                "period": None,
                                "source": "landsd-podium",
                            }
                        )
                canonical_en = rvd_ne or ld_en
                canonical_zh = rvd_nt or ld_zh
                name_source = "rvd"
        elif fid and fid in fp_fixed_name:
            # No RVD match — still pick up updated name from fixed podium if present
            fp_en, fp_zh = fp_fixed_name[fid]
            if fp_en or fp_zh:
                canonical_en = fp_en or canonical_en
                canonical_zh = fp_zh or canonical_zh
                name_source = "landsd"

        if rvd_hist:
            former_candidates.extend(rvd_hist)
            rvd_archive_former_count += len(rvd_hist)

        # Extract embedded legacy building name from BD address text
        bd_leg_en = extract_bd_legacy_name_en(addr_en)
        bd_leg_zh = extract_bd_legacy_name_zh(addr_zh)
        if bd_leg_en or bd_leg_zh:
            if canonical_en or canonical_zh:
                en_cmp_old = normalize_bd_compare_key(bd_leg_en)
                en_cmp_cur = normalize_bd_compare_key(canonical_en)
                zh_cmp_old = normalize_bd_compare_key(bd_leg_zh)
                zh_cmp_cur = normalize_bd_compare_key(canonical_zh)
                en_differs = bool(en_cmp_old and en_cmp_cur and en_cmp_old != en_cmp_cur)
                zh_differs = bool(zh_cmp_old and zh_cmp_cur and zh_cmp_old != zh_cmp_cur)
                if en_differs or zh_differs:
                    former_candidates.append(
                        {
                            "nameEn": bd_leg_en if en_differs else None,
                            "nameZh": bd_leg_zh if zh_differs else None,
                            "period": None,
                            "source": "bd-record",
                        }
                    )
                    bd_legacy_former_count += 1

        records.at[i, "nameEn"] = canonical_en
        records.at[i, "nameZh"] = canonical_zh
        records.at[i, "nameSource"] = name_source

        deduped = _dedupe_former_names(former_candidates, canonical_en, canonical_zh)
        if deduped:
            records.at[i, "formerNamesJson"] = json.dumps(deduped, ensure_ascii=False, separators=(",", ":"))
            records_with_former += 1
        else:
            records.at[i, "formerNamesJson"] = None

    # Propagate updated canonical names back onto primary matched footprints only
    # (never overwrite podium-inherited towers or tower-linked podiums with the sibling's name)
    if fps is not None and len(fps) > 0 and "matchedRecordId" in fps.columns:
        rec_names_by_pair: dict[tuple[str, str], tuple[str | None, str | None]] = {}
        has_rec_fp = "footprintId" in records.columns
        for rid_val, rfid_val, ne_val, nt_val in zip(
            records["id"].astype(str).tolist(),
            records["footprintId"].tolist() if has_rec_fp else [None] * len(records),
            records["nameEn"].tolist(),
            records["nameZh"].tolist(),
        ):
            if pd.isna(rfid_val) or not rfid_val:
                continue
            rec_names_by_pair[(rid_val, str(rfid_val))] = (
                None if pd.isna(ne_val) or not ne_val else str(ne_val),
                None if pd.isna(nt_val) or not nt_val else str(nt_val),
            )
        new_ne = fps["nameEn"].tolist()
        new_nt = fps["nameZh"].tolist()
        for idx_pos, (m_id, fp_fid) in enumerate(
            zip(fps["matchedRecordId"].tolist(), fps["footprintId"].astype(str).tolist())
        ):
            if pd.isna(m_id) or not m_id:
                continue
            hit = rec_names_by_pair.get((str(m_id), fp_fid))
            if hit is None:
                continue
            if hit[0]:
                new_ne[idx_pos] = hit[0]
            if hit[1]:
                new_nt[idx_pos] = hit[1]
        fps["nameEn"] = new_ne
        fps["nameZh"] = new_nt

    output_records_parquet.parent.mkdir(parents=True, exist_ok=True)
    records.to_parquet(output_records_parquet, index=False)
    if fps is not None:
        fps.to_parquet(output_footprints_parquet, index=False)

    # Sample examples for report
    sample_examples = []
    with_former = records[records["formerNamesJson"].notna()]
    for _, r in with_former.head(15).iterrows():
        sample_examples.append(
            {
                "id": str(r["id"]),
                "permitYear": None if pd.isna(r["permitYear"]) else int(r["permitYear"]),
                "nameEn": None if pd.isna(r["nameEn"]) else str(r["nameEn"]),
                "nameZh": None if pd.isna(r["nameZh"]) else str(r["nameZh"]),
                "nameSource": None if pd.isna(r["nameSource"]) else str(r["nameSource"]),
                "addressEn": None if pd.isna(r["addressEn"]) else str(r["addressEn"]),
                "formerNames": json.loads(str(r["formerNamesJson"])),
            }
        )

    report: dict[str, Any] = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "totalRecords": len(records),
        "rvdMeta": rvd_meta or {},
        "rvdCurrentKeysZh": len(cur_zh),
        "rvdCurrentKeysEn": len(cur_en),
        "rvdMatchedRecords": rvd_matched_count,
        "recordsWithFormerNames": records_with_former,
        "rvdArchiveFormerEvents": rvd_archive_former_count,
        "bdLegacyFormerCandidates": bd_legacy_former_count,
        "stalePodiumsFixed": stale_podiums_fixed,
        "podiumFormerApplied": podium_former_applied,
        "examples": sample_examples,
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print(
        f"[enrich] RVD matched: {rvd_matched_count:,}/{len(records):,} | "
        f"Records with former names: {records_with_former:,} | "
        f"Stale podiums fixed: {stale_podiums_fixed:,} → {report_path}"
    )
    return records, fps, report
