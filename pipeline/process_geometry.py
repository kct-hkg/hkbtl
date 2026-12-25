"""Validate and normalize Lands Department building polygons into Parquet."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd
from shapely.geometry import shape
from shapely.validation import make_valid

from pipeline.config import CRS_HK1980, CRS_WGS84, PROCESSED_DIR


def derive_physical_height(base_height: Any, top_height: Any) -> float | None:
    """Derive building height above base strictly as TopHeight - BaseHeight.

    TopHeight and BaseHeight are elevations above HKPD (sea level).
    Returns None if either value is missing/non-finite or TopHeight <= BaseHeight.
    """
    if base_height is None or top_height is None:
        return None
    try:
        base = float(base_height)
        top = float(top_height)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(base) and math.isfinite(top)):
        return None
    diff = top - base
    if diff <= 0:
        return None
    return round(diff, 1)


def _clean_str(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    return s if s and s.lower() != "none" and s.lower() != "nan" else None


def _clean_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return round(f, 1) if math.isfinite(f) else None


def _clean_int(val: Any) -> int | None:
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f):
        return None
    return int(round(f))


def _load_ndjson_footprints(path: Path) -> gpd.GeoDataFrame:
    """Stream newline-delimited GeoJSON features directly into a GeoDataFrame."""
    rows: list[dict[str, Any]] = []
    geoms: list[Any] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            feat = json.loads(line)
            geom_raw = feat.get("geometry")
            if not geom_raw:
                continue
            props = feat.get("properties") or {}
            rows.append(props)
            geoms.append(shape(geom_raw))
    return gpd.GeoDataFrame(rows, geometry=geoms, crs=CRS_WGS84)


def process_footprints(
    raw_geojson_path: Path,
    output_path: Path = PROCESSED_DIR / "building-footprints.parquet",
) -> gpd.GeoDataFrame:
    """Load raw WFS/REST GeoJSON or NDJSON, repair geometry, filter Active, derive heights."""
    if raw_geojson_path.suffix.lower() in {".ndjson", ".geojsonseq", ".geojsonl"}:
        gdf = _load_ndjson_footprints(raw_geojson_path)
    else:
        gdf = gpd.read_file(raw_geojson_path)
    total_raw = len(gdf)
    if gdf.crs is None:
        gdf = gdf.set_crs(CRS_WGS84)
    elif gdf.crs.to_string() != CRS_WGS84:
        gdf = gdf.to_crs(CRS_WGS84)

    # Filter to Active structures, reporting non-active count honestly
    if "Status" in gdf.columns:
        active_mask = gdf["Status"].astype(str).str.strip().str.lower() == "active"
        inactive_count = int((~active_mask).sum())
        gdf = gdf[active_mask].copy()
    else:
        inactive_count = 0

    # Repair invalid polygons if any
    invalid_mask = ~gdf.geometry.is_valid
    invalid_before = int(invalid_mask.sum())
    if invalid_before > 0:
        gdf.loc[invalid_mask, "geometry"] = gdf.loc[invalid_mask, "geometry"].apply(make_valid)

    # Keep only Polygon / MultiPolygon geometries
    gdf = gdf[gdf.geometry.notna() & gdf.geometry.geom_type.isin(["Polygon", "MultiPolygon"])].copy()

    # Deduplicate by OBJECTID
    if "OBJECTID" in gdf.columns:
        gdf = gdf.drop_duplicates(subset=["OBJECTID"]).copy()

    # Compute metric area in EPSG:2326
    area_series = gdf.to_crs(CRS_HK1980).geometry.area.round(1)

    base_col = gdf["BaseHeight"].tolist() if "BaseHeight" in gdf.columns else [None] * len(gdf)
    top_col = gdf["TopHeight"].tolist() if "TopHeight" in gdf.columns else [None] * len(gdf)

    normalized = gpd.GeoDataFrame(
        {
            "footprintId": gdf["OBJECTID"].astype(int).astype(str).values,
            "landsdBuildingId": pd.array(
                [_clean_int(v) for v in gdf["BuildingID"].tolist()], dtype="Int64"
            )
            if "BuildingID" in gdf.columns
            else None,
            "csuid": [_clean_str(v) for v in gdf["BuildingCSUID"].tolist()]
            if "BuildingCSUID" in gdf.columns
            else None,
            "blockType": [_clean_str(v) for v in gdf["BuildingBlockType"].tolist()]
            if "BuildingBlockType" in gdf.columns
            else None,
            "nameEn": [_clean_str(v) for v in gdf["BuildingNameEN"].tolist()]
            if "BuildingNameEN" in gdf.columns
            else None,
            "nameZh": [_clean_str(v) for v in gdf["BuildingNameTC"].tolist()]
            if "BuildingNameTC" in gdf.columns
            else None,
            "baseElevation": [_clean_float(v) for v in base_col],
            "roofElevation": [_clean_float(v) for v in top_col],
            "heightMeters": [derive_physical_height(b, t) for b, t in zip(base_col, top_col)],
            "storeys": pd.array(
                [_clean_int(v) for v in gdf["Storeys"].tolist()], dtype="Int64"
            )
            if "Storeys" in gdf.columns
            else None,
            "dateStamp": [_clean_str(v) for v in gdf["DateStamp"].tolist()]
            if "DateStamp" in gdf.columns
            else None,
            "areaSqm": area_series.values,
        },
        geometry=gdf.geometry.values,
        crs=CRS_WGS84,
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    normalized.to_parquet(output_path, index=False)

    with_height = int(normalized["heightMeters"].notna().sum())
    with_name = int((normalized["nameEn"].notna() | normalized["nameZh"].notna()).sum())
    print(
        f"[process_geometry] {len(normalized):,} active footprints "
        f"(raw={total_raw:,}, inactive_dropped={inactive_count:,}, invalid_repaired={invalid_before:,}, "
        f"with_height={with_height:,}, with_name={with_name:,}) → {output_path}"
    )
    return normalized
