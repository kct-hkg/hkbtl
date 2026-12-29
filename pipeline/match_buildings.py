"""Match Buildings Department age points to Lands Department polygons in EPSG:2326."""

from __future__ import annotations

import json
import re
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd
from shapely.geometry import Point

from pipeline.config import (
    COMPATIBLE_BLOCK_TYPES,
    CRS_HK1980,
    CRS_WGS84,
    FOOTPRINT_REGIONS,
    PROCESSED_DIR,
    PROXIMITY_LOW_M,
    PROXIMITY_MEDIUM_M,
    REPORTS_DIR,
)

_STOP_EN = {
    "THE", "OF", "AND", "IN", "AT", "ON", "TO", "FOR", "NO", "RD", "ROAD", "ST", "STREET",
    "AVE", "AVENUE", "LN", "LANE", "DR", "DRIVE", "PL", "PLACE", "SQ", "SQUARE", "CT",
    "COURT", "TER", "TERRACE", "CRES", "CIR", "CIRCUIT", "BLVD", "PROM", "PROMENADE",
    "PATH", "WAY", "WALK", "RISE", "LINK", "VIEW", "BAY", "HONG", "KONG", "KOWLOON",
    "NEW", "TERRITORIES", "CENTRAL", "EAST", "WEST", "NORTH", "SOUTH", "BUILDING", "BLDG",
    "BLOCK", "BLK", "TOWER", "TWR", "PHASE", "PODIUM", "MALL", "PLAZA", "CENTRE", "CENTER",
    "MANSION", "MANS", "HOUSE", "HSE", "GARDEN", "GARDENS", "GDN", "GDNS", "ESTATE", "EST",
    "RESIDENCE", "RESIDENCES", "HOTEL", "INDUSTRIAL", "IND", "INDL", "COMMERCIAL", "COMM",
    "COMML", "OFFICE", "DOMESTIC", "CAR", "PARK", "CARPARK", "CARPARKING", "SPACES", "SHOP",
    "SHOPS", "LIFT", "LOBBY", "LOBBIES", "PLANT", "ROOM", "ROOMS", "ROOF", "MAIN", "FLAT",
    "FLATS", "FLOOR", "FLOORS", "PT", "SITE", "AREA", "LOT", "DD", "IL", "KIL", "NKIL",
    "RBL", "SIL", "STT", "KWUN", "TONG", "WAN", "CHAI", "TSUEN", "SHA", "TIN", "TUEN",
    "MUN", "YUEN", "LONG", "TAI", "PO", "SAI", "KUNG", "TSING", "YI", "KWAI", "CHUNG",
    "LOHAS", "TSIM", "SHATIN", "CAUSEWAY", "ADMIRALTY", "MONG", "KOK",
}

_ABBR_EN = {
    "BLK": "BLOCK", "BLDG": "BUILDING", "HSE": "HOUSE", "CTR": "CENTRE", "CENTER": "CENTRE",
    "GDN": "GARDEN", "GDNS": "GARDENS", "MANS": "MANSION", "TWR": "TOWER", "EST": "ESTATE",
    "IND": "INDUSTRIAL", "INDL": "INDUSTRIAL", "COMM": "COMMERCIAL", "COMML": "COMMERCIAL",
}

_PODIUM_ONLY_EN_RE = re.compile(
    r"\b(?:MALL|SHOPPING\s+(?:CENTRE|CENTER|ARCADE|MALL)|PODIUM|HAWKER\s+BAZAAR|CAR\s*PARK(?:ING)?)\b",
    re.I,
)
_PODIUM_ONLY_ZH_RE = re.compile(r"(?:商場|購物中心|購物商場|平台|停車場|熟食市場)")
_NON_TOWER_FP_RE = re.compile(
    r"\b(?:LIFT\s+TOWER|FOOTBRIDGE|HAWKER\s+BAZAAR|STADIUM|PUMPING\s+STATION|SUBSTATION|"
    r"SUB-STATION|PUBLIC\s+TOILET|REFUSE|KIOSK|GUARD\s+HOUSE|GATEHOUSE|CLUBHOUSE)\b",
    re.I,
)

_NUM_WORDS = {
    "ONE": "1", "TWO": "2", "THREE": "3", "FOUR": "4", "FIVE": "5",
    "SIX": "6", "SEVEN": "7", "EIGHT": "8", "NINE": "9", "TEN": "10",
    "I": "1", "II": "2", "III": "3", "IV": "4", "V": "5", "VI": "6",
}
_ZH_NUM = {
    "一": "1", "二": "2", "三": "3", "四": "4", "五": "5",
    "六": "6", "七": "7", "八": "8", "九": "9", "十": "10",
}


def _extract_designators(text_en: Any, text_zh: Any) -> set[str]:
    des: set[str] = set()
    en_s = _safe_str(text_en)
    if en_s:
        s = unicodedata.normalize("NFKC", en_s).upper()
        for m in re.finditer(
            r"\b(?:TOWER|TWR|BLOCK|BLK)\s*(?:NO\.?\s*)?"
            r"([0-9]+[A-Z]?|[A-Z]\b|ONE|TWO|THREE|FOUR|FIVE|SIX|SEVEN|EIGHT|NINE|TEN|I|II|III|IV|V|VI)\b",
            s,
        ):
            des.add(_NUM_WORDS.get(m.group(1), m.group(1)))
    zh_s = _safe_str(text_zh)
    if zh_s:
        s = unicodedata.normalize("NFKC", zh_s)
        for m in re.finditer(r"第?([0-9]+[A-Za-z]?|[一二三四五六七八九十])座", s):
            tok = m.group(1).upper()
            des.add(_ZH_NUM.get(tok, tok))
    return des


def _en_tokens(text: Any) -> set[str]:
    s_raw = _safe_str(text)
    if not s_raw:
        return set()
    s = unicodedata.normalize("NFKC", s_raw).upper()
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"[^A-Z0-9]+", " ", s)
    out: set[str] = set()
    for t in s.split():
        t = _ABBR_EN.get(t, t)
        if len(t) >= 2 and t not in _STOP_EN and not t.isdigit():
            out.add(t)
    return out


def _zh_core(text: Any) -> str:
    s_raw = _safe_str(text)
    if not s_raw:
        return ""
    s = unicodedata.normalize("NFKC", s_raw)
    s = re.sub(r"^.*?號", "", s)
    s = re.sub(r"第?[0-9A-Za-z一二三四五六七八九十]+座", "", s)
    s = re.sub(r"第[0-9一二三四五六七八九十]+期", "", s)
    s = re.sub(r"(?:大廈|中心|商場|廣場|花園|閣|軒|苑|樓|座|平台)$", "", s)
    return re.sub(r"[^\u4e00-\u9fff]+", "", s)


def _is_podium_only_bd(addr_en: Any, addr_zh: Any) -> bool:
    en_s = _safe_str(addr_en) or ""
    zh_s = _safe_str(addr_zh) or ""
    if _PODIUM_ONLY_EN_RE.search(en_s) or _PODIUM_ONLY_ZH_RE.search(zh_s):
        if re.search(r"\b(?:TOWER|BLOCK|BLK)\s*[0-9A-Z]\b", en_s, re.I):
            return False
        return True
    return False


def _name_match_score(bd_en: Any, bd_zh: Any, fp_en: Any, fp_zh: Any) -> int:
    """Return >0 for positive name/designator match, -1 for designator conflict, 0 otherwise."""
    bd_des = _extract_designators(bd_en, bd_zh)
    fp_des = _extract_designators(fp_en, fp_zh)
    if bd_des and fp_des and not (bd_des & fp_des):
        return -1
    score = 0
    if bd_des and fp_des and (bd_des & fp_des):
        score += 3
    bt = _en_tokens(bd_en)
    ft = _en_tokens(fp_en)
    overlap = bt & ft
    if overlap:
        score += 2 * len(overlap)
        if ft and len(overlap) / len(ft) >= 0.5:
            score += 2
    zb = _zh_core(bd_zh)
    zf = _zh_core(fp_zh)
    if len(zb) >= 2 and len(zf) >= 2 and (zf in zb or zb in zf):
        score += 4
    return score


def _estate_names_agree(en1: Any, zh1: Any, en2: Any, zh2: Any) -> bool:
    t1 = _en_tokens(en1)
    t2 = _en_tokens(en2)
    if t1 and t2 and (t1 & t2):
        return True
    c1 = _zh_core(zh1)
    c2 = _zh_core(zh2)
    if len(c1) >= 2 and len(c2) >= 2:
        if c1 == c2:
            return True
        if min(len(c1), len(c2)) >= 3 and (c1 in c2 or c2 in c1):
            return True
    return False


_INSTITUTIONAL_PODIUM_EN_RE = re.compile(
    r"\b(?:INSTITUTE\s+OF\s+VOCATIONAL\s+EDUCATION|VOCATIONAL\s+TRAINING|SCHOOL|COLLEGE|"
    r"UNIVERSITY|HOSPITAL|CLINIC|HEALTH\s+CENTRE|GOVERNMENT\s+OFFICES?|POLICE\s+STATION|"
    r"FIRE\s+STATION|MUSEUM|CULTURAL\s+CENTRE|CIVIC\s+CENTRE|STADIUM|SPORTS\s+CENTRE|"
    r"PUBLIC\s+MARKET|MUNICIPAL\s+SERVICES|LIBRARY|MTR|DEPOT|STATION)\b",
    re.I,
)
_INSTITUTIONAL_PODIUM_ZH_RE = re.compile(
    r"(?:職業訓練局|專業教育學院|學校|中學|小學|大學|學院|醫院|診所|健康院|"
    r"政府合署|警署|消防局|博物館|太空館|藝術館|文化中心|文娛中心|體育館|"
    r"街市|市政大廈|圖書館|港鐵|車廠)"
)
_CONTRADICTORY_EN_PAIRS: list[tuple[str, str]] = [
    ("PRIMARY", "SECONDARY"),
    ("SCHOOL", "CLUB"),
    ("SCHOOL", "COURT"),
    ("SCHOOL", "GARDEN"),
    ("SCHOOL", "ESTATE"),
    ("COLLEGE", "CLUB"),
    ("HOSPITAL", "CLUB"),
    ("NORTH", "SOUTH"),
    ("EAST", "WEST"),
]
_GENERIC_BD_BUILDING_TOKENS = {
    "HOTEL", "PHASE", "TOWER", "BLOCK", "PODIUM", "EXTENSION", "BUILDING",
    "COMMERCIAL", "RESIDENTIAL", "DOMESTIC", "COMPLEX", "CENTRE", "CENTER",
    "STOREY", "FLATS", "FLAT", "UNIT", "UNITS", "DUPLEX", "REFUGE", "LIFT",
    "LOBBY", "LOBBIES", "FLOOR", "NO",
}
_ADDR_EN_STRIP_RE = re.compile(
    r"\b\d+[A-Z]?(?:[-/&]\d+[A-Z]?)?\s+"
    r"(?:[A-Z0-9']+\s+){1,5}"
    r"(?:ST|STREET|RD|ROAD|AVE|AVENUE|LN|LANE|DR|DRIVE|PL|PLACE|SQ|SQUARE|TER|TERRACE|"
    r"CRES|PATH|WAY|WALK|RISE|ROW|LINK|VIEW|BAY|PARADE|QUEENSWAY)(?:\s+[CEWNS])?\b",
    re.I,
)
_ADDR_ZH_STRIP_RE = re.compile(r"^.*?號")
_ZH_STREET_STRIP_RE = re.compile(
    r"^[\u4e00-\u9fff]{1,12}(?:大道|公路|馬路|山道|道|街|路|里|坊|徑|圍|巷|彎|涌|堤|坪)(?:[東西南北中])?$"
)


def _extract_bd_name_tokens_en(text: Any) -> set[str]:
    s_raw = _safe_str(text)
    if not s_raw:
        return set()
    s = unicodedata.normalize("NFKC", s_raw).upper()
    s = re.sub(r"\([^)]*\)", " ", s)
    # Strip floor descriptions like "5/F-21/F:13 FLATS;"
    s = re.sub(r"[0-9A-Z/,&-]+\s*/\s*F\b[^;,.]*", " ", s)
    # Strip street address segments
    s = _ADDR_EN_STRIP_RE.sub(" ", s)
    s = re.sub(r"[^A-Z0-9]+", " ", s)
    out: set[str] = set()
    for t in s.split():
        t = _ABBR_EN.get(t, t)
        if len(t) >= 2 and t not in _STOP_EN and t not in _GENERIC_BD_BUILDING_TOKENS and not t.isdigit():
            out.add(t)
    return out


def _bd_has_distinct_conflicting_name(bd_en: Any, bd_zh: Any, fp_en: Any, fp_zh: Any) -> bool:
    """Return True if BD address carries a distinct building name that disagrees with the footprint."""
    bd_name_toks = _extract_bd_name_tokens_en(bd_en)
    fp_toks = _en_tokens(fp_en)
    if bd_name_toks and fp_toks and not (bd_name_toks & fp_toks):
        return True
    zh_b_raw = _safe_str(bd_zh)
    if zh_b_raw:
        zh_norm = unicodedata.normalize("NFKC", zh_b_raw).strip()
        zh_rem = _ADDR_ZH_STRIP_RE.sub("", zh_norm).strip()
        # Handle number-first HK Chinese addresses like "18/24號梳士巴利道"
        zh_rem = _ZH_STREET_STRIP_RE.sub("", zh_rem).strip()
        zb = _zh_core(zh_rem)
        zf = _zh_core(fp_zh)
        if len(zb) >= 2 and len(zf) >= 2 and not (zb == zf or (min(len(zb), len(zf)) >= 3 and (zb in zf or zf in zb))):
            return True
    return False


def _has_contradictory_en_pair(bd_en: Any, fp_en: Any) -> bool:
    bt = _en_tokens(bd_en)
    ft = _en_tokens(fp_en)
    if not bt or not ft:
        return False
    for a, b in _CONTRADICTORY_EN_PAIRS:
        if (a in bt and b in ft) or (b in bt and a in ft):
            return True
    return False


def _is_strict_proximity_name_match(bd_en: Any, bd_zh: Any, fp_en: Any, fp_zh: Any) -> bool:
    """Strict name verification for extended 5–15 m proximity matching (Pass B2)."""
    sc = _name_match_score(bd_en, bd_zh, fp_en, fp_zh)
    if sc < 4:
        return False
    if _has_contradictory_en_pair(bd_en, fp_en):
        return False
    zb = _zh_core(bd_zh)
    zf = _zh_core(fp_zh)
    if len(zb) >= 3 and zb == zf:
        return True
    bt = _en_tokens(bd_en)
    ft = _en_tokens(fp_en)
    if ft:
        overlap = bt & ft
        if len(overlap) / len(ft) >= 0.6 and (
            len(overlap) >= 2 or (len(ft) == 1 and len(next(iter(ft))) >= 5)
        ):
            return True
    return False


def _is_institutional_podium(fp_en: Any, fp_zh: Any) -> bool:
    en_s = _safe_str(fp_en) or ""
    zh_s = _safe_str(fp_zh) or ""
    return bool(_INSTITUTIONAL_PODIUM_EN_RE.search(en_s) or _INSTITUTIONAL_PODIUM_ZH_RE.search(zh_s))


def _format_ambiguous_years(years: set[int]) -> str | None:
    if len(years) <= 1:
        return None
    yrs = sorted(years)
    if len(yrs) <= 4:
        return ", ".join(str(y) for y in yrs)
    return f"{yrs[0]}–{yrs[-1]}"


def _is_type_compatible(bd_type: str | None, fp_type: str | None) -> bool:
    if not bd_type or not fp_type:
        return False
    allowed = COMPATIBLE_BLOCK_TYPES.get(bd_type, set())
    return fp_type in allowed


def _safe_int(val: Any) -> int | None:
    if pd.isna(val):
        return None
    return int(val)


def _safe_float(val: Any) -> float | None:
    if pd.isna(val):
        return None
    return float(val)


def _safe_str(val: Any) -> str | None:
    if pd.isna(val) or val is None:
        return None
    s = str(val).strip()
    return s if s else None


def match_buildings(
    records_df: pd.DataFrame,
    footprints_gdf: gpd.GeoDataFrame,
    coverage_bbox: tuple[float, float, float, float] | None = None,
    output_parquet: Path = PROCESSED_DIR / "matched-buildings.parquet",
    output_footprints_parquet: Path = PROCESSED_DIR / "matched-footprints.parquet",
    report_path: Path = REPORTS_DIR / "matching-report.json",
    unmatched_csv_path: Path = REPORTS_DIR / "unmatched-records.csv",
) -> tuple[pd.DataFrame, gpd.GeoDataFrame, dict[str, Any]]:
    """Conservatively match BD records to LandsD footprints.

    Strategy:
      1. Shared-ID check (BD NSEARCH1_E vs LandsD BuildingID — verified 0 overlap in HK open data).
      2. Point-in-polygon containment in EPSG:2326, preferring Tower<->Tower / Podium<->Podium.
      3. Proximity fallback in EPSG:2326 within <=2m (medium) or <=5m (low) for compatible types.
      4. Multiple BD records hitting the same polygon: agree on permitYear -> assign; conflict -> ambiguous.
    """
    records = records_df.copy().reset_index(drop=True)
    fps = footprints_gdf.copy().reset_index(drop=True)

    # Ensure output columns exist
    for col in ["matchMethod", "matchConfidence", "footprintId", "nameEn", "nameZh", "heightMeters", "baseElevation", "roofElevation"]:
        if col not in records.columns:
            records[col] = None
    records["matchMethod"] = "unmatched"
    records["matchConfidence"] = "unknown"

    # Priority 1: Check shared official ID
    bd_ids = set(records["blockId"].dropna().astype(str))
    fp_ids = set(fps["landsdBuildingId"].dropna().astype(str))
    shared_id_overlap = bd_ids.intersection(fp_ids)

    # Filter BD records within coverage bbox (+ small buffer for boundary proximity)
    if coverage_bbox is not None:
        min_lat, min_lng, max_lat, max_lng = coverage_bbox
        in_bbox_mask = (
            (records["latitude"] >= min_lat - 0.0002)
            & (records["latitude"] <= max_lat + 0.0002)
            & (records["longitude"] >= min_lng - 0.0002)
            & (records["longitude"] <= max_lng + 0.0002)
        )
    else:
        bminx, bminy, bmaxx, bmaxy = fps.total_bounds
        in_bbox_mask = (
            (records["longitude"] >= bminx - 0.0002)
            & (records["longitude"] <= bmaxx + 0.0002)
            & (records["latitude"] >= bminy - 0.0002)
            & (records["latitude"] <= bmaxy + 0.0002)
        )

    bd_sub = records[in_bbox_mask].copy()
    bd_pts = gpd.GeoDataFrame(
        bd_sub[["id", "buildingType", "permitYear"]],
        geometry=[Point(xy) for xy in zip(bd_sub["longitude"], bd_sub["latitude"])],
        crs=CRS_WGS84,
    ).to_crs(CRS_HK1980)

    fps_proj = fps.to_crs(CRS_HK1980)

    # Priority 2: Point-in-polygon containment
    joined = gpd.sjoin(
        bd_pts,
        fps_proj[["footprintId", "blockType", "areaSqm", "geometry"]],
        how="left",
        predicate="within",
    )

    # Map record index -> list of candidate footprint indices
    bd_to_fp_candidates: dict[int, list[int]] = defaultdict(list)
    for rec_idx, row in joined.iterrows():
        fp_idx = row["index_right"]
        if pd.notna(fp_idx):
            bd_to_fp_candidates[int(rec_idx)].append(int(fp_idx))

    # Extract fast Python lists for O(1) reads and writes across 341k+ footprints
    rec_permit_year = records["permitYear"].tolist()
    rec_building_type = records["buildingType"].tolist()
    rec_id = records["id"].astype(str).tolist()
    rec_usage_en = records["usageEn"].tolist()
    rec_district_en = records["districtEn"].tolist()
    rec_addr_en = records["addressEn"].tolist() if "addressEn" in records.columns else [None] * len(records)
    rec_addr_zh = records["addressZh"].tolist() if "addressZh" in records.columns else [None] * len(records)

    rec_footprint_id = [None] * len(records)
    rec_match_method = ["unmatched"] * len(records)
    rec_match_conf = ["unknown"] * len(records)
    rec_name_en = [None] * len(records)
    rec_name_zh = [None] * len(records)
    rec_height = [None] * len(records)
    rec_base_elev = [None] * len(records)
    rec_roof_elev = [None] * len(records)
    rec_storeys = records["storeys"].tolist() if "storeys" in records.columns else [None] * len(records)

    fp_id_list = fps["footprintId"].astype(str).tolist()
    fp_block_type = fps["blockType"].tolist()
    fp_area_sqm = fps["areaSqm"].tolist()
    fp_name_en = fps["nameEn"].tolist()
    fp_name_zh = fps["nameZh"].tolist()
    fp_height = fps["heightMeters"].tolist()
    fp_base_elev = fps["baseElevation"].tolist()
    fp_roof_elev = fps["roofElevation"].tolist()
    fp_storeys = fps["storeys"].tolist()

    assigned_bd_to_fp: dict[int, tuple[int, str, str]] = {}  # rec_idx -> (fp_idx, method, confidence)
    ambiguous_bd: set[int] = set()
    used_fp_indices: set[int] = set()

    for rec_idx, fp_candidates in bd_to_fp_candidates.items():
        bd_type = _safe_str(rec_building_type[rec_idx])
        if len(fp_candidates) == 1:
            fp_idx = fp_candidates[0]
            fp_type = _safe_str(fp_block_type[fp_idx])
            conf = "high" if _is_type_compatible(bd_type, fp_type) or fp_type is None else "medium"
            assigned_bd_to_fp[rec_idx] = (fp_idx, "point-in-polygon", conf)
            used_fp_indices.add(fp_idx)
        else:
            compat = [i for i in fp_candidates if _is_type_compatible(bd_type, _safe_str(fp_block_type[i]))]
            if len(compat) == 1:
                assigned_bd_to_fp[rec_idx] = (compat[0], "point-in-polygon", "high")
                used_fp_indices.add(compat[0])
            elif len(compat) > 1:
                compat_sorted = sorted(compat, key=lambda i: _safe_float(fp_area_sqm[i]) or float("inf"))
                smallest = _safe_float(fp_area_sqm[compat_sorted[0]]) or 0
                second = _safe_float(fp_area_sqm[compat_sorted[1]]) or 0
                if smallest > 0 and second > smallest * 1.15:
                    assigned_bd_to_fp[rec_idx] = (compat_sorted[0], "point-in-polygon", "medium")
                    used_fp_indices.add(compat_sorted[0])
                else:
                    ambiguous_bd.add(rec_idx)
            else:
                ambiguous_bd.add(rec_idx)

    # Priority 3: Proximity fallback for remaining unmatched BD points in coverage bbox
    remaining_indices = [
        int(i) for i in bd_pts.index if int(i) not in assigned_bd_to_fp and int(i) not in ambiguous_bd
    ]
    if remaining_indices and len(fps_proj) > 0:
        rem_gdf = bd_pts.loc[remaining_indices]
        prox = gpd.sjoin_nearest(
            rem_gdf,
            fps_proj[["footprintId", "blockType", "geometry"]],
            how="left",
            max_distance=PROXIMITY_LOW_M,
            distance_col="dist_m",
        )
        prox_by_rec: dict[int, list[tuple[int, float]]] = defaultdict(list)
        for rec_idx, fp_idx, dist_m in zip(prox.index.tolist(), prox["index_right"].tolist(), prox["dist_m"].tolist()):
            if pd.notna(fp_idx):
                r_i = int(rec_idx)
                f_i = int(fp_idx)
                bd_type = _safe_str(rec_building_type[r_i])
                fp_type = _safe_str(fp_block_type[f_i])
                if _is_type_compatible(bd_type, fp_type) or fp_type is None:
                    prox_by_rec[r_i].append((f_i, float(dist_m)))

        for rec_idx, cands in prox_by_rec.items():
            cands.sort(key=lambda pair: pair[1])
            fp_idx, dist = cands[0]
            if len(cands) > 1 and abs(cands[1][1] - dist) < 0.5:
                ambiguous_bd.add(rec_idx)
                continue
            conf = "medium" if dist <= PROXIMITY_MEDIUM_M else "low"
            assigned_bd_to_fp[rec_idx] = (fp_idx, "verified-proximity", conf)
            used_fp_indices.add(fp_idx)

    # Check for conflicting permit years assigned to the same polygon
    fp_to_bd_records: dict[int, list[int]] = defaultdict(list)
    for rec_idx, (fp_idx, _method, _conf) in assigned_bd_to_fp.items():
        fp_to_bd_records[fp_idx].append(rec_idx)

    n_fps = len(fps)
    fp_matched_id: list[str | None] = [None] * n_fps
    fp_permit_year: list[int | None] = [None] * n_fps
    fp_usage_en: list[str | None] = [None] * n_fps
    fp_district_en: list[str | None] = [None] * n_fps
    fp_match_method: list[str] = ["unmatched"] * n_fps
    fp_match_conf: list[str] = ["unknown"] * n_fps

    ambiguous_polygons = 0
    matched_polygons = 0
    conflicting_year_bd = 0

    conf_rank = {"high": 3, "medium": 2, "low": 1, "unknown": 0}

    for fp_idx, rec_list in fp_to_bd_records.items():
        years = {_safe_int(rec_permit_year[r]) for r in rec_list if pd.notna(rec_permit_year[r])}
        if len(years) > 1:
            ambiguous_polygons += 1
            conflicting_year_bd += len(rec_list)
            fp_match_method[fp_idx] = "ambiguous"
            fp_match_conf[fp_idx] = "ambiguous"
            for r in rec_list:
                rec_match_method[r] = "unmatched"
                rec_match_conf[r] = "ambiguous"
                ambiguous_bd.add(r)
            continue

        fp_type = _safe_str(fp_block_type[fp_idx])

        def _rec_score(r: int) -> tuple[int, int, int]:
            _, _m, c = assigned_bd_to_fp[r]
            has_year = 1 if pd.notna(rec_permit_year[r]) else 0
            type_match = 1 if _safe_str(rec_building_type[r]) == fp_type else 0
            return (conf_rank.get(c, 0), has_year, type_match)

        best_rec = max(rec_list, key=_rec_score)
        _, best_method, best_conf = assigned_bd_to_fp[best_rec]
        matched_polygons += 1

        year_val = next(iter(years)) if len(years) == 1 else _safe_int(rec_permit_year[best_rec])
        fp_matched_id[fp_idx] = rec_id[best_rec]
        fp_permit_year[fp_idx] = year_val
        fp_usage_en[fp_idx] = _safe_str(rec_usage_en[best_rec])
        fp_district_en[fp_idx] = _safe_str(rec_district_en[best_rec])
        fp_match_method[fp_idx] = best_method
        fp_match_conf[fp_idx] = best_conf

        fid_s = fp_id_list[fp_idx]
        f_ne = _safe_str(fp_name_en[fp_idx])
        f_nt = _safe_str(fp_name_zh[fp_idx])
        f_h = _safe_float(fp_height[fp_idx])
        f_be = _safe_float(fp_base_elev[fp_idx])
        f_re = _safe_float(fp_roof_elev[fp_idx])
        f_st = _safe_int(fp_storeys[fp_idx])

        for r in rec_list:
            _, m, c = assigned_bd_to_fp[r]
            rec_footprint_id[r] = fid_s
            rec_match_method[r] = m
            rec_match_conf[r] = c
            rec_name_en[r] = f_ne
            rec_name_zh[r] = f_nt
            rec_height[r] = f_h
            rec_base_elev[r] = f_be
            rec_roof_elev[r] = f_re
            if f_st is not None:
                rec_storeys[r] = f_st

    # Post-passes A/B/C: resolve tower/podium spatial & BD classification mismatches conservatively
    fid_to_fp_idx = {fid: idx for idx, fid in enumerate(fp_id_list)}
    rec_id_to_idx = {rid: idx for idx, rid in enumerate(rec_id)}
    orig_rec_storeys = records["storeys"].tolist() if "storeys" in records.columns else [None] * len(records)
    fps_proj_geoms = fps_proj.geometry.tolist()
    bd_pt_geoms = dict(zip(bd_pts.index.tolist(), bd_pts.geometry.tolist()))

    def _assign_record_primary_to_fp(r_idx: int, fp_idx: int, method: str, conf: str) -> None:
        fid_s = fp_id_list[fp_idx]
        f_ne = _safe_str(fp_name_en[fp_idx])
        f_nt = _safe_str(fp_name_zh[fp_idx])
        f_h = _safe_float(fp_height[fp_idx])
        f_be = _safe_float(fp_base_elev[fp_idx])
        f_re = _safe_float(fp_roof_elev[fp_idx])
        f_st = _safe_int(fp_storeys[fp_idx])

        rec_footprint_id[r_idx] = fid_s
        rec_match_method[r_idx] = method
        rec_match_conf[r_idx] = conf
        rec_name_en[r_idx] = f_ne
        rec_name_zh[r_idx] = f_nt
        rec_height[r_idx] = f_h
        rec_base_elev[r_idx] = f_be
        rec_roof_elev[r_idx] = f_re
        rec_storeys[r_idx] = f_st if f_st is not None else orig_rec_storeys[r_idx]

        fp_matched_id[fp_idx] = rec_id[r_idx]
        fp_permit_year[fp_idx] = _safe_int(rec_permit_year[r_idx])
        fp_usage_en[fp_idx] = _safe_str(rec_usage_en[r_idx])
        fp_district_en[fp_idx] = _safe_str(rec_district_en[r_idx])
        fp_match_method[fp_idx] = method
        fp_match_conf[fp_idx] = conf

    def _detach_record_from_podium(r_idx: int, p_idx: int) -> None:
        recs_on_pod = fp_to_bd_records.get(p_idx, [])
        if r_idx in recs_on_pod:
            recs_on_pod.remove(r_idx)
        if recs_on_pod:
            rem_years = {_safe_int(rec_permit_year[r]) for r in recs_on_pod if pd.notna(rec_permit_year[r])}
            if len(rem_years) > 1:
                fp_matched_id[p_idx] = None
                fp_permit_year[p_idx] = None
                fp_usage_en[p_idx] = None
                fp_district_en[p_idx] = None
                fp_match_method[p_idx] = "ambiguous"
                fp_match_conf[p_idx] = "ambiguous"
            else:
                best_r = max(recs_on_pod, key=_rec_score)
                _, bm, bc = assigned_bd_to_fp[best_r]
                fp_matched_id[p_idx] = rec_id[best_r]
                fp_permit_year[p_idx] = (
                    next(iter(rem_years)) if len(rem_years) == 1 else _safe_int(rec_permit_year[best_r])
                )
                fp_usage_en[p_idx] = _safe_str(rec_usage_en[best_r])
                fp_district_en[p_idx] = _safe_str(rec_district_en[best_r])
                fp_match_method[p_idx] = bm
                fp_match_conf[p_idx] = bc
        else:
            fp_matched_id[p_idx] = rec_id[r_idx]
            fp_permit_year[p_idx] = _safe_int(rec_permit_year[r_idx])
            fp_usage_en[p_idx] = _safe_str(rec_usage_en[r_idx])
            fp_district_en[p_idx] = _safe_str(rec_district_en[r_idx])
            fp_match_method[p_idx] = "tower-linked-podium"
            fp_match_conf[p_idx] = "medium"

    # Pass A: Reroute BD Tower records matched to a LandsD Podium -> unmatched LandsD Tower(s) on same Podium
    tow_on_pod_by_pod: dict[int, list[int]] = defaultdict(list)
    for p_idx, rec_list in fp_to_bd_records.items():
        if _safe_str(fp_block_type[p_idx]) != "Podium":
            continue
        if fp_match_method[p_idx] in ("unmatched", "ambiguous"):
            continue
        for r_idx in rec_list:
            if (
                _safe_str(rec_building_type[r_idx]) == "Tower"
                and rec_match_method[r_idx] != "unmatched"
                and not _is_podium_only_bd(rec_addr_en[r_idx], rec_addr_zh[r_idx])
            ):
                tow_on_pod_by_pod[p_idx].append(r_idx)

    unmatched_tower_indices = [
        i
        for i in range(n_fps)
        if _safe_str(fp_block_type[i]) == "Tower" and fp_match_method[i] == "unmatched"
    ]
    reassigned_recs: set[int] = set()

    if tow_on_pod_by_pod and unmatched_tower_indices:
        p_idx_list = list(tow_on_pod_by_pod.keys())
        p_a_hits = gpd.sjoin(
            fps_proj.iloc[unmatched_tower_indices][["geometry"]],
            fps_proj.iloc[p_idx_list][["geometry"]],
            how="inner",
            predicate="intersects",
        )
        pod_to_unm_towers: dict[int, list[int]] = defaultdict(list)
        t_to_p_overlap: dict[tuple[int, int], float] = {}
        for t_i, p_i in zip(p_a_hits.index.tolist(), p_a_hits["index_right"].tolist()):
            t_idx, p_idx = int(t_i), int(p_i)
            tg = fps_proj_geoms[t_idx]
            pg = fps_proj_geoms[p_idx]
            t_area = tg.area
            if t_area <= 0:
                continue
            ov_frac = tg.intersection(pg).area / t_area
            t_to_p_overlap[(t_idx, p_idx)] = ov_frac
            if ov_frac >= 0.25:
                pod_to_unm_towers[p_idx].append(t_idx)
            else:
                # Donut-cutout support: podium wraps around tower footprint with 0 area overlap
                cands_on_p = tow_on_pod_by_pod[p_idx]
                for r_idx in cands_on_p:
                    pt = bd_pt_geoms.get(r_idx)
                    near_hit = pt is not None and float(pt.distance(tg)) <= 2.0
                    name_hit = (
                        _name_match_score(
                            rec_addr_en[r_idx], rec_addr_zh[r_idx], fp_name_en[t_idx], fp_name_zh[t_idx]
                        )
                        >= 3
                    )
                    if near_hit or name_hit:
                        pod_to_unm_towers[p_idx].append(t_idx)
                        break

        for p_idx, bds in tow_on_pod_by_pod.items():
            raw_ts = list(dict.fromkeys(pod_to_unm_towers.get(p_idx, [])))
            if not raw_ts:
                continue
            sig_ts = [
                t
                for t in raw_ts
                if (
                    (_safe_float(fp_height[t]) or 0.0) >= 15.0
                    or (_safe_float(fp_area_sqm[t]) or 0.0) >= 120.0
                )
                and not _NON_TOWER_FP_RE.search(_safe_str(fp_name_en[t]) or "")
            ]
            cand_ts = (
                sig_ts
                if sig_ts
                else [t for t in raw_ts if (_safe_float(fp_height[t]) or 0.0) >= 8.0]
            )
            if not cand_ts:
                continue

            used_bds: set[int] = set()
            used_ts: set[int] = set()

            # Step A1: Name/designator-guided 1-to-1 matching
            name_pairs: list[tuple[int, float, int, int]] = []
            for r_idx in bds:
                pt = bd_pt_geoms.get(r_idx)
                if pt is None:
                    continue
                for t_idx in cand_ts:
                    sc = _name_match_score(
                        rec_addr_en[r_idx], rec_addr_zh[r_idx], fp_name_en[t_idx], fp_name_zh[t_idx]
                    )
                    if sc >= 3:
                        dist = float(pt.distance(fps_proj_geoms[t_idx]))
                        name_pairs.append((sc, -dist, r_idx, t_idx))
            name_pairs.sort(reverse=True)
            for _sc, _nd, r_idx, t_idx in name_pairs:
                if r_idx in used_bds or t_idx in used_ts or fp_match_method[t_idx] != "unmatched":
                    continue
                used_bds.add(r_idx)
                used_ts.add(t_idx)
                reassigned_recs.add(r_idx)
                _assign_record_primary_to_fp(r_idx, t_idx, "podium-tower-reroute", "medium")
                _detach_record_from_podium(r_idx, p_idx)

            # Step A2: Proximity fallback on same podium (respecting designator conflicts & permit years)
            rem_bds = [r for r in bds if r not in used_bds]
            rem_ts = [t for t in cand_ts if t not in used_ts and fp_match_method[t] == "unmatched"]
            if rem_bds and rem_ts:
                rem_yrs = {_safe_int(rec_permit_year[r]) for r in rem_bds if pd.notna(rec_permit_year[r])}
                dist_pairs: list[tuple[float, float, int, int]] = []
                for r_idx in rem_bds:
                    pt = bd_pt_geoms.get(r_idx)
                    if pt is None:
                        continue
                    for t_idx in rem_ts:
                        sc = _name_match_score(
                            rec_addr_en[r_idx], rec_addr_zh[r_idx], fp_name_en[t_idx], fp_name_zh[t_idx]
                        )
                        if sc < 0:
                            continue
                        dist = float(pt.distance(fps_proj_geoms[t_idx]))
                        ov_frac = t_to_p_overlap.get((t_idx, p_idx), 0.0)
                        max_dist = 120.0 if (len(rem_bds) == len(rem_ts) and len(rem_yrs) <= 1 and ov_frac >= 0.50) else 60.0
                        if dist <= max_dist:
                            dist_pairs.append((dist, -(_safe_float(fp_height[t_idx]) or 0.0), r_idx, t_idx))
                dist_pairs.sort()

                if len(rem_ts) == 1 and len(rem_yrs) <= 1:
                    t_idx = rem_ts[0]
                    valid = [item for item in dist_pairs if item[3] == t_idx and item[0] <= 60.0]
                    if valid:
                        dist, _nh, r_idx, _ = valid[0]
                        conf = "medium" if dist <= 30.0 else "low"
                        reassigned_recs.add(r_idx)
                        _assign_record_primary_to_fp(r_idx, t_idx, "podium-tower-reroute", conf)
                        _detach_record_from_podium(r_idx, p_idx)
                else:
                    for dist, _nh, r_idx, t_idx in dist_pairs:
                        if r_idx in used_bds or t_idx in used_ts or fp_match_method[t_idx] != "unmatched":
                            continue
                        allow_far = len(rem_bds) == len(rem_ts) and len(rem_yrs) <= 1
                        if allow_far or dist <= 25.0:
                            used_bds.add(r_idx)
                            used_ts.add(t_idx)
                            conf = "medium" if dist <= 30.0 else "low"
                            reassigned_recs.add(r_idx)
                            _assign_record_primary_to_fp(r_idx, t_idx, "podium-tower-reroute", conf)
                            _detach_record_from_podium(r_idx, p_idx)

    # Pass E: Reroute offset BD Tower records out of multi-phase 'ambiguous' Podiums
    # onto their unmatched LandsD Tower polygons (e.g., K11 Artus, Marini, LP10, Southland)
    amb_pod_bds: dict[int, list[int]] = {}
    for p_idx, rec_list in fp_to_bd_records.items():
        if _safe_str(fp_block_type[p_idx]) != "Podium" or fp_match_method[p_idx] != "ambiguous":
            continue
        cand_bds = [
            r
            for r in rec_list
            if _safe_str(rec_building_type[r]) == "Tower"
            and r not in reassigned_recs
            and not _is_podium_only_bd(rec_addr_en[r], rec_addr_zh[r])
        ]
        if cand_bds:
            amb_pod_bds[p_idx] = cand_bds

    unm_towers_for_e = [
        i
        for i in unmatched_tower_indices
        if fp_match_method[i] == "unmatched"
        and (
            (_safe_float(fp_height[i]) or 0.0) >= 15.0
            or (_safe_float(fp_area_sqm[i]) or 0.0) >= 120.0
        )
        and not _NON_TOWER_FP_RE.search(_safe_str(fp_name_en[i]) or "")
    ]
    if amb_pod_bds and unm_towers_for_e:
        amb_p_indices = list(amb_pod_bds.keys())
        p_e_hits = gpd.sjoin(
            fps_proj.iloc[unm_towers_for_e][["geometry"]],
            fps_proj.iloc[amb_p_indices][["geometry"]],
            how="inner",
            predicate="intersects",
        )
        amb_pod_to_towers: dict[int, list[int]] = defaultdict(list)
        for t_i, p_i in zip(p_e_hits.index.tolist(), p_e_hits["index_right"].tolist()):
            t_idx, p_idx = int(t_i), int(p_i)
            tg = fps_proj_geoms[t_idx]
            pg = fps_proj_geoms[p_idx]
            if tg.area <= 0:
                continue
            ov_frac = tg.intersection(pg).area / tg.area
            if ov_frac >= 0.25:
                amb_pod_to_towers[p_idx].append(t_idx)
            else:
                for r_idx in amb_pod_bds[p_idx]:
                    pt = bd_pt_geoms.get(r_idx)
                    near_hit = pt is not None and float(pt.distance(tg)) <= 2.0
                    name_hit = (
                        _name_match_score(
                            rec_addr_en[r_idx], rec_addr_zh[r_idx], fp_name_en[t_idx], fp_name_zh[t_idx]
                        )
                        >= 3
                    )
                    if near_hit or name_hit:
                        amb_pod_to_towers[p_idx].append(t_idx)
                        break

        rerouted_out_of_amb_pod: dict[int, list[int]] = defaultdict(list)
        for p_idx, bds in amb_pod_bds.items():
            cand_ts = [t for t in dict.fromkeys(amb_pod_to_towers.get(p_idx, [])) if fp_match_method[t] == "unmatched"]
            if not cand_ts:
                continue

            # Precompute year-conflicted towers (guards YMCA 1974/1991, Precious Blood 1996/2005)
            year_conflicted_ts: set[int] = set()
            for t_idx in cand_ts:
                tg = fps_proj_geoms[t_idx]
                yrs_for_t: set[int] = set()
                for r_idx in bds:
                    pt = bd_pt_geoms.get(r_idx)
                    sc = _name_match_score(
                        rec_addr_en[r_idx], rec_addr_zh[r_idx], fp_name_en[t_idx], fp_name_zh[t_idx]
                    )
                    close_compat = pt is not None and float(pt.distance(tg)) <= 15.0 and sc >= 0
                    if sc >= 3 or close_compat:
                        yr = _safe_int(rec_permit_year[r_idx])
                        if yr is not None:
                            yrs_for_t.add(yr)
                if len(yrs_for_t) > 1:
                    year_conflicted_ts.add(t_idx)

            used_bds: set[int] = set()
            used_ts: set[int] = set()

            # Step E1: Name/designator-confirmed (dist <= 30m, score >= 3)
            e1_pairs: list[tuple[int, float, int, int]] = []
            for r_idx in bds:
                pt = bd_pt_geoms.get(r_idx)
                if pt is None:
                    continue
                for t_idx in cand_ts:
                    if t_idx in year_conflicted_ts:
                        continue
                    dist = float(pt.distance(fps_proj_geoms[t_idx]))
                    if dist > 30.0:
                        continue
                    sc = _name_match_score(
                        rec_addr_en[r_idx], rec_addr_zh[r_idx], fp_name_en[t_idx], fp_name_zh[t_idx]
                    )
                    if sc >= 3:
                        e1_pairs.append((sc, -dist, r_idx, t_idx))
            e1_pairs.sort(reverse=True)
            for _sc, _nd, r_idx, t_idx in e1_pairs:
                if r_idx in used_bds or t_idx in used_ts or fp_match_method[t_idx] != "unmatched":
                    continue
                used_bds.add(r_idx)
                used_ts.add(t_idx)
                reassigned_recs.add(r_idx)
                ambiguous_bd.discard(r_idx)
                rerouted_out_of_amb_pod[p_idx].append(r_idx)
                _assign_record_primary_to_fp(r_idx, t_idx, "podium-tower-reroute", "medium")

            # Step E2: Strict unique-tower close proximity (dist <= 10.0m, no conflicting distinct name)
            rem_bds = [r for r in bds if r not in used_bds]
            rem_ts = [t for t in cand_ts if t not in used_ts and fp_match_method[t] == "unmatched"]
            if rem_bds and rem_ts:
                e2_cands: list[tuple[float, int, int]] = []
                for r_idx in rem_bds:
                    pt = bd_pt_geoms.get(r_idx)
                    if pt is None:
                        continue
                    dists = sorted(
                        (float(pt.distance(fps_proj_geoms[t_idx])), t_idx) for t_idx in rem_ts
                    )
                    best_dist, best_t = dists[0]
                    if best_dist > 10.0 or best_t in year_conflicted_ts:
                        continue
                    if len(dists) > 1 and dists[1][0] <= 25.0 and (dists[1][0] - best_dist) < 10.0:
                        continue
                    sc = _name_match_score(
                        rec_addr_en[r_idx], rec_addr_zh[r_idx], fp_name_en[best_t], fp_name_zh[best_t]
                    )
                    if sc < 0:
                        continue
                    if _bd_has_distinct_conflicting_name(
                        rec_addr_en[r_idx], rec_addr_zh[r_idx], fp_name_en[best_t], fp_name_zh[best_t]
                    ):
                        continue
                    # Year unanimity across ALL candidate BD Tower records within 25m of best_t
                    tg = fps_proj_geoms[best_t]
                    near_yrs: set[int] = set()
                    for r2 in bds:
                        pt2 = bd_pt_geoms.get(r2)
                        if pt2 is None:
                            continue
                        sc2 = _name_match_score(
                            rec_addr_en[r2], rec_addr_zh[r2], fp_name_en[best_t], fp_name_zh[best_t]
                        )
                        if sc2 >= 0 and float(pt2.distance(tg)) <= 25.0:
                            yr2 = _safe_int(rec_permit_year[r2])
                            if yr2 is not None:
                                near_yrs.add(yr2)
                    if len(near_yrs) > 1:
                        continue
                    e2_cands.append((best_dist, r_idx, best_t))
                e2_cands.sort()
                for _dist, r_idx, t_idx in e2_cands:
                    if r_idx in used_bds or t_idx in used_ts or fp_match_method[t_idx] != "unmatched":
                        continue
                    used_bds.add(r_idx)
                    used_ts.add(t_idx)
                    reassigned_recs.add(r_idx)
                    ambiguous_bd.discard(r_idx)
                    rerouted_out_of_amb_pod[p_idx].append(r_idx)
                    _assign_record_primary_to_fp(r_idx, t_idx, "podium-tower-reroute", "medium")

        # Resolve any ambiguous podium whose remaining BD records now converge to a single year
        for p_idx, moved_list in rerouted_out_of_amb_pod.items():
            recs_on_pod = fp_to_bd_records.get(p_idx, [])
            for r_moved in moved_list:
                if r_moved in recs_on_pod:
                    recs_on_pod.remove(r_moved)
            if not recs_on_pod:
                continue
            rem_years = {_safe_int(rec_permit_year[r]) for r in recs_on_pod if pd.notna(rec_permit_year[r])}
            if len(rem_years) == 1:
                best_r = max(recs_on_pod, key=_rec_score)
                _, bm, bc = assigned_bd_to_fp[best_r]
                year_val = next(iter(rem_years))
                fp_matched_id[p_idx] = rec_id[best_r]
                fp_permit_year[p_idx] = year_val
                fp_usage_en[p_idx] = _safe_str(rec_usage_en[best_r])
                fp_district_en[p_idx] = _safe_str(rec_district_en[best_r])
                fp_match_method[p_idx] = bm
                fp_match_conf[p_idx] = bc
                fid_s = fp_id_list[p_idx]
                f_ne = _safe_str(fp_name_en[p_idx])
                f_nt = _safe_str(fp_name_zh[p_idx])
                f_h = _safe_float(fp_height[p_idx])
                f_be = _safe_float(fp_base_elev[p_idx])
                f_re = _safe_float(fp_roof_elev[p_idx])
                f_st = _safe_int(fp_storeys[p_idx])
                for r in recs_on_pod:
                    _, m, c = assigned_bd_to_fp[r]
                    ambiguous_bd.discard(r)
                    rec_footprint_id[r] = fid_s
                    rec_match_method[r] = m
                    rec_match_conf[r] = c
                    rec_name_en[r] = f_ne
                    rec_name_zh[r] = f_nt
                    rec_height[r] = f_h
                    rec_base_elev[r] = f_be
                    rec_roof_elev[r] = f_re
                    if f_st is not None:
                        rec_storeys[r] = f_st

    # Pass B: Swapped-type BD Podium points physically within a still-unmatched LandsD Tower
    still_unmatched_towers = [
        i
        for i in unmatched_tower_indices
        if fp_match_method[i] == "unmatched"
    ]
    swapped_bd_indices = [
        int(i)
        for i in bd_pts.index.tolist()
        if _safe_str(rec_building_type[int(i)]) == "Podium"
        and rec_match_method[int(i)] == "point-in-polygon"
        and int(i) not in reassigned_recs
        and not _is_podium_only_bd(rec_addr_en[int(i)], rec_addr_zh[int(i)])
    ]
    if swapped_bd_indices and still_unmatched_towers:
        p_b_hits = gpd.sjoin(
            bd_pts.loc[swapped_bd_indices][["geometry"]],
            fps_proj.iloc[still_unmatched_towers][["geometry"]],
            how="inner",
            predicate="within",
        )
        p_b_cands: dict[int, list[tuple[int, int]]] = defaultdict(list)
        for r_i, t_i in zip(p_b_hits.index.tolist(), p_b_hits["index_right"].tolist()):
            r_idx, t_idx = int(r_i), int(t_i)
            sc = _name_match_score(
                rec_addr_en[r_idx], rec_addr_zh[r_idx], fp_name_en[t_idx], fp_name_zh[t_idx]
            )
            if sc >= 3:
                p_b_cands[t_idx].append((r_idx, sc))

        for t_idx, cands in p_b_cands.items():
            yrs = {_safe_int(rec_permit_year[r]) for r, _ in cands if pd.notna(rec_permit_year[r])}
            if len(yrs) > 1:
                continue
            best_r, _best_sc = max(cands, key=lambda pair: pair[1])
            if best_r in reassigned_recs:
                continue
            old_fid = rec_footprint_id[best_r]
            old_p_idx = fid_to_fp_idx.get(old_fid) if old_fid else None
            reassigned_recs.add(best_r)
            _assign_record_primary_to_fp(best_r, t_idx, "swapped-type-containment", "medium")
            if (
                old_p_idx is not None
                and _safe_str(fp_block_type[old_p_idx]) == "Podium"
                and fp_match_method[old_p_idx] != "ambiguous"
            ):
                _detach_record_from_podium(best_r, old_p_idx)

    # Pass B2: Name-verified extended proximity (5–15m) for remaining unmatched BD records
    b2_bd_indices = [
        int(i)
        for i in bd_pts.index.tolist()
        if rec_match_method[int(i)] == "unmatched"
        and rec_match_conf[int(i)] != "ambiguous"
        and int(i) not in reassigned_recs
    ]
    b2_fp_indices = [
        i
        for i in range(n_fps)
        if fp_match_method[i] == "unmatched"
        and _safe_str(fp_block_type[i]) in ("Tower", "Podium")
        and (_safe_str(fp_name_en[i]) or _safe_str(fp_name_zh[i]))
    ]
    if b2_bd_indices and b2_fp_indices:
        b2_buf = gpd.GeoDataFrame(
            geometry=bd_pts.loc[b2_bd_indices].geometry.buffer(15.0),
            index=b2_bd_indices,
            crs=CRS_HK1980,
        )
        b2_hits = gpd.sjoin(
            b2_buf,
            fps_proj.iloc[b2_fp_indices][["geometry"]],
            how="inner",
            predicate="intersects",
        )
        b2_by_rec: dict[int, list[tuple[int, float, int]]] = defaultdict(list)
        for r_i, f_i in zip(b2_hits.index.tolist(), b2_hits["index_right"].tolist()):
            r_idx, fp_idx = int(r_i), int(f_i)
            if not _is_type_compatible(_safe_str(rec_building_type[r_idx]), _safe_str(fp_block_type[fp_idx])):
                continue
            pt = bd_pt_geoms.get(r_idx)
            if pt is None:
                continue
            dist = float(pt.distance(fps_proj_geoms[fp_idx]))
            if dist > 15.0:
                continue
            if not _is_strict_proximity_name_match(
                rec_addr_en[r_idx], rec_addr_zh[r_idx], fp_name_en[fp_idx], fp_name_zh[fp_idx]
            ):
                continue
            sc = _name_match_score(
                rec_addr_en[r_idx], rec_addr_zh[r_idx], fp_name_en[fp_idx], fp_name_zh[fp_idx]
            )
            b2_by_rec[r_idx].append((sc, -dist, fp_idx))

        b2_fp_to_recs: dict[int, list[int]] = defaultdict(list)
        for r_idx, cands in b2_by_rec.items():
            cands.sort(reverse=True)
            best_sc, neg_best_dist, best_fp = cands[0]
            if len(cands) > 1 and cands[1][0] == best_sc and abs((-cands[1][1]) - (-neg_best_dist)) < 2.0:
                continue
            b2_fp_to_recs[best_fp].append(r_idx)

        for fp_idx, r_list in b2_fp_to_recs.items():
            if fp_match_method[fp_idx] != "unmatched":
                continue
            yrs = {_safe_int(rec_permit_year[r]) for r in r_list if pd.notna(rec_permit_year[r])}
            if len(yrs) > 1:
                continue
            best_r = max(r_list, key=lambda r: (1 if pd.notna(rec_permit_year[r]) else 0))
            _assign_record_primary_to_fp(best_r, fp_idx, "name-verified-proximity", "medium")
            reassigned_recs.add(best_r)
            fid_s = fp_id_list[fp_idx]
            f_ne = _safe_str(fp_name_en[fp_idx])
            f_nt = _safe_str(fp_name_zh[fp_idx])
            f_h = _safe_float(fp_height[fp_idx])
            f_be = _safe_float(fp_base_elev[fp_idx])
            f_re = _safe_float(fp_roof_elev[fp_idx])
            f_st = _safe_int(fp_storeys[fp_idx])
            for r in r_list:
                if r == best_r:
                    continue
                reassigned_recs.add(r)
                rec_footprint_id[r] = fid_s
                rec_match_method[r] = "name-verified-proximity"
                rec_match_conf[r] = "medium"
                rec_name_en[r] = f_ne
                rec_name_zh[r] = f_nt
                rec_height[r] = f_h
                rec_base_elev[r] = f_be
                rec_roof_elev[r] = f_re
                if f_st is not None:
                    rec_storeys[r] = f_st

    # Pass D: Link unmatched Podiums sitting directly beneath single-year matched Tower(s)
    # Run before Pass C so newly linked single-estate podiums cascade to agreeing sibling towers.
    unm_podiums_d = [
        i
        for i in range(n_fps)
        if _safe_str(fp_block_type[i]) == "Podium" and fp_match_method[i] == "unmatched"
    ]
    all_tower_indices_d = [i for i in range(n_fps) if _safe_str(fp_block_type[i]) == "Tower"]
    if unm_podiums_d and all_tower_indices_d:
        p_d_hits = gpd.sjoin(
            fps_proj.iloc[all_tower_indices_d][["geometry"]],
            fps_proj.iloc[unm_podiums_d][["geometry"]],
            how="inner",
            predicate="intersects",
        )
        pod_to_towers_d: dict[int, list[int]] = defaultdict(list)
        for t_i, p_i in zip(p_d_hits.index.tolist(), p_d_hits["index_right"].tolist()):
            t_idx, p_idx = int(t_i), int(p_i)
            tg = fps_proj_geoms[t_idx]
            pg = fps_proj_geoms[p_idx]
            if tg.area <= 0 or tg.intersection(pg).area / tg.area < 0.50:
                continue
            t_be = _safe_float(fp_base_elev[t_idx])
            p_be = _safe_float(fp_base_elev[p_idx])
            if t_be is not None and p_be is not None and t_be < p_be - 3.0:
                continue
            pod_to_towers_d[p_idx].append(t_idx)

        for p_idx, t_list in pod_to_towers_d.items():
            matched_ts = [
                t
                for t in t_list
                if fp_permit_year[t] is not None and fp_match_method[t] not in ("unmatched", "ambiguous")
            ]
            if not matched_ts:
                continue
            if any(fp_match_method[t] == "ambiguous" for t in t_list):
                continue
            m_years = {int(fp_permit_year[t]) for t in matched_ts if fp_permit_year[t] is not None}
            if len(m_years) != 1:
                continue

            p_en, p_zh = fp_name_en[p_idx], fp_name_zh[p_idx]
            podium_agreed = False
            if _safe_str(p_en) or _safe_str(p_zh):
                for mt in matched_ts:
                    m_rid = fp_matched_id[mt]
                    m_ri = rec_id_to_idx.get(m_rid) if m_rid else None
                    m_ae = rec_addr_en[m_ri] if m_ri is not None else None
                    m_az = rec_addr_zh[m_ri] if m_ri is not None else None
                    if _estate_names_agree(p_en, p_zh, fp_name_en[mt], fp_name_zh[mt]) or _estate_names_agree(
                        p_en, p_zh, m_ae, m_az
                    ):
                        podium_agreed = True
                        break
                if not podium_agreed and _is_institutional_podium(p_en, p_zh):
                    continue

            unm_sig_ts = [
                t
                for t in t_list
                if fp_match_method[t] == "unmatched"
                and (_safe_float(fp_height[t]) or 0.0) >= 15.0
                and not _NON_TOWER_FP_RE.search(_safe_str(fp_name_en[t]) or "")
            ]
            skip_pod = False
            for ut in unm_sig_ts:
                if _safe_str(fp_name_en[ut]) or _safe_str(fp_name_zh[ut]):
                    ok = any(
                        _estate_names_agree(fp_name_en[ut], fp_name_zh[ut], fp_name_en[mt], fp_name_zh[mt])
                        for mt in matched_ts
                    ) or (podium_agreed and _estate_names_agree(fp_name_en[ut], fp_name_zh[ut], p_en, p_zh))
                    if not ok:
                        skip_pod = True
                        break
            if skip_pod:
                continue

            best_t = max(
                matched_ts,
                key=lambda t: (conf_rank.get(fp_match_conf[t], 0), _safe_float(fp_height[t]) or 0.0),
            )
            fp_matched_id[p_idx] = fp_matched_id[best_t]
            fp_permit_year[p_idx] = fp_permit_year[best_t]
            fp_usage_en[p_idx] = fp_usage_en[best_t]
            fp_district_en[p_idx] = fp_district_en[best_t]
            fp_match_method[p_idx] = "tower-linked-podium"
            fp_match_conf[p_idx] = "medium"

    # Refresh remaining unmatched towers after Passes E, B, B2, D
    unmatched_tower_indices = [
        i
        for i in range(n_fps)
        if _safe_str(fp_block_type[i]) == "Tower" and fp_match_method[i] == "unmatched"
    ]

    # Pass C: Conservative podium -> still-unmatched Tower inheritance
    # C1: named towers >= 8m (single-year + estate-name guard)
    # C2: unnamed stepped/terraced tower sub-blocks >= 8m (e.g., H Zentre)
    eligible_podiums = [
        i
        for i in range(n_fps)
        if _safe_str(fp_block_type[i]) == "Podium"
        and fp_match_method[i] not in ("unmatched", "ambiguous")
        and fp_permit_year[i] is not None
        and fp_matched_id[i] is not None
    ]
    p_c1_towers = [
        i
        for i in unmatched_tower_indices
        if fp_match_method[i] == "unmatched"
        and (_safe_float(fp_height[i]) or 0.0) >= 8.0
        and not _NON_TOWER_FP_RE.search(_safe_str(fp_name_en[i]) or "")
        and (_safe_str(fp_name_en[i]) or _safe_str(fp_name_zh[i]))
    ]
    pod_sibling_years: dict[int, set[int]] = defaultdict(set)
    pod_sibling_names: dict[int, list[tuple[Any, Any]]] = defaultdict(list)
    pod_sibling_t_indices: dict[int, list[int]] = defaultdict(list)

    if eligible_podiums:
        non_unmatched_towers = [
            i
            for i in range(n_fps)
            if _safe_str(fp_block_type[i]) == "Tower" and fp_match_method[i] != "unmatched"
        ]
        if non_unmatched_towers:
            sib_hits = gpd.sjoin(
                fps_proj.iloc[non_unmatched_towers][["geometry"]],
                fps_proj.iloc[eligible_podiums][["geometry"]],
                how="inner",
                predicate="intersects",
            )
            for t_i, p_i in zip(sib_hits.index.tolist(), sib_hits["index_right"].tolist()):
                t_idx, p_idx = int(t_i), int(p_i)
                tg = fps_proj_geoms[t_idx]
                pg = fps_proj_geoms[p_idx]
                if tg.area <= 0 or tg.intersection(pg).area / tg.area < 0.50:
                    continue
                if fp_match_method[t_idx] == "ambiguous":
                    pod_sibling_years[p_idx].add(-1)
                elif fp_permit_year[t_idx] is not None:
                    pod_sibling_years[p_idx].add(int(fp_permit_year[t_idx]))
                    pod_sibling_names[p_idx].append((fp_name_en[t_idx], fp_name_zh[t_idx]))
                    pod_sibling_t_indices[p_idx].append(t_idx)

    if eligible_podiums and p_c1_towers:
        p_c_hits = gpd.sjoin(
            fps_proj.iloc[p_c1_towers][["geometry"]],
            fps_proj.iloc[eligible_podiums][["geometry"]],
            how="inner",
            predicate="intersects",
        )
        t_to_pods: dict[int, list[tuple[int, float]]] = defaultdict(list)
        for t_i, p_i in zip(p_c_hits.index.tolist(), p_c_hits["index_right"].tolist()):
            t_idx, p_idx = int(t_i), int(p_i)
            tg = fps_proj_geoms[t_idx]
            pg = fps_proj_geoms[p_idx]
            if tg.area <= 0:
                continue
            ov_frac = tg.intersection(pg).area / tg.area
            if ov_frac >= 0.50:
                t_to_pods[t_idx].append((p_idx, ov_frac))

        for t_idx, plist in t_to_pods.items():
            p_years = {int(fp_permit_year[p_i]) for p_i, _ in plist if fp_permit_year[p_i] is not None}
            if len(p_years) != 1:
                continue
            p_idx, _ = max(plist, key=lambda pair: pair[1])
            p_yr = int(fp_permit_year[p_idx])  # type: ignore[arg-type]
            sib_yrs = pod_sibling_years.get(p_idx, set())
            if sib_yrs and sib_yrs != {p_yr}:
                continue
            p_rec_id = fp_matched_id[p_idx]
            p_r_i = rec_id_to_idx.get(p_rec_id) if p_rec_id else None
            p_ae = rec_addr_en[p_r_i] if p_r_i is not None else None
            p_az = rec_addr_zh[p_r_i] if p_r_i is not None else None
            agreed = (
                _estate_names_agree(fp_name_en[t_idx], fp_name_zh[t_idx], fp_name_en[p_idx], fp_name_zh[p_idx])
                or _estate_names_agree(fp_name_en[t_idx], fp_name_zh[t_idx], p_ae, p_az)
                or any(
                    _estate_names_agree(fp_name_en[t_idx], fp_name_zh[t_idx], sne, snz)
                    for sne, snz in pod_sibling_names.get(p_idx, [])
                )
            )
            if not agreed:
                continue
            fp_matched_id[t_idx] = p_rec_id
            fp_permit_year[t_idx] = p_yr
            fp_usage_en[t_idx] = fp_usage_en[p_idx]
            fp_district_en[t_idx] = fp_district_en[p_idx]
            fp_match_method[t_idx] = "podium-inherited"
            fp_match_conf[t_idx] = "medium"
            pod_sibling_years[p_idx].add(p_yr)
            pod_sibling_t_indices[p_idx].append(t_idx)

    # Pass C2: Unnamed stepped/terraced tower sub-blocks (e.g., H Zentre) on single-year podiums
    p_c2_towers = [
        i
        for i in unmatched_tower_indices
        if fp_match_method[i] == "unmatched"
        and (_safe_float(fp_height[i]) or 0.0) >= 8.0
        and _safe_str(fp_name_en[i]) is None
        and _safe_str(fp_name_zh[i]) is None
    ]
    if eligible_podiums and p_c2_towers:
        p_c2_hits = gpd.sjoin(
            fps_proj.iloc[p_c2_towers][["geometry"]],
            fps_proj.iloc[eligible_podiums][["geometry"]],
            how="inner",
            predicate="intersects",
        )
        t_to_pods_c2: dict[int, list[tuple[int, float]]] = defaultdict(list)
        for t_i, p_i in zip(p_c2_hits.index.tolist(), p_c2_hits["index_right"].tolist()):
            t_idx, p_idx = int(t_i), int(p_i)
            tg = fps_proj_geoms[t_idx]
            pg = fps_proj_geoms[p_idx]
            if tg.area <= 0:
                continue
            ov_frac = tg.intersection(pg).area / tg.area
            if ov_frac >= 0.80:
                t_to_pods_c2[t_idx].append((p_idx, ov_frac))

        for t_idx, plist in t_to_pods_c2.items():
            p_years = {int(fp_permit_year[p_i]) for p_i, _ in plist if fp_permit_year[p_i] is not None}
            if len(p_years) != 1:
                continue
            p_idx, _ = max(plist, key=lambda pair: pair[1])
            p_yr = int(fp_permit_year[p_idx])  # type: ignore[arg-type]
            sib_yrs = pod_sibling_years.get(p_idx, set())
            if sib_yrs != {p_yr}:
                continue
            sibs = [s for s in pod_sibling_t_indices.get(p_idx, []) if fp_matched_id[s] is not None]
            if not sibs:
                continue
            tg = fps_proj_geoms[t_idx]
            t_be = _safe_float(fp_base_elev[t_idx])
            best_sib: tuple[int, float, int] | None = None  # (same_base_flag, -dist, s_idx)
            for s_idx in sibs:
                dist_s = float(tg.distance(fps_proj_geoms[s_idx]))
                s_be = _safe_float(fp_base_elev[s_idx])
                same_base = t_be is not None and s_be is not None and abs(t_be - s_be) <= 1.5
                if dist_s <= 1.0 or same_base:
                    cand = (1 if same_base else 0, -dist_s, s_idx)
                    if best_sib is None or cand > best_sib:
                        best_sib = cand
            if best_sib is None:
                continue
            st = best_sib[2]
            fp_matched_id[t_idx] = fp_matched_id[st]
            fp_permit_year[t_idx] = p_yr
            fp_usage_en[t_idx] = fp_usage_en[st]
            fp_district_en[t_idx] = fp_district_en[st]
            fp_match_method[t_idx] = "podium-inherited"
            fp_match_conf[t_idx] = "medium"

    fp_ambiguous_years: list[str | None] = [None] * n_fps
    for fp_idx in range(n_fps):
        if fp_match_method[fp_idx] == "ambiguous":
            yrs = {
                _safe_int(rec_permit_year[r])
                for r in fp_to_bd_records.get(fp_idx, [])
                if pd.notna(rec_permit_year[r])
            }
            fp_ambiguous_years[fp_idx] = _format_ambiguous_years({y for y in yrs if y is not None})

    matched_polygons = sum(1 for m in fp_match_method if m not in ("unmatched", "ambiguous"))
    ambiguous_polygons = sum(1 for m in fp_match_method if m == "ambiguous")
    rerouted_tower_fps = sum(1 for m in fp_match_method if m == "podium-tower-reroute")
    swapped_type_tower_fps = sum(1 for m in fp_match_method if m == "swapped-type-containment")
    name_verified_prox_fps = sum(1 for m in fp_match_method if m == "name-verified-proximity")
    podium_inherited_tower_fps = sum(1 for m in fp_match_method if m == "podium-inherited")
    tower_linked_podium_fps = sum(1 for m in fp_match_method if m == "tower-linked-podium")

    records["footprintId"] = rec_footprint_id
    records["matchMethod"] = rec_match_method
    records["matchConfidence"] = rec_match_conf
    records["nameEn"] = rec_name_en
    records["nameZh"] = rec_name_zh
    records["heightMeters"] = rec_height
    records["baseElevation"] = rec_base_elev
    records["roofElevation"] = rec_roof_elev
    records["permitYear"] = pd.array(rec_permit_year, dtype="Int64")
    records["storeys"] = pd.array(rec_storeys, dtype="Int64")

    fps["matchedRecordId"] = fp_matched_id
    fps["permitYear"] = pd.array(fp_permit_year, dtype="Int64")
    fps["usageEn"] = fp_usage_en
    fps["districtEn"] = fp_district_en
    fps["matchMethod"] = fp_match_method
    fps["matchConfidence"] = fp_match_conf
    fps["ambiguousYears"] = fp_ambiguous_years

    output_parquet.parent.mkdir(parents=True, exist_ok=True)
    records.to_parquet(output_parquet, index=False)
    fps.to_parquet(output_footprints_parquet, index=False)

    # Compute exact metrics for report
    in_bbox_df = records[in_bbox_mask]
    in_bbox_total = len(in_bbox_df)
    method_counts = in_bbox_df["matchMethod"].value_counts().to_dict()
    conf_counts = in_bbox_df["matchConfidence"].value_counts().to_dict()

    matched_in_bbox = int((in_bbox_df["matchMethod"] != "unmatched").sum())
    unmatched_in_bbox = in_bbox_total - matched_in_bbox
    high_conf = int((in_bbox_df["matchConfidence"] == "high").sum())

    # Representative examples
    def _sample(mask: pd.Series, limit: int = 5) -> list[dict[str, Any]]:
        sub = in_bbox_df[mask].head(limit)
        out: list[dict[str, Any]] = []
        for _, row in sub.iterrows():
            out.append(
                {
                    "id": _safe_str(row["id"]),
                    "nameEn": _safe_str(row["nameEn"]),
                    "addressEn": _safe_str(row["addressEn"]),
                    "permitYear": _safe_int(row["permitYear"]),
                    "buildingType": _safe_str(row["buildingType"]),
                    "heightMeters": _safe_float(row["heightMeters"]),
                    "matchMethod": _safe_str(row["matchMethod"]),
                    "matchConfidence": _safe_str(row["matchConfidence"]),
                }
            )
        return out

    report: dict[str, Any] = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "crsForMatching": CRS_HK1980,
        "coverageBbox": list(coverage_bbox) if coverage_bbox else None,
        "totalAgeRecordsTerritory": len(records),
        "ageRecordsInCoverageBbox": in_bbox_total,
        "totalFootprints": len(fps),
        "sharedIdOverlapCount": len(shared_id_overlap),
        "matchedBySharedId": 0,
        "matchedByContainment": int(method_counts.get("point-in-polygon", 0)),
        "matchedByProximity": int(method_counts.get("verified-proximity", 0)),
        "reroutedTowerFootprints": rerouted_tower_fps,
        "swappedTypeTowerFootprints": swapped_type_tower_fps,
        "nameVerifiedProximityFootprints": name_verified_prox_fps,
        "podiumInheritedTowerFootprints": podium_inherited_tower_fps,
        "towerLinkedPodiumFootprints": tower_linked_podium_fps,
        "matchedAgeRecordsInBbox": matched_in_bbox,
        "unmatchedAgeRecordsInBbox": unmatched_in_bbox,
        "ambiguousAgeRecords": len(ambiguous_bd),
        "conflictingYearAgeRecords": conflicting_year_bd,
        "matchedFootprints": matched_polygons,
        "ambiguousFootprints": ambiguous_polygons,
        "footprintsWithoutAge": len(fps) - matched_polygons - ambiguous_polygons,
        "footprintsWithHeight": int(fps["heightMeters"].notna().sum()),
        "matchRateInBboxPct": round(matched_in_bbox / max(in_bbox_total, 1) * 100, 1),
        "highConfidenceCount": high_conf,
        "highConfidenceRateInBboxPct": round(high_conf / max(in_bbox_total, 1) * 100, 1),
        "confidenceBreakdownInBbox": {k: int(v) for k, v in conf_counts.items()},
        "examples": {
            "highConfidence": _sample(in_bbox_df["matchConfidence"] == "high"),
            "proximity": _sample(in_bbox_df["matchMethod"] == "verified-proximity"),
            "ambiguous": _sample(in_bbox_df["matchConfidence"] == "ambiguous"),
            "unmatched": _sample((in_bbox_df["matchMethod"] == "unmatched") & (in_bbox_df["matchConfidence"] != "ambiguous")),
        },
    }

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    # Save unmatched records inside coverage bbox for manual inspection
    unmatched_df = in_bbox_df[in_bbox_df["matchMethod"] == "unmatched"][
        ["id", "addressEn", "addressZh", "districtEn", "buildingType", "permitYear", "latitude", "longitude", "matchConfidence"]
    ]
    unmatched_df.to_csv(unmatched_csv_path, index=False, encoding="utf-8-sig")

    print(
        f"[match] In-bbox BD records: {matched_in_bbox:,}/{in_bbox_total:,} matched "
        f"({report['matchRateInBboxPct']}%) | Polygons matched: {matched_polygons:,}/{len(fps):,} "
        f"| Ambiguous polygons: {ambiguous_polygons:,} → {report_path}"
    )
    return records, fps, report


if __name__ == "__main__":
    rec_df = pd.read_parquet(PROCESSED_DIR / "building-records.parquet")
    fp_gdf = gpd.read_parquet(PROCESSED_DIR / "building-footprints.parquet")
    match_buildings(rec_df, fp_gdf, coverage_bbox=FOOTPRINT_REGIONS["harbour"])
