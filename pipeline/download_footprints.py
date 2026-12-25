"""Download Lands Department Building footprints via public CSDI MapServer REST / WFS API."""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from pipeline.config import (
    DEFAULT_FOOTPRINT_REGION,
    FOOTPRINT_REGIONS,
    HTTP_TIMEOUT_S,
    HTTP_USER_AGENT,
    LANDSD_MAPSERVER_QUERY_URL,
    LANDSD_REST_BATCH_SIZE,
    LANDSD_WFS_PAGE_SIZE,
    LANDSD_WFS_TYPENAME,
    LANDSD_WFS_URL,
    RAW_LANDSD_DIR,
)

REST_OUT_FIELDS = (
    "OBJECTID,BuildingID,BuildingCSUID,BuildingBlockType,"
    "BuildingNameEN,BuildingNameTC,BaseHeight,TopHeight,Storeys,DateStamp,Status"
)


def _fetch_rest_oid_bounds() -> tuple[int, int, int]:
    """Query active feature count and OBJECTID min/max from LandsD MapServer."""
    params = {
        "where": "Status='Active'",
        "outStatistics": json.dumps(
            [
                {"statisticType": "count", "onStatisticField": "OBJECTID", "outStatisticFieldName": "cnt"},
                {"statisticType": "min", "onStatisticField": "OBJECTID", "outStatisticFieldName": "min_oid"},
                {"statisticType": "max", "onStatisticField": "OBJECTID", "outStatisticFieldName": "max_oid"},
            ]
        ),
        "f": "json",
    }
    resp = requests.get(
        LANDSD_MAPSERVER_QUERY_URL,
        params=params,
        headers={"User-Agent": HTTP_USER_AGENT},
        timeout=HTTP_TIMEOUT_S,
    )
    resp.raise_for_status()
    attrs = resp.json()["features"][0]["attributes"]
    return int(attrs["cnt"]), int(attrs["min_oid"]), int(attrs["max_oid"])


def _fetch_rest_chunk(
    lo: int,
    hi: int,
    retries: int = 4,
) -> list[dict[str, Any]]:
    """Fetch a single OBJECTID range chunk from LandsD MapServer as GeoJSON features."""
    params = {
        "where": f"Status='Active' AND OBJECTID >= {lo} AND OBJECTID <= {hi}",
        "outFields": REST_OUT_FIELDS,
        "outSR": "4326",
        "geometryPrecision": "6",
        "f": "geojson",
    }
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            resp = requests.get(
                LANDSD_MAPSERVER_QUERY_URL,
                params=params,
                headers={"User-Agent": HTTP_USER_AGENT},
                timeout=HTTP_TIMEOUT_S,
            )
            resp.raise_for_status()
            data = resp.json()
            if data.get("type") != "FeatureCollection":
                raise ValueError(f"Unexpected REST response for OBJECTID {lo}..{hi}: {list(data.keys())}")
            return list(data.get("features", []))
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            if attempt < retries:
                time.sleep(attempt * 2)
    raise RuntimeError(f"LandsD REST chunk {lo}..{hi} failed after {retries} attempts: {last_err}")


def _download_full_rest(
    output_dir: Path,
    force: bool = False,
    max_workers: int = 6,
) -> Path:
    """Download all Active LandsD building footprints across Hong Kong to NDJSON."""
    ndjson_path = output_dir / "buildings-full.ndjson"
    manifest_path = output_dir / "buildings-full-manifest.json"

    if not force and ndjson_path.is_file() and manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        print(
            f"[footprints] Using cached full-HK LandsD footprints → {ndjson_path} "
            f"({manifest.get('featureCount', 0):,} features)"
        )
        return ndjson_path

    expected_cnt, min_oid, max_oid = _fetch_rest_oid_bounds()
    ranges: list[tuple[int, int]] = []
    cur = min_oid
    while cur <= max_oid:
        hi = min(cur + LANDSD_REST_BATCH_SIZE - 1, max_oid)
        ranges.append((cur, hi))
        cur = hi + 1

    print(
        f"[footprints] Downloading full-HK LandsD buildings via MapServer REST "
        f"(expected={expected_cnt:,}, OBJECTID {min_oid}..{max_oid}, {len(ranges)} chunks, {max_workers} workers) ..."
    )

    tmp_path = output_dir / "buildings-full.ndjson.tmp"
    seen_oids: set[int] = set()
    written = 0
    done_chunks = 0
    t0 = time.time()

    with tmp_path.open("w", encoding="utf-8") as fh:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = {pool.submit(_fetch_rest_chunk, lo, hi): (lo, hi) for lo, hi in ranges}
            for fut in as_completed(futures):
                feats = fut.result()
                done_chunks += 1
                for feat in feats:
                    oid = feat.get("properties", {}).get("OBJECTID")
                    if oid is None:
                        continue
                    oid_int = int(oid)
                    if oid_int in seen_oids:
                        continue
                    seen_oids.add(oid_int)
                    fh.write(json.dumps(feat, ensure_ascii=False, separators=(",", ":")))
                    fh.write("\n")
                    written += 1
                if done_chunks % 15 == 0 or done_chunks == len(ranges):
                    elapsed = time.time() - t0
                    print(
                        f"  chunk {done_chunks}/{len(ranges)} | written={written:,}/{expected_cnt:,} "
                        f"| elapsed={elapsed:.1f}s"
                    )

    tmp_path.replace(ndjson_path)

    manifest = {
        "source": "Lands Department Building (CSDI MapServer REST)",
        "endpoint": LANDSD_MAPSERVER_QUERY_URL,
        "region": "full",
        "bbox": list(FOOTPRINT_REGIONS["full"]),
        "downloadedAt": datetime.now(timezone.utc).isoformat(),
        "featureCount": written,
        "expectedCount": expected_cnt,
        "bytes": ndjson_path.stat().st_size,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        f"[footprints] Saved {written:,} unique full-HK footprints → {ndjson_path} "
        f"({ndjson_path.stat().st_size / (1024 * 1024):.1f} MB in {time.time() - t0:.1f}s)"
    )
    return ndjson_path


def _fetch_wfs_page(
    bbox: tuple[float, float, float, float],
    start_index: int,
    count: int = LANDSD_WFS_PAGE_SIZE,
    retries: int = 3,
) -> dict[str, Any]:
    """Fetch a single GeoJSON page from LandsD WFS 2.0.0.

    Note: bbox axis order for urn:ogc:def:crs:EPSG::4326 is (minLat, minLng, maxLat, maxLng).
    """
    min_lat, min_lng, max_lat, max_lng = bbox
    params = {
        "service": "WFS",
        "version": "2.0.0",
        "request": "GetFeature",
        "typeNames": LANDSD_WFS_TYPENAME,
        "outputFormat": "geojson",
        "count": str(count),
        "startIndex": str(start_index),
        "bbox": f"{min_lat},{min_lng},{max_lat},{max_lng},urn:ogc:def:crs:EPSG::4326",
    }
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            resp = requests.get(
                LANDSD_WFS_URL,
                params=params,
                headers={"User-Agent": HTTP_USER_AGENT},
                timeout=HTTP_TIMEOUT_S,
            )
            resp.raise_for_status()
            data = resp.json()
            if data.get("type") != "FeatureCollection":
                raise ValueError(f"Unexpected WFS response type: {data.get('type')}")
            return data
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            if attempt < retries:
                wait = attempt * 2
                print(f"[footprints] Retry {attempt}/{retries} at startIndex={start_index} after error: {exc}")
                time.sleep(wait)
    raise RuntimeError(f"WFS request failed at startIndex={start_index}: {last_err}")


def download_footprints(
    region: str = DEFAULT_FOOTPRINT_REGION,
    force: bool = False,
    output_dir: Path = RAW_LANDSD_DIR,
) -> Path:
    """Download and cache Lands Department building polygons for a region preset."""
    if region not in FOOTPRINT_REGIONS:
        raise ValueError(f"Unknown region '{region}'. Choose from: {list(FOOTPRINT_REGIONS)}")

    output_dir.mkdir(parents=True, exist_ok=True)
    if region == "full":
        return _download_full_rest(output_dir=output_dir, force=force)

    geojson_path = output_dir / f"buildings-{region}.geojson"
    manifest_path = output_dir / f"buildings-{region}-manifest.json"

    if not force and geojson_path.is_file() and manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        print(
            f"[footprints] Using cached LandsD footprints ({region}) → {geojson_path} "
            f"({manifest.get('featureCount', 0):,} features)"
        )
        return geojson_path

    bbox = FOOTPRINT_REGIONS[region]
    features_by_oid: dict[int, dict[str, Any]] = {}

    print(f"[footprints] Fetching LandsD Building WFS for region='{region}' (bbox={bbox}) ...")
    start_index = 0
    while True:
        page = _fetch_wfs_page(bbox, start_index=start_index)
        feats = page.get("features", [])
        if not feats:
            break
        for feat in feats:
            oid = feat.get("properties", {}).get("OBJECTID")
            if oid is not None:
                features_by_oid[int(oid)] = feat
        print(f"  startIndex={start_index} returned={len(feats)} unique={len(features_by_oid):,}")
        if len(feats) < LANDSD_WFS_PAGE_SIZE:
            break
        start_index += LANDSD_WFS_PAGE_SIZE

    collection = {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
        "features": list(features_by_oid.values()),
    }
    geojson_path.write_text(json.dumps(collection, ensure_ascii=False), encoding="utf-8")

    manifest = {
        "source": "Lands Department Building (CSDI WFS 2.0.0)",
        "endpoint": LANDSD_WFS_URL,
        "region": region,
        "bbox": list(bbox),
        "downloadedAt": datetime.now(timezone.utc).isoformat(),
        "featureCount": len(features_by_oid),
        "bytes": geojson_path.stat().st_size,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[footprints] Saved {len(features_by_oid):,} unique footprints → {geojson_path}")
    return geojson_path
