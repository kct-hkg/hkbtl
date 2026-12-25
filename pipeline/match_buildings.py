"""Match Buildings Department age points to Lands Department polygons in EPSG:2326."""

from __future__ import annotations

import json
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
