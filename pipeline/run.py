"""CLI orchestrator for the HK ChronoBuild data pipeline."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import geopandas as gpd
import pandas as pd

from pipeline.config import (
    DEFAULT_FOOTPRINT_REGION,
    FOOTPRINT_REGIONS,
    PROCESSED_DIR,
    RAW_BD_DIR,
    RAW_LANDSD_DIR,
    REPORTS_DIR,
)
from pipeline.download import download_bd_data
from pipeline.download_footprints import download_footprints
from pipeline.enrich_names import enrich_building_names
from pipeline.export_geojson import export_web_assets
from pipeline.fetch_market_data import fetch_and_export_market_data
from pipeline.generate_seo_pages import generate_seo_pages
from pipeline.generate_statistics import generate_statistics
from pipeline.inspect_data import profile_bd_csv
from pipeline.match_buildings import match_buildings
from pipeline.normalize import normalize_bd_csv
from pipeline.process_geometry import process_footprints
from pipeline.validate import validate_web_assets


def _find_bd_csv() -> Path:
    files = sorted(RAW_BD_DIR.glob("*.csv"))
    if not files:
        raise FileNotFoundError("Buildings Department CSV not found. Run --stage download first.")
    return files[0]


def main() -> None:
    parser = argparse.ArgumentParser(description="HK ChronoBuild geospatial data pipeline")
    parser.add_argument(
        "--stage",
        choices=[
            "download",
            "profile",
            "normalize",
            "footprints",
            "match",
            "enrich",
            "market",
            "export",
            "seo",
            "validate",
            "all",
        ],
        default="all",
        help="Pipeline stage to execute (default: all)",
    )
    parser.add_argument("--local-file", type=Path, default=None, help="Import local BD CSV/ZIP instead of downloading")
    parser.add_argument(
        "--footprints-region",
        choices=list(FOOTPRINT_REGIONS.keys()),
        default=DEFAULT_FOOTPRINT_REGION,
        help=f"LandsD footprint region preset (default: {DEFAULT_FOOTPRINT_REGION})",
    )
    parser.add_argument("--skip-footprints", action="store_true", help="Build 2D-only assets without LandsD WFS")
    parser.add_argument("--skip-rvd", action="store_true", help="Skip RVD Names of Buildings enrichment")
    parser.add_argument("--skip-market", action="store_true", help="Skip RVD / Land Registry / HA market statistics")
    parser.add_argument("--skip-seo", action="store_true", help="Skip generating static SEO HTML pages, llms.txt & sitemap.xml")
    parser.add_argument("--force", action="store_true", help="Re-download even if cached files exist")
    args = parser.parse_args()

    stage = args.stage
    region = args.footprints_region
    coverage_bbox = FOOTPRINT_REGIONS[region]

    if stage in ("download", "all"):
        csv_path = download_bd_data(local_file=args.local_file, force=args.force)
    elif stage in ("profile", "normalize"):
        csv_path = _find_bd_csv()
    else:
        csv_path = None

    if stage in ("profile", "all") and csv_path is not None:
        profile_bd_csv(csv_path)

    if stage in ("normalize", "all") and csv_path is not None:
        records_df = normalize_bd_csv(csv_path)
    elif stage in ("match", "enrich", "export", "seo"):
        matched_p = PROCESSED_DIR / "matched-buildings.parquet"
        norm_p = PROCESSED_DIR / "building-records.parquet"
        records_df = pd.read_parquet(matched_p if (stage in ("enrich", "export", "seo") and matched_p.is_file()) else norm_p)
    else:
        records_df = None

    footprints_gdf: gpd.GeoDataFrame | None = None
    matching_report: dict | None = None

    if not args.skip_footprints:
        if stage in ("footprints", "all"):
            raw_fp = download_footprints(region=region, force=args.force)
            footprints_gdf = process_footprints(raw_fp)
        elif stage in ("match", "enrich", "export"):
            matched_fp_p = PROCESSED_DIR / "matched-footprints.parquet"
            norm_fp_p = PROCESSED_DIR / "building-footprints.parquet"
            target_fp = matched_fp_p if (stage in ("enrich", "export") and matched_fp_p.is_file()) else norm_fp_p
            if target_fp.is_file():
                footprints_gdf = gpd.read_parquet(target_fp)

        if stage in ("match", "all") and records_df is not None and footprints_gdf is not None:
            records_df, footprints_gdf, matching_report = match_buildings(
                records_df,
                footprints_gdf,
                coverage_bbox=coverage_bbox,
            )
    else:
        coverage_bbox = None

    if not args.skip_rvd and stage in ("enrich", "all") and records_df is not None:
        records_df, footprints_gdf, _ = enrich_building_names(
            records_df,
            footprints_gdf=footprints_gdf,
            force_download=args.force,
        )

    if not args.skip_market and stage in ("market", "all"):
        fetch_and_export_market_data(force=args.force)

    if stage in ("export", "all") and records_df is not None:
        if matching_report is None and (REPORTS_DIR / "matching-report.json").is_file():
            matching_report = json.loads((REPORTS_DIR / "matching-report.json").read_text(encoding="utf-8"))
        generate_statistics(
            records_df,
            footprints_gdf=footprints_gdf,
            matching_report=matching_report,
            coverage_bbox=coverage_bbox,
        )
        export_web_assets(records_df, footprints_gdf=footprints_gdf, region=region)

    if not args.skip_seo and stage in ("seo", "export", "all") and records_df is not None:
        generate_seo_pages(records_df=records_df, force=args.force)

    if stage in ("validate", "all"):
        errors = validate_web_assets()
        if errors:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
