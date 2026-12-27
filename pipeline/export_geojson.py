"""Export compact static GeoJSON, PMTiles 3D vector tiles, detail lookup, search index, and metadata."""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd
from shapely.geometry import mapping

from pipeline.config import (
    BD_DATASET_PAGE,
    BD_DOWNLOAD_URL,
    LANDSD_CSDI_PORTAL,
    LANDSD_DATASET_PAGE,
    PMTILES_LAYER_NAME,
    PROCESSED_DIR,
    RAW_BD_DIR,
    RAW_LANDSD_DIR,
    RAW_RVD_DIR,
    RVD_DATASET_PAGE,
    RVD_NT_URL,
    RVD_URBAN_URL,
    TYPE_CODE_MAP,
    USAGE_CODE_MAP,
    WEB_PUBLIC_DATA_DIR,
)


def _round_coords(coords: Any, precision: int = 6) -> Any:
    if isinstance(coords, (list, tuple)):
        if len(coords) >= 2 and isinstance(coords[0], (int, float)) and isinstance(coords[1], (int, float)):
            return [round(float(coords[0]), precision), round(float(coords[1]), precision)]
        return [_round_coords(c, precision) for c in coords]
    return coords


def _opt_str(val: Any) -> str | None:
    if val is None or (isinstance(val, float) and pd.isna(val)) or pd.isna(val):
        return None
    s = str(val).strip()
    return s if s else None


def _opt_int(val: Any) -> int | None:
    if val is None or pd.isna(val):
        return None
    return int(val)


def _opt_float(val: Any, digits: int = 1) -> float | None:
    if val is None or pd.isna(val):
        return None
    return round(float(val), digits)


def _build_pmtiles_from_ndjson(ndjson_path: Path, pmtiles_path: Path) -> Path:
    """Compile newline-delimited 3D building footprints into a static PMTiles v3 archive."""
    tippecanoe_bin = shutil.which("tippecanoe")
    if not tippecanoe_bin:
        raise RuntimeError("tippecanoe not found on PATH; cannot build buildings-3d.pmtiles")

    cmd = [
        tippecanoe_bin,
        "-o",
        str(pmtiles_path),
        "-l",
        PMTILES_LAYER_NAME,
        "--force",
        "--read-parallel",
        "-Z12",
        "-z15",
        "--no-feature-limit",
        "--no-tile-size-limit",
        "--detect-shared-borders",
        "--simplification=2",
        "--quiet",
        str(ndjson_path),
    ]
    print(f"[export] Building PMTiles archive → {pmtiles_path} ...")
    subprocess.run(cmd, check=True)
    return pmtiles_path


def detail_shard_key(rec_id: str) -> str:
    """Deterministic 2-hex-digit shard key (00..ff) using 32-bit FNV-1a hash."""
    h = 2166136261
    for b in rec_id.encode("utf-8"):
        h ^= b
        h = (h * 16777619) & 0xFFFFFFFF
    return f"{h & 0xFF:02x}"


def write_detail_shards(details_map: dict[str, dict[str, Any]], details_dir: Path) -> tuple[int, int]:
    """Write building details into 256 static JSON shards (00.json..ff.json).

    Returns (shard_count, total_bytes).
    """
    if details_dir.exists():
        shutil.rmtree(details_dir)
    details_dir.mkdir(parents=True, exist_ok=True)

    buckets: dict[str, dict[str, dict[str, Any]]] = {f"{i:02x}": {} for i in range(256)}
    for rec_id, obj in details_map.items():
        buckets[detail_shard_key(rec_id)][rec_id] = obj

    total_bytes = 0
    for key, bucket in buckets.items():
        shard_path = details_dir / f"{key}.json"
        payload = json.dumps(bucket, ensure_ascii=False, separators=(",", ":"))
        shard_path.write_text(payload, encoding="utf-8")
        total_bytes += shard_path.stat().st_size
    return len(buckets), total_bytes


def export_web_assets(
    records_df: pd.DataFrame,
    footprints_gdf: gpd.GeoDataFrame | None = None,
    region: str = "full",
    output_dir: Path = WEB_PUBLIC_DATA_DIR,
) -> dict[str, Path]:
    """Export all static browser assets with compact keys and WGS84 [lng, lat] order."""
    output_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}

    # 1. Territory-wide building points GeoJSON (all 51,354 real BD records)
    point_features: list[dict[str, Any]] = []
    details_map: dict[str, dict[str, Any]] = {}
    search_items: list[dict[str, Any]] = []

    for row in records_df.itertuples(index=False):
        rec_id = str(row.id)
        lat = round(float(row.latitude), 6)
        lng = round(float(row.longitude), 6)
        permit_year = _opt_int(getattr(row, "permitYear", None))
        btype = _opt_str(getattr(row, "buildingType", None))
        usage = _opt_str(getattr(row, "usageEn", None))
        district_en = _opt_str(getattr(row, "districtEn", None))
        district_zh = _opt_str(getattr(row, "districtZh", None))
        matched = 1 if _opt_str(getattr(row, "footprintId", None)) is not None else 0

        point_features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [lng, lat]},
                "properties": {
                    "id": rec_id,
                    "y": permit_year,
                    "t": TYPE_CODE_MAP.get(btype or "", "X"),
                    "u": USAGE_CODE_MAP.get(usage or "", "X"),
                    "d": district_en,
                    "m": matched,
                },
            }
        )

        name_en = _opt_str(getattr(row, "nameEn", None))
        name_zh = _opt_str(getattr(row, "nameZh", None))
        name_source = _opt_str(getattr(row, "nameSource", None))
        addr_en = _opt_str(getattr(row, "addressEn", None))
        addr_zh = _opt_str(getattr(row, "addressZh", None))
        permit_no = _opt_str(getattr(row, "permitNumber", None))
        former_raw = _opt_str(getattr(row, "formerNamesJson", None))
        former_list: list[dict[str, Any]] = []
        if former_raw:
            try:
                parsed = json.loads(former_raw)
                if isinstance(parsed, list):
                    former_list = parsed
            except json.JSONDecodeError:
                former_list = []

        detail_obj: dict[str, Any] = {
            "id": rec_id,
            "sourceId": _opt_str(getattr(row, "sourceId", None)),
            "blockId": _opt_str(getattr(row, "blockId", None)),
            "nameEn": name_en,
            "nameZh": name_zh,
            "addressEn": addr_en,
            "addressZh": addr_zh,
            "districtEn": district_en,
            "districtZh": district_zh,
            "regionEn": _opt_str(getattr(row, "regionEn", None)),
            "regionZh": _opt_str(getattr(row, "regionZh", None)),
            "permitNumber": permit_no,
            "permitDate": _opt_str(getattr(row, "permitDate", None)),
            "permitYear": permit_year,
            "buildingType": btype,
            "buildingTypeZh": _opt_str(getattr(row, "buildingTypeZh", None)),
            "usageEn": usage,
            "usageZh": _opt_str(getattr(row, "usageZh", None)),
            "heightMeters": _opt_float(getattr(row, "heightMeters", None), 1),
            "baseElevation": _opt_float(getattr(row, "baseElevation", None), 1),
            "roofElevation": _opt_float(getattr(row, "roofElevation", None), 1),
            "storeys": _opt_int(getattr(row, "storeys", None)),
            "footprintId": _opt_str(getattr(row, "footprintId", None)),
            "matchMethod": _opt_str(getattr(row, "matchMethod", None)) or "unmatched",
            "matchConfidence": _opt_str(getattr(row, "matchConfidence", None)) or "unknown",
            "lat": lat,
            "lng": lng,
        }
        if name_source:
            detail_obj["nameSource"] = name_source
        if former_list:
            detail_obj["formerNames"] = former_list
        details_map[rec_id] = detail_obj

        search_obj: dict[str, Any] = {
            "i": rec_id,
            "ne": name_en,
            "nt": name_zh,
            "ae": addr_en,
            "ac": addr_zh,
            "de": district_en,
            "dc": district_zh,
            "p": permit_no,
            "y": permit_year,
            "la": lat,
            "ln": lng,
        }
        if former_list:
            seen_fn: list[str] = []
            for entry in former_list:
                for k in ("nameZh", "nameEn"):
                    v = entry.get(k)
                    if isinstance(v, str) and v.strip() and v.strip() not in seen_fn:
                        seen_fn.append(v.strip())
            if seen_fn:
                search_obj["fn"] = " · ".join(seen_fn)
        search_items.append(search_obj)

    points_path = output_dir / "buildings-points.geojson"
    points_path.write_text(
        json.dumps(
            {"type": "FeatureCollection", "features": point_features},
            ensure_ascii=False,
            separators=(",", ":"),
        ),
        encoding="utf-8",
    )
    paths["points"] = points_path

    # Export 256 static detail shards for on-demand browser fetching (~16 KB gzip each)
    details_dir = output_dir / "details"
    shard_count, shard_bytes = write_detail_shards(details_map, details_dir)
    print(f"[export] details shards: {shard_count} files ({shard_bytes / (1024 * 1024):.2f} MB raw total)")
    legacy_details = output_dir / "building-details.json"
    if legacy_details.is_file():
        legacy_details.unlink()

    search_path = output_dir / "search-index.json"
    search_path.write_text(
        json.dumps(search_items, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    paths["search"] = search_path

    # 2. 3D Building footprints → streaming NDJSON → PMTiles vector tiles
    if footprints_gdf is not None and len(footprints_gdf) > 0:
        PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
        ndjson_path = PROCESSED_DIR / "buildings-3d.ndjson"
        simplified_geoms = footprints_gdf.geometry.simplify(0.000002, preserve_topology=True)

        fids = footprints_gdf["footprintId"].astype(str).tolist()
        ids = footprints_gdf["matchedRecordId"].tolist() if "matchedRecordId" in footprints_gdf.columns else [None] * len(footprints_gdf)
        years = footprints_gdf["permitYear"].tolist() if "permitYear" in footprints_gdf.columns else [None] * len(footprints_gdf)
        heights = footprints_gdf["heightMeters"].tolist() if "heightMeters" in footprints_gdf.columns else [None] * len(footprints_gdf)
        bases = footprints_gdf["baseElevation"].tolist() if "baseElevation" in footprints_gdf.columns else [None] * len(footprints_gdf)
        roofs = footprints_gdf["roofElevation"].tolist() if "roofElevation" in footprints_gdf.columns else [None] * len(footprints_gdf)
        storeys_col = footprints_gdf["storeys"].tolist() if "storeys" in footprints_gdf.columns else [None] * len(footprints_gdf)
        names_en = footprints_gdf["nameEn"].tolist() if "nameEn" in footprints_gdf.columns else [None] * len(footprints_gdf)
        names_zh = footprints_gdf["nameZh"].tolist() if "nameZh" in footprints_gdf.columns else [None] * len(footprints_gdf)
        btypes = footprints_gdf["blockType"].tolist() if "blockType" in footprints_gdf.columns else [None] * len(footprints_gdf)
        usages = footprints_gdf["usageEn"].tolist() if "usageEn" in footprints_gdf.columns else [None] * len(footprints_gdf)
        districts = footprints_gdf["districtEn"].tolist() if "districtEn" in footprints_gdf.columns else [None] * len(footprints_gdf)
        confs = footprints_gdf["matchConfidence"].tolist() if "matchConfidence" in footprints_gdf.columns else [None] * len(footprints_gdf)
        methods = footprints_gdf["matchMethod"].tolist() if "matchMethod" in footprints_gdf.columns else [None] * len(footprints_gdf)
        special_methods = {
            "swapped-type-containment",
            "podium-tower-reroute",
            "podium-inherited",
            "tower-linked-podium",
        }

        with ndjson_path.open("w", encoding="utf-8") as fh:
            for idx, geom_s in enumerate(simplified_geoms):
                if geom_s is None or geom_s.is_empty:
                    continue
                gmap = mapping(geom_s)
                gmap["coordinates"] = _round_coords(gmap["coordinates"], precision=6)
                usage = _opt_str(usages[idx])
                method_val = _opt_str(methods[idx])
                raw_props: dict[str, Any] = {
                    "fid": fids[idx],
                    "id": _opt_str(ids[idx]),
                    "y": _opt_int(years[idx]),
                    "h": _opt_float(heights[idx], 1),
                    "be": _opt_float(bases[idx], 1),
                    "re": _opt_float(roofs[idx], 1),
                    "st": _opt_int(storeys_col[idx]),
                    "ne": _opt_str(names_en[idx]),
                    "nt": _opt_str(names_zh[idx]),
                    "bt": _opt_str(btypes[idx]),
                    "u": USAGE_CODE_MAP.get(usage, None) if usage else None,
                    "d": _opt_str(districts[idx]),
                    "mc": _opt_str(confs[idx]) or "unknown",
                    "mm": method_val if method_val in special_methods else None,
                }
                # Strip nulls for lean vector tiles
                props = {k: v for k, v in raw_props.items() if v is not None}
                fh.write(
                    json.dumps(
                        {"type": "Feature", "geometry": gmap, "properties": props},
                        ensure_ascii=False,
                        separators=(",", ":"),
                    )
                )
                fh.write("\n")

        pmtiles_path = output_dir / "buildings-3d.pmtiles"
        _build_pmtiles_from_ndjson(ndjson_path, pmtiles_path)
        paths["footprints3d"] = pmtiles_path

        # Remove legacy buildings-3d.geojson so Docker image does not ship stale duplicate data
        legacy_geojson = output_dir / "buildings-3d.geojson"
        if legacy_geojson.is_file():
            legacy_geojson.unlink()

    # 3. Metadata & attribution manifest
    bd_manifest: dict[str, Any] = {}
    bd_manifest_path = RAW_BD_DIR / "download-manifest.json"
    if bd_manifest_path.is_file():
        bd_manifest = json.loads(bd_manifest_path.read_text(encoding="utf-8"))

    ld_manifest: dict[str, Any] = {}
    ld_manifest_path = RAW_LANDSD_DIR / f"buildings-{region}-manifest.json"
    if ld_manifest_path.is_file():
        ld_manifest = json.loads(ld_manifest_path.read_text(encoding="utf-8"))

    rvd_manifest: dict[str, Any] = {}
    rvd_manifest_path = RAW_RVD_DIR / "rvd-manifest.json"
    if rvd_manifest_path.is_file():
        rvd_manifest = json.loads(rvd_manifest_path.read_text(encoding="utf-8"))

    metadata = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "project": "HK ChronoBuild (香港樓齡時光機)",
        "sources": {
            "buildingsDepartment": {
                "name": "Building information and age records (BDBIAR)",
                "nameZh": "樓宇資料及樓齡紀錄",
                "provider": "Buildings Department, HKSAR",
                "providerZh": "香港特別行政區政府屋宇署",
                "datasetPage": BD_DATASET_PAGE,
                "downloadUrl": BD_DOWNLOAD_URL,
                "downloadedAt": bd_manifest.get("downloadedAt"),
                "csvSha256": bd_manifest.get("csvSha256"),
                "recordCount": len(records_df),
            },
            "landsDepartment": {
                "name": "Building (3D Footprints & Heights)",
                "nameZh": "建築物（平面圖及高度）",
                "provider": "Lands Department, HKSAR",
                "providerZh": "香港特別行政區政府地政總署",
                "datasetPage": LANDSD_DATASET_PAGE,
                "portalUrl": LANDSD_CSDI_PORTAL,
                "region": region,
                "bbox": ld_manifest.get("bbox"),
                "downloadedAt": ld_manifest.get("downloadedAt"),
                "featureCount": int(len(footprints_gdf)) if footprints_gdf is not None else 0,
            },
            "rvd": {
                "name": "Names of Buildings (Current & 2020–2026 Archive)",
                "nameZh": "樓宇名稱（現行及 2020–2026 歷史檔案）",
                "provider": "Rating and Valuation Department, HKSAR",
                "providerZh": "香港特別行政區政府差餉物業估價署",
                "datasetPage": RVD_DATASET_PAGE,
                "urbanUrl": RVD_URBAN_URL,
                "ntUrl": RVD_NT_URL,
                "downloadedAt": rvd_manifest.get("downloadedAt"),
                "recordCount": rvd_manifest.get("currentRecordCount", 0),
                "archiveYears": rvd_manifest.get("archiveYears", []),
            },
        },
        "files": {k: {"name": p.name, "bytes": p.stat().st_size} for k, p in paths.items()},
    }
    meta_path = output_dir / "metadata.json"
    meta_path.write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")
    paths["metadata"] = meta_path

    for k, p in paths.items():
        print(f"[export] {k}: {p.name} ({p.stat().st_size / (1024 * 1024):.2f} MB)")
    return paths
