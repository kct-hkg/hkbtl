"""Lightweight, pure-stdlib upstream freshness checker for HKSAR open datasets."""

from __future__ import annotations

import argparse
import copy
import hashlib
import io
import json
import sys
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pipeline.config import (
    BD_DOWNLOAD_URL,
    HA_TPS_EN_URL,
    HTTP_USER_AGENT,
    LANDSD_MAPSERVER_QUERY_URL,
    LR_MARKET_BASE_URL,
    REPORTS_DIR,
    RVD_MARKET_BASE_URL,
    RVD_NT_URL,
    RVD_URBAN_URL,
)

DEFAULT_FINGERPRINT_FILE = REPORTS_DIR / "source-fingerprints.json"
MARKET_KEYS = ("rvdMarket", "landRegistry", "haTps")
BUILDING_KEYS = ("buildingsDepartment", "rvdNames", "landsdFootprints")


def _int_or_none(val: str | None) -> int | None:
    if val is None:
        return None
    s = val.strip()
    if not s:
        return None
    try:
        return int(s)
    except ValueError:
        return None


def _head_info(url: str, timeout: int = 20) -> dict[str, Any]:
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": HTTP_USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return {
            "lastModified": resp.headers.get("Last-Modified"),
            "etag": resp.headers.get("ETag"),
            "contentLength": _int_or_none(resp.headers.get("Content-Length")),
        }


def _get_json(url: str, timeout: int = 20) -> dict[str, Any]:
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": HTTP_USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"Expected JSON object from {url}")
        return data


def _bd_csv_sha256(url: str, timeout: int = 60) -> dict[str, Any]:
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": HTTP_USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = resp.read()
    if zipfile.is_zipfile(io.BytesIO(payload)):
        with zipfile.ZipFile(io.BytesIO(payload)) as zf:
            csv_members = [n for n in zf.namelist() if n.lower().endswith(".csv")]
            if not csv_members:
                raise ValueError(f"BD ZIP contains no CSV files: {zf.namelist()}")
            csv_bytes = zf.read(csv_members[0])
    else:
        csv_bytes = payload
    return {
        "csvSha256": hashlib.sha256(csv_bytes).hexdigest(),
        "csvBytes": len(csv_bytes),
    }


def _probe_rvd_market() -> dict[str, Any]:
    return {
        "1.1M.csv": _head_info(f"{RVD_MARKET_BASE_URL}/1.1M.csv"),
        "1.2M.csv": _head_info(f"{RVD_MARKET_BASE_URL}/1.2M.csv"),
    }


def _probe_land_registry(current_year: int | None = None) -> dict[str, Any]:
    yr_now = current_year if current_year is not None else datetime.now(timezone.utc).year
    out: dict[str, Any] = {}
    for yr in (yr_now - 1, yr_now):
        url = f"{LR_MARKET_BASE_URL}/consideration_{yr}.json"
        try:
            out[str(yr)] = _head_info(url)
        except urllib.error.HTTPError as exc:
            # New calendar year JSON is often absent until mid-February
            if exc.code == 404 and yr == yr_now:
                continue
            raise
    if not out:
        raise RuntimeError("No Land Registry consideration JSON files reachable.")
    return out


def _probe_ha_tps() -> dict[str, Any]:
    return _head_info(HA_TPS_EN_URL)


def _probe_bd() -> dict[str, Any]:
    return _bd_csv_sha256(BD_DOWNLOAD_URL)


def _probe_rvd_names() -> dict[str, Any]:
    return {
        "urban": _head_info(RVD_URBAN_URL),
        "nt": _head_info(RVD_NT_URL),
    }


def _probe_landsd() -> dict[str, Any]:
    count_url = f"{LANDSD_MAPSERVER_QUERY_URL}?where=1%3D1&returnCountOnly=true&f=json"
    stats_url = (
        f"{LANDSD_MAPSERVER_QUERY_URL}?where=1%3D1"
        "&outStatistics=%5B%7B%22statisticType%22%3A%22max%22%2C"
        "%22onStatisticField%22%3A%22DATESTAMP%22%2C"
        "%22outStatisticFieldName%22%3A%22max_ds%22%7D%5D&f=json"
    )
    count_data = _get_json(count_url)
    if "count" not in count_data:
        raise ValueError(f"LandsD count query missing 'count': {count_data}")
    stats_data = _get_json(stats_url)
    features = stats_data.get("features") or []
    max_ds = features[0].get("attributes", {}).get("max_ds") if features else None
    if max_ds is None:
        raise ValueError(f"LandsD max DATESTAMP query missing value: {stats_data}")
    return {
        "featureCount": int(count_data["count"]),
        "maxDateStamp": int(max_ds),
    }


def probe_all_sources() -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Probe all 6 upstream HKSAR datasets; transient failures return None for that key."""
    probes = {
        "market": {
            "rvdMarket": _probe_rvd_market,
            "landRegistry": _probe_land_registry,
            "haTps": _probe_ha_tps,
        },
        "buildings": {
            "buildingsDepartment": _probe_bd,
            "rvdNames": _probe_rvd_names,
            "landsdFootprints": _probe_landsd,
        },
    }
    result: dict[str, dict[str, Any]] = {"market": {}, "buildings": {}}
    errors: list[str] = []
    for group, group_probes in probes.items():
        for key, fn in group_probes.items():
            try:
                result[group][key] = fn()
            except Exception as exc:
                result[group][key] = None
                msg = f"{group}.{key}: {exc}"
                errors.append(msg)
                print(f"[check] Warning — probe failed for {msg}", file=sys.stderr)
    return result, errors


def compare_fingerprints(
    previous: dict[str, Any] | None,
    current: dict[str, Any],
) -> dict[str, Any]:
    """Compare current upstream fingerprints against stored baseline without false positives on None."""
    if previous is None:
        return {
            "marketChanged": True,
            "buildingsChanged": True,
            "changedSources": ["baseline-missing"],
            "errors": [],
        }

    changed_sources: list[str] = []
    market_changed = False
    buildings_changed = False

    prev_market = previous.get("market") or {}
    cur_market = current.get("market") or {}
    for key in MARKET_KEYS:
        cur_val = cur_market.get(key)
        if cur_val is None:
            continue
        if prev_market.get(key) != cur_val:
            market_changed = True
            changed_sources.append(f"market.{key}")

    prev_buildings = previous.get("buildings") or {}
    cur_buildings = current.get("buildings") or {}
    for key in BUILDING_KEYS:
        cur_val = cur_buildings.get(key)
        if cur_val is None:
            continue
        if prev_buildings.get(key) != cur_val:
            buildings_changed = True
            changed_sources.append(f"buildings.{key}")

    return {
        "marketChanged": market_changed,
        "buildingsChanged": buildings_changed,
        "changedSources": changed_sources,
        "errors": [],
    }


def merge_fingerprints(
    previous: dict[str, Any] | None,
    current: dict[str, Any],
    scope: str = "all",
) -> dict[str, Any]:
    """Merge newly observed fingerprints into baseline, preserving untouched or failed probes."""
    if scope not in ("all", "market"):
        raise ValueError(f"Unsupported scope: {scope}")

    base = copy.deepcopy(previous) if previous is not None else {}
    merged: dict[str, Any] = {
        "checkedAt": datetime.now(timezone.utc).isoformat(),
        "market": copy.deepcopy(base.get("market") or {}),
        "buildings": copy.deepcopy(base.get("buildings") or {}),
    }

    groups = ("market",) if scope == "market" else ("market", "buildings")
    keys_by_group = {"market": MARKET_KEYS, "buildings": BUILDING_KEYS}
    for group in groups:
        cur_grp = current.get(group) or {}
        for key in keys_by_group[group]:
            val = cur_grp.get(key)
            if val is not None:
                merged[group][key] = copy.deepcopy(val)
    return merged


def load_fingerprints(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def save_fingerprints(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def decide_actions(
    mode: str,
    force: bool,
    market_changed: bool,
    buildings_changed: bool,
) -> tuple[bool, bool]:
    """Return (run_market, run_full) booleans."""
    if mode == "full":
        return False, bool(force or buildings_changed)
    if mode == "market-only":
        return bool(force or market_changed), False
    # auto
    run_full = bool(force or buildings_changed)
    run_market = (not run_full) and bool(force or market_changed)
    return run_market, run_full


def build_landsd_cache_key(current: dict[str, Any]) -> str:
    """Build deterministic cache key from LandsD upstream feature count and max date stamp."""
    info = (current.get("buildings") or {}).get("landsdFootprints")
    if not isinstance(info, dict):
        return "unknown"
    cnt = info.get("featureCount")
    max_ds = info.get("maxDateStamp")
    if cnt is None or max_ds is None:
        return "unknown"
    return f"{cnt}-{max_ds}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Check HKSAR open data endpoints for updates")
    parser.add_argument(
        "--fingerprint-file",
        type=Path,
        default=DEFAULT_FINGERPRINT_FILE,
        help=f"Baseline JSON path (default: {DEFAULT_FINGERPRINT_FILE})",
    )
    parser.add_argument(
        "--mode",
        choices=["auto", "market-only", "full"],
        default="auto",
        help="Check mode (default: auto)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force requested update mode even if upstream fingerprints match baseline",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="Persist observed fingerprints to --fingerprint-file after successful deploy",
    )
    parser.add_argument(
        "--write-scope",
        choices=["all", "market"],
        default="all",
        help="Which fingerprint groups to update when --write is set (default: all)",
    )
    parser.add_argument(
        "--github-output",
        type=Path,
        default=None,
        help="Optional GITHUB_OUTPUT file path to append workflow outputs",
    )
    args = parser.parse_args()

    previous = load_fingerprints(args.fingerprint_file)
    current, errors = probe_all_sources()

    all_values = [
        current[grp].get(k)
        for grp, keys in (("market", MARKET_KEYS), ("buildings", BUILDING_KEYS))
        for k in keys
    ]
    if all(v is None for v in all_values):
        print("[check] ERROR: All upstream dataset probes failed.", file=sys.stderr)
        raise SystemExit(1)

    diff = compare_fingerprints(previous, current)
    run_market, run_full = decide_actions(
        mode=args.mode,
        force=args.force,
        market_changed=diff["marketChanged"],
        buildings_changed=diff["buildingsChanged"],
    )

    changed_str = ",".join(diff["changedSources"])
    landsd_key = build_landsd_cache_key(current)
    print(
        f"[check] mode={args.mode} force={args.force} | "
        f"run_market={str(run_market).lower()} run_full={str(run_full).lower()} | "
        f"changed={changed_str or 'none'} | landsd_key={landsd_key} | probe_errors={len(errors)}"
    )

    if args.github_output is not None:
        args.github_output.parent.mkdir(parents=True, exist_ok=True)
        with args.github_output.open("a", encoding="utf-8") as fh:
            fh.write(f"run_market={str(run_market).lower()}\n")
            fh.write(f"run_full={str(run_full).lower()}\n")
            fh.write(f"changed_sources={changed_str}\n")
            fh.write(f"landsd_key={landsd_key}\n")

    if args.write:
        merged = merge_fingerprints(previous, current, scope=args.write_scope)
        save_fingerprints(args.fingerprint_file, merged)
        print(f"[check] Wrote fingerprints (scope={args.write_scope}) → {args.fingerprint_file}")


if __name__ == "__main__":
    main()
