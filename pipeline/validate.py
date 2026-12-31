"""Validate exported web assets for integrity, coordinate ordering, and stats consistency."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

from pipeline.config import HK_LAT_MAX, HK_LAT_MIN, HK_LNG_MAX, HK_LNG_MIN, WEB_PUBLIC_DATA_DIR
from pipeline.export_geojson import detail_shard_key


def validate_web_assets(data_dir: Path = WEB_PUBLIC_DATA_DIR) -> list[str]:
    """Validate all generated static data files. Returns list of errors (empty = pass)."""
    errors: list[str] = []
    required = [
        "buildings-points.geojson",
        "search-index.json",
        "statistics.json",
        "metadata.json",
    ]
    for name in required:
        if not (data_dir / name).is_file():
            errors.append(f"Missing required asset: {name}")

    details_dir = data_dir / "details"
    legacy_details = data_dir / "building-details.json"
    if not details_dir.is_dir() and not legacy_details.is_file():
        errors.append("Missing required asset: details/ shards (or building-details.json)")
    if errors:
        return errors

    points = json.loads((data_dir / "buildings-points.geojson").read_text(encoding="utf-8"))
    search_idx = json.loads((data_dir / "search-index.json").read_text(encoding="utf-8"))
    stats = json.loads((data_dir / "statistics.json").read_text(encoding="utf-8"))

    p_feats = points.get("features", [])
    if len(p_feats) != stats["totalRecords"]:
        errors.append(f"Point count {len(p_feats)} != stats.totalRecords {stats['totalRecords']}")

    if details_dir.is_dir():
        shard_files = sorted(details_dir.glob("*.json"))
        if len(shard_files) != 256:
            errors.append(f"Expected 256 detail shard files in details/, found {len(shard_files)}")
        detail_count = 0
        misplaced = 0
        for sf in shard_files:
            bucket = json.loads(sf.read_text(encoding="utf-8"))
            detail_count += len(bucket)
            for rec_id in bucket:
                if detail_shard_key(rec_id) != sf.stem:
                    misplaced += 1
        if detail_count != len(p_feats):
            errors.append(f"Sharded details count {detail_count} != point count {len(p_feats)}")
        if misplaced > 0:
            errors.append(f"Found {misplaced} records in the wrong detail shard.")
    else:
        details = json.loads(legacy_details.read_text(encoding="utf-8"))
        if len(details) != len(p_feats):
            errors.append(f"Details count {len(details)} != point count {len(p_feats)}")

    if len(search_idx) != len(p_feats):
        errors.append(f"Search index count {len(search_idx)} != point count {len(p_feats)}")

    # Check coordinate order [lng, lat] and permit year integrity
    dated_count = 0
    bad_coords = 0
    zero_year = 0
    for f in p_feats:
        coords = f["geometry"]["coordinates"]
        lng, lat = coords[0], coords[1]
        if not (HK_LNG_MIN <= lng <= HK_LNG_MAX and HK_LAT_MIN <= lat <= HK_LAT_MAX):
            bad_coords += 1
        y = f["properties"].get("y")
        if y is not None:
            if y == 0 or y < 1840:
                zero_year += 1
            dated_count += 1
    if bad_coords > 0:
        errors.append(f"Found {bad_coords} point coordinates outside HK WGS84 [lng, lat] bounds (possible swap).")
    if zero_year > 0:
        errors.append(f"Found {zero_year} suspicious permit years (0 or < 1840).")
    if dated_count != stats["datedRecords"]:
        errors.append(f"Dated point count {dated_count} != stats.datedRecords {stats['datedRecords']}")

    sum_years = sum(item["count"] for item in stats["byYear"])
    if sum_years != stats["datedRecords"]:
        errors.append(f"Sum of byYear counts ({sum_years}) != datedRecords ({stats['datedRecords']})")

    # Optional 3D footprint validation (PMTiles v3 or GeoJSON)
    pmtiles_path = data_dir / "buildings-3d.pmtiles"
    if pmtiles_path.is_file():
        header = pmtiles_path.read_bytes()[:8]
        if not header.startswith(b"PMTiles\x03"):
            errors.append(f"buildings-3d.pmtiles has invalid PMTiles v3 header: {header!r}")
        if pmtiles_path.stat().st_size < 1024:
            errors.append("buildings-3d.pmtiles is unexpectedly small (<1 KB).")

    fp_path = data_dir / "buildings-3d.geojson"
    if fp_path.is_file():
        fps = json.loads(fp_path.read_text(encoding="utf-8"))
        neg_heights = 0
        for f in fps.get("features", []):
            h = f["properties"].get("h")
            if h is not None and h <= 0:
                neg_heights += 1
        if neg_heights > 0:
            errors.append(f"Found {neg_heights} 3D footprints with non-positive derived height.")

    # Optional market statistics validation
    market_path = data_dir / "market-stats.json"
    if market_path.is_file():
        mkt = json.loads(market_path.read_text(encoding="utf-8"))
        by_year = mkt.get("byYear", [])
        if not by_year or by_year[0].get("year") != 1979:
            errors.append("market-stats.json byYear should start at 1979.")
        if not mkt.get("latest", {}).get("domestic", {}).get("Hong Kong", {}).get("A", {}).get("pricePsf"):
            errors.append("market-stats.json missing latest domestic Hong Kong Class A pricePsf.")

    # Optional static SEO assets validation (when generated in web/public/)
    public_dir = data_dir.parent
    sitemap_path = public_dir / "sitemap.xml"
    seo_note = ""
    if sitemap_path.is_file():
        try:
            root = ET.fromstring(sitemap_path.read_text(encoding="utf-8"))
            url_count = len(root.findall("{http://www.sitemaps.org/schemas/sitemap/0.9}url"))
            if url_count < 20:
                errors.append(f"sitemap.xml has unexpectedly few URLs ({url_count}).")
        except ET.ParseError as exc:
            errors.append(f"sitemap.xml is invalid XML: {exc}")
            url_count = 0
        llms_path = public_dir / "llms.txt"
        if not llms_path.is_file() or llms_path.stat().st_size < 200:
            errors.append("llms.txt is missing or unexpectedly small.")
        if not (public_dir / "directory.html").is_file():
            errors.append("directory.html is missing.")
        district_pages = list((public_dir / "districts").glob("*.html")) if (public_dir / "districts").is_dir() else []
        if len(district_pages) != 18:
            errors.append(f"Expected 18 static district pages in districts/, found {len(district_pages)}.")
        seo_note = f", SEO sitemap={url_count:,} URLs"

    if errors:
        for err in errors:
            print(f"[validate] ERROR: {err}")
    else:
        pm_note = (
            f", PMTiles={pmtiles_path.stat().st_size / (1024 * 1024):.2f} MB"
            if pmtiles_path.is_file()
            else ""
        )
        mkt_note = (
            f", market-stats={market_path.stat().st_size / 1024:.1f} KB"
            if market_path.is_file()
            else ""
        )
        print(
            f"[validate] PASS — {len(p_feats):,} points ({dated_count:,} dated), "
            f"coords verified [lng, lat], stats consistent{pm_note}{mkt_note}{seo_note}."
        )
    return errors
