"""Fetch and normalize official HKSAR property market open data (RVD, Land Registry, Housing Authority)."""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import statistics as py_stats
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from pipeline.config import (
    HA_TPS_DATASET_PAGE,
    HA_TPS_EN_URL,
    HA_TPS_TC_URL,
    HTTP_TIMEOUT_S,
    HTTP_USER_AGENT,
    LR_MARKET_BASE_URL,
    LR_MARKET_DATASET_PAGE,
    LR_START_YEAR,
    RAW_MARKET_DIR,
    RVD_MARKET_BASE_URL,
    RVD_MARKET_DATASET_PAGE,
    SQFT_PER_SQM,
    WEB_PUBLIC_DATA_DIR,
)

RVD_FILES = [
    "1.1M.csv",
    "1.2M.csv",
    "1.2A(86-98).csv",
    "1.2A(from_99).csv",
    "1.3A.csv",
    "1.3Q.csv",
    "1.3M.csv",
    "1.4A.csv",
    "1.4Q.csv",
    "1.4M.csv",
    "2.1M.csv",
    "2.2M.csv",
    "3.1M.csv",
    "4.1M.csv",
    "5.1M.csv",
    "5.2M.csv",
]

REGIONS = ("Hong Kong", "Kowloon", "New Territories")
DOMESTIC_CLASSES = ("A", "B", "C", "D", "E")
OFFICE_SUBDISTRICTS = (
    "Sheung Wan",
    "Central",
    "Wan Chai / Causeway Bay",
    "North Point / Quarry Bay",
    "Tsim Sha Tsui",
    "Yau Ma Tei / Mong Kok",
    "Kowloon Bay / Kwun Tong",
)
OFFICE_HK_SUBDISTRICTS = (
    "Sheung Wan",
    "Central",
    "Wan Chai / Causeway Bay",
    "North Point / Quarry Bay",
)
OFFICE_KLN_SUBDISTRICTS = (
    "Tsim Sha Tsui",
    "Yau Ma Tei / Mong Kok",
    "Kowloon Bay / Kwun Tong",
)
MONTH_NAMES = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def parse_float(val: Any) -> float | None:
    """Parse numeric cell from RVD / Land Registry data, returning None for '-', 'n/a', or blanks."""
    if val is None:
        return None
    s = str(val).strip().replace(",", "")
    if not s or s.lower() in {"-", "--", "n/a", "na", "nil", ".."}:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def sqm_to_psf(val_sqm: float | None, decimals: int = 0) -> float | int | None:
    """Convert HK$/m² (saleable area) into HK$/ft²."""
    if val_sqm is None:
        return None
    val = val_sqm / SQFT_PER_SQM
    if decimals == 0:
        return int(round(val))
    return round(val, decimals)


def normalize_month_key(raw: str) -> str | None:
    """Convert RVD month string 'MM-YYYY' into ISO 'YYYY-MM'."""
    s = raw.strip()
    parts = s.split("-")
    if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
        mm, yyyy = int(parts[0]), int(parts[1])
        if 1 <= mm <= 12 and 1970 <= yyyy <= 2100:
            return f"{yyyy:04d}-{mm:02d}"
    return None


def parse_rvd_csv(text: str) -> list[tuple[str, dict[str, float | None]]]:
    """Parse an RVD open-data CSV with 1 title row + 1 header row.

    Returns an ordered list of (period_str, {column_header: float | None}), skipping Remarks columns.
    """
    rows = list(csv.reader(io.StringIO(text)))
    if len(rows) < 3:
        return []

    header_idx = 1
    for i in range(min(4, len(rows))):
        if rows[i] and rows[i][0].strip().lower() in {"month", "year", "quarter"}:
            header_idx = i
            break

    headers = [h.strip() for h in rows[header_idx]]
    value_cols = [
        (idx, h)
        for idx, h in enumerate(headers)
        if idx > 0 and h and "remarks" not in h.lower()
    ]

    parsed: list[tuple[str, dict[str, float | None]]] = []
    for row in rows[header_idx + 1 :]:
        if not row or not row[0].strip():
            continue
        period = row[0].strip()
        if not period[0].isdigit():
            continue
        rec: dict[str, float | None] = {}
        for idx, h in value_cols:
            rec[h] = parse_float(row[idx]) if idx < len(row) else None
        parsed.append((period, rec))
    return parsed


def parse_landreg_year(data: list[dict[str, Any]]) -> tuple[int | None, int]:
    """Extract (total_residential_agreements, months_reported) from a Land Registry consideration_YYYY.json."""
    if not isinstance(data, list):
        return None, 0
    total_row = None
    for row in data:
        label = str(row.get("Range of Consideration ($ million)", "")).strip().lower()
        if label == "total":
            total_row = row
            break
    if not total_row:
        return None, 0

    total = 0
    months_reported = 0
    for m in MONTH_NAMES:
        val = parse_float(total_row.get(m))
        if val is not None:
            total += int(round(val))
            months_reported += 1
    return (total if months_reported > 0 else None), months_reported


def _parse_dd_mm_yyyy(val: str | None) -> datetime | None:
    if not val:
        return None
    s = val.strip()
    for fmt in ("%d-%m-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def _parse_slash_second(val: str | None) -> float | None:
    """Parse HA 'sqm/sqft' fields like '14893/1378' and return the sqft number (1378)."""
    if not val:
        return None
    parts = str(val).split("/")
    if len(parts) >= 2:
        return parse_float(parts[1])
    return parse_float(parts[0])


def aggregate_tps_estates(
    records_en: list[dict[str, Any]],
    records_tc: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Aggregate Housing Authority Tenants Purchase Scheme transactions per estate."""
    if not records_en:
        return []

    # Map English estate name -> Chinese estate name via matching coordinates
    coord_to_zh: dict[tuple[str, str], str] = {}
    if records_tc:
        for rec in records_tc:
            lat = str(rec.get("estate_map_latitude", "")).strip()
            lng = str(rec.get("estate_map_longitude", "")).strip()
            zh = str(rec.get("estate_name", "")).strip()
            if lat and lng and zh and (lat, lng) not in coord_to_zh:
                coord_to_zh[(lat, lng)] = zh

    # Find latest date across dataset to compute rolling 12-month window accurately
    all_dates: list[datetime] = []
    grouped: dict[str, dict[str, Any]] = {}
    for rec in records_en:
        name_en = str(rec.get("estate_name", "")).strip()
        if not name_en:
            continue
        dt = _parse_dd_mm_yyyy(rec.get("assignment_date"))
        if dt:
            all_dates.append(dt)
        lat_s = str(rec.get("estate_map_latitude", "")).strip()
        lng_s = str(rec.get("estate_map_longitude", "")).strip()
        lat = parse_float(lat_s)
        lng = parse_float(lng_s)
        price = parse_float(rec.get("transaction_price"))
        psf = _parse_slash_second(rec.get("transaction_price_per_sq"))
        disc = parse_float(rec.get("discount_rate"))

        bucket = grouped.get(name_en)
        if bucket is None:
            bucket = {
                "nameEn": name_en,
                "nameZh": coord_to_zh.get((lat_s, lng_s)),
                "lat": lat,
                "lng": lng,
                "deals": [],
            }
            grouped[name_en] = bucket
        bucket["deals"].append((dt, price, psf, disc))

    if not grouped:
        return []

    anchor_date = max(all_dates) if all_dates else datetime.now(timezone.utc).replace(tzinfo=None)
    cutoff_12m = anchor_date - timedelta(days=366)

    estates: list[dict[str, Any]] = []
    for name_en in sorted(grouped.keys()):
        b = grouped[name_en]
        deals = b["deals"]
        dated = [d for d in deals if d[0] is not None]
        latest_dt = max((d[0] for d in dated), default=None)
        recent = [d for d in dated if d[0] >= cutoff_12m]
        sample = recent if len(recent) >= 3 else sorted(dated, key=lambda x: x[0], reverse=True)[:20]

        psfs = [d[2] for d in sample if d[2] is not None and d[2] > 0]
        prices = [d[1] for d in sample if d[1] is not None and d[1] > 0]
        discs = [d[3] for d in sample if d[3] is not None and d[3] > 0]

        estates.append(
            {
                "nameEn": b["nameEn"],
                "nameZh": b["nameZh"],
                "lat": round(b["lat"], 5) if b["lat"] is not None else None,
                "lng": round(b["lng"], 5) if b["lng"] is not None else None,
                "totalDeals": len(deals),
                "recentDeals12m": len(recent),
                "latestDate": latest_dt.strftime("%Y-%m-%d") if latest_dt else None,
                "medianPsfRecent": int(round(py_stats.median(psfs))) if psfs else None,
                "medianPriceRecent": int(round(py_stats.median(prices))) if prices else None,
                "avgDiscountPct": round(sum(discs) / len(discs), 1) if discs else None,
            }
        )
    return estates


def _download_cached(url: str, dest: Path, force: bool = False) -> str:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and not force:
        return dest.read_text(encoding="utf-8-sig", errors="replace")
    req = urllib.request.Request(url, headers={"User-Agent": HTTP_USER_AGENT})
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_S) as resp:
        raw = resp.read()
    dest.write_bytes(raw)
    return raw.decode("utf-8-sig", errors="replace")


def _compute_yoy(curr: float | None, prev: float | None) -> float | None:
    if curr is None or prev is None or prev <= 0:
        return None
    return round(((curr - prev) / prev) * 100.0, 1)


def _mean_non_null(values: list[float | None]) -> float | None:
    nums = [v for v in values if v is not None]
    if not nums:
        return None
    return sum(nums) / len(nums)


def _prev_year_month(ym: str) -> str:
    y, m = ym.split("-")
    return f"{int(y) - 1:04d}-{m}"


def _build_office_window(
    months_desc: list[str],
    price_by_m: dict[str, dict[str, float | None]],
    rent_by_m: dict[str, dict[str, float | None]],
    grade: str,
    areas: tuple[str, ...],
    yield_pct: float | None,
    window: int = 6,
) -> dict[str, Any] | None:
    recent_months = months_desc[:window]
    prices: list[float] = []
    rents: list[float] = []
    for ym in recent_months:
        prow = price_by_m.get(ym, {})
        rrow = rent_by_m.get(ym, {})
        for area in areas:
            col = f"Grade {grade} {area}"
            pv = prow.get(col)
            rv = rrow.get(col)
            if pv is not None:
                prices.append(pv)
            if rv is not None:
                rents.append(rv)
    if not prices and not rents:
        return None
    avg_p = sum(prices) / len(prices) if prices else None
    avg_r = sum(rents) / len(rents) if rents else None
    return {
        "pricePsf": sqm_to_psf(avg_p, 0),
        "priceSqm": int(round(avg_p)) if avg_p is not None else None,
        "rentPsf": sqm_to_psf(avg_r, 1),
        "yieldPct": round(yield_pct, 1) if yield_pct is not None else None,
        "period": f"{recent_months[-1]}–{recent_months[0]}" if recent_months else None,
    }


def build_market_stats(
    rvd_texts: dict[str, str],
    lr_by_year: dict[int, list[dict[str, Any]]],
    tps_en: list[dict[str, Any]] | None = None,
    tps_tc: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build the normalized market-stats.json dictionary from raw official texts/JSONs."""
    # Parse RVD datasets
    p_idx_a = {int(k): v for k, v in parse_rvd_csv(rvd_texts["1.4A.csv"]) if k.isdigit()}
    r_idx_a = {int(k): v for k, v in parse_rvd_csv(rvd_texts["1.3A.csv"]) if k.isdigit()}
    p_idx_q = dict(parse_rvd_csv(rvd_texts["1.4Q.csv"]))
    r_idx_q = dict(parse_rvd_csv(rvd_texts["1.3Q.csv"]))

    p_idx_m = {
        mk: v for k, v in parse_rvd_csv(rvd_texts["1.4M.csv"]) if (mk := normalize_month_key(k))
    }
    r_idx_m = {
        mk: v for k, v in parse_rvd_csv(rvd_texts["1.3M.csv"]) if (mk := normalize_month_key(k))
    }
    dom_p_m = {
        mk: v for k, v in parse_rvd_csv(rvd_texts["1.2M.csv"]) if (mk := normalize_month_key(k))
    }
    dom_r_m = {
        mk: v for k, v in parse_rvd_csv(rvd_texts["1.1M.csv"]) if (mk := normalize_month_key(k))
    }
    dom_p_a86 = {int(k): v for k, v in parse_rvd_csv(rvd_texts["1.2A(86-98).csv"]) if k.isdigit()}
    dom_p_a99 = {int(k): v for k, v in parse_rvd_csv(rvd_texts["1.2A(from_99).csv"]) if k.isdigit()}

    off_r_m = {
        mk: v for k, v in parse_rvd_csv(rvd_texts["2.1M.csv"]) if (mk := normalize_month_key(k))
    }
    off_p_m = {
        mk: v for k, v in parse_rvd_csv(rvd_texts["2.2M.csv"]) if (mk := normalize_month_key(k))
    }
    ret_m = {
        mk: v for k, v in parse_rvd_csv(rvd_texts["3.1M.csv"]) if (mk := normalize_month_key(k))
    }
    ind_m = {
        mk: v for k, v in parse_rvd_csv(rvd_texts["4.1M.csv"]) if (mk := normalize_month_key(k))
    }
    dom_y_m = {
        mk: v for k, v in parse_rvd_csv(rvd_texts["5.1M.csv"]) if (mk := normalize_month_key(k))
    }
    nondom_y_m = {
        mk: v for k, v in parse_rvd_csv(rvd_texts["5.2M.csv"]) if (mk := normalize_month_key(k))
    }

    months_sorted = sorted(p_idx_m.keys())
    latest_month = months_sorted[-1]
    latest_year = int(latest_month.split("-")[0])
    prev_yr_month = _prev_year_month(latest_month)

    # Peak price index across full monthly series
    peak_month = latest_month
    peak_val = 0.0
    for ym, row in p_idx_m.items():
        val = row.get("All Classes")
        if val is not None and val > peak_val:
            peak_val = val
            peak_month = ym

    # Parse Land Registry annual totals
    lr_totals: dict[int, tuple[int | None, int]] = {}
    latest_lr_month: str | None = None
    for yr in sorted(lr_by_year.keys()):
        cnt, m_cnt = parse_landreg_year(lr_by_year[yr])
        lr_totals[yr] = (cnt, m_cnt)
        if m_cnt > 0:
            latest_lr_month = f"{yr:04d}-{m_cnt:02d}"

    # Build annual historical timeline (1979 .. latest_year)
    by_year: list[dict[str, Any]] = []
    for yr in range(1979, latest_year + 1):
        is_partial = False
        if yr == 1979:
            p_val = p_idx_q.get("10-12/1979", {}).get("All Classes")
            r_val = _mean_non_null(
                [r_idx_q.get("10-12/1979", {}).get(f"Class {c}") for c in ("A", "B", "C")]
            )
            is_partial = True
        elif yr in p_idx_a and p_idx_a[yr].get("All Classes") is not None:
            p_val = p_idx_a[yr].get("All Classes")
            r_val = r_idx_a.get(yr, {}).get("All Classes")
            if r_val is None:
                r_val = _mean_non_null(
                    [r_idx_a.get(yr, {}).get(f"Class {c}") for c in ("A", "B", "C")]
                )
        else:
            # Partial current year averaged from monthly series
            yr_prefix = f"{yr:04d}-"
            p_vals = [v.get("All Classes") for k, v in p_idx_m.items() if k.startswith(yr_prefix)]
            r_vals = [v.get("All Classes") for k, v in r_idx_m.items() if k.startswith(yr_prefix)]
            p_val = _mean_non_null(p_vals)
            r_val = _mean_non_null(r_vals)
            is_partial = len([x for x in p_vals if x is not None]) < 12

        # Regional typical flat avg price (average of Class A & Class B for clean territory comparison)
        avg_psf: dict[str, int | None] = {}
        for reg in REGIONS:
            if yr in dom_p_a99:
                vals = [dom_p_a99[yr].get(f"Class A {reg}"), dom_p_a99[yr].get(f"Class B {reg}")]
                avg_psf[reg] = sqm_to_psf(_mean_non_null(vals), 0)  # type: ignore[assignment]
            elif yr in dom_p_a86:
                if reg == "Kowloon":
                    # Note RVD 1986-98 CSV splits Kowloon and "New Kowloom" [sic]
                    vals = [
                        dom_p_a86[yr].get("Class A Kowloon"),
                        dom_p_a86[yr].get("Class A New Kowloom"),
                        dom_p_a86[yr].get("Class B Kowloon"),
                        dom_p_a86[yr].get("Class B New Kowloom"),
                    ]
                else:
                    vals = [dom_p_a86[yr].get(f"Class A {reg}"), dom_p_a86[yr].get(f"Class B {reg}")]
                avg_psf[reg] = sqm_to_psf(_mean_non_null(vals), 0)  # type: ignore[assignment]
            elif yr == latest_year:
                yr_prefix = f"{yr:04d}-"
                m_vals = []
                for k, row in dom_p_m.items():
                    if k.startswith(yr_prefix):
                        m_vals.append(row.get(f"Class A {reg}"))
                        m_vals.append(row.get(f"Class B {reg}"))
                avg_psf[reg] = sqm_to_psf(_mean_non_null(m_vals), 0)  # type: ignore[assignment]
            else:
                avg_psf[reg] = None

        lr_cnt, lr_months = lr_totals.get(yr, (None, 0))
        by_year.append(
            {
                "year": yr,
                "priceIndex": round(p_val, 1) if p_val is not None else None,
                "rentIndex": round(r_val, 1) if r_val is not None else None,
                "isPartial": is_partial,
                "avgPsfHK": avg_psf["Hong Kong"],
                "avgPsfKLN": avg_psf["Kowloon"],
                "avgPsfNT": avg_psf["New Territories"],
                "resTransactions": lr_cnt,
                "resTransactionsMonths": lr_months if lr_cnt is not None else None,
            }
        )

    # Latest Domestic benchmarks by region & flat class (A-E)
    latest_dom_p = dom_p_m.get(latest_month, {})
    prev_dom_p = dom_p_m.get(prev_yr_month, {})
    latest_dom_r = dom_r_m.get(latest_month, {})
    latest_dom_y = dom_y_m.get(latest_month, {})
    latest_nondom_y = nondom_y_m.get(latest_month, {})

    domestic_latest: dict[str, dict[str, Any]] = {}
    for reg in REGIONS:
        reg_map: dict[str, Any] = {}
        for cls in DOMESTIC_CLASSES:
            col = f"Class {cls} {reg}"
            p_sqm = latest_dom_p.get(col)
            p_prev = prev_dom_p.get(col)
            r_sqm = latest_dom_r.get(col)
            y_val = latest_dom_y.get(f"Domestic Class {cls}")
            reg_map[cls] = {
                "pricePsf": sqm_to_psf(p_sqm, 0),
                "priceSqm": int(round(p_sqm)) if p_sqm is not None else None,
                "rentPsf": sqm_to_psf(r_sqm, 1),
                "yieldPct": round(y_val, 1) if y_val is not None else None,
                "yoyPct": _compute_yoy(p_sqm, p_prev),
            }
        domestic_latest[reg] = reg_map

    # Latest Retail & Flatted Factories by region
    latest_ret = ret_m.get(latest_month, {})
    prev_ret = ret_m.get(prev_yr_month, {})
    latest_ind = ind_m.get(latest_month, {})
    prev_ind = ind_m.get(prev_yr_month, {})

    retail_latest: dict[str, Any] = {}
    industrial_latest: dict[str, Any] = {}
    ret_yield = latest_nondom_y.get("Retail")
    ind_yield = latest_nondom_y.get("Flatted Factories")

    for reg in REGIONS:
        rp = latest_ret.get(f"Prices ({reg})")
        rp_prev = prev_ret.get(f"Prices ({reg})")
        rr = latest_ret.get(f"Rents ({reg})")
        retail_latest[reg] = {
            "pricePsf": sqm_to_psf(rp, 0),
            "priceSqm": int(round(rp)) if rp is not None else None,
            "rentPsf": sqm_to_psf(rr, 1),
            "yieldPct": round(ret_yield, 1) if ret_yield is not None else None,
            "yoyPct": _compute_yoy(rp, rp_prev),
        }

        ip = latest_ind.get(f"Prices ({reg})")
        ip_prev = prev_ind.get(f"Prices ({reg})")
        ir = latest_ind.get(f"Rents ({reg})")
        industrial_latest[reg] = {
            "pricePsf": sqm_to_psf(ip, 0),
            "priceSqm": int(round(ip)) if ip is not None else None,
            "rentPsf": sqm_to_psf(ir, 1),
            "yieldPct": round(ind_yield, 1) if ind_yield is not None else None,
            "yoyPct": _compute_yoy(ip, ip_prev),
        }

    # Latest Offices (6-month rolling average due to sparse single-month office transactions)
    off_months_desc = sorted(off_p_m.keys(), reverse=True)
    off_y_a = latest_nondom_y.get("Offices - Grade A")
    off_y_b = latest_nondom_y.get("Offices - Grade B")

    offices_by_area: dict[str, Any] = {}
    for area in OFFICE_SUBDISTRICTS:
        offices_by_area[area] = {
            "gradeA": _build_office_window(off_months_desc, off_p_m, off_r_m, "A", (area,), off_y_a),
            "gradeB": _build_office_window(off_months_desc, off_p_m, off_r_m, "B", (area,), off_y_b),
        }

    offices_latest = {
        "Hong Kong": {
            "gradeA": _build_office_window(
                off_months_desc, off_p_m, off_r_m, "A", OFFICE_HK_SUBDISTRICTS, off_y_a
            ),
            "gradeB": _build_office_window(
                off_months_desc, off_p_m, off_r_m, "B", OFFICE_HK_SUBDISTRICTS, off_y_b
            ),
        },
        "Kowloon": {
            "gradeA": _build_office_window(
                off_months_desc, off_p_m, off_r_m, "A", OFFICE_KLN_SUBDISTRICTS, off_y_a
            ),
            "gradeB": _build_office_window(
                off_months_desc, off_p_m, off_r_m, "B", OFFICE_KLN_SUBDISTRICTS, off_y_b
            ),
        },
        "byArea": offices_by_area,
    }

    curr_p_idx = p_idx_m[latest_month].get("All Classes")
    prev_p_idx = p_idx_m.get(prev_yr_month, {}).get("All Classes")
    curr_r_idx = r_idx_m.get(latest_month, {}).get("All Classes")
    prev_r_idx = r_idx_m.get(prev_yr_month, {}).get("All Classes")

    tps_estates = aggregate_tps_estates(tps_en or [], tps_tc)

    return {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "latestMonth": latest_month,
        "latestLrMonth": latest_lr_month,
        "sqftPerSqm": round(SQFT_PER_SQM, 5),
        "sources": {
            "rvdMarket": {
                "name": "Property Market Statistics",
                "nameZh": "物業市場統計數字",
                "provider": "Rating and Valuation Department, HKSAR",
                "providerZh": "差餉物業估價署",
                "datasetPage": RVD_MARKET_DATASET_PAGE,
                "latestMonth": latest_month,
            },
            "landRegistry": {
                "name": "Monthly Statistics on Sale & Purchase Agreements",
                "nameZh": "土地註冊處每月買賣合約統計",
                "provider": "Land Registry, HKSAR",
                "providerZh": "土地註冊處",
                "datasetPage": LR_MARKET_DATASET_PAGE,
                "latestMonth": latest_lr_month,
            },
            "housingAuthorityTps": {
                "name": "Tenants Purchase Scheme Sale Transactions",
                "nameZh": "租者置其屋計劃成交紀錄",
                "provider": "Hong Kong Housing Authority",
                "providerZh": "香港房屋委員會",
                "datasetPage": HA_TPS_DATASET_PAGE,
                "estateCount": len(tps_estates),
            },
        },
        "byYear": by_year,
        "latest": {
            "month": latest_month,
            "priceIndex": round(curr_p_idx, 1) if curr_p_idx is not None else None,
            "priceIndexYoY": _compute_yoy(curr_p_idx, prev_p_idx),
            "rentIndex": round(curr_r_idx, 1) if curr_r_idx is not None else None,
            "rentIndexYoY": _compute_yoy(curr_r_idx, prev_r_idx),
            "peakPriceIndex": {
                "month": peak_month,
                "value": round(peak_val, 1),
            },
            "domestic": domestic_latest,
            "retail": retail_latest,
            "industrial": industrial_latest,
            "offices": offices_latest,
        },
        "tpsEstates": tps_estates,
    }


def fetch_and_export_market_data(
    force: bool = False,
    include_tps: bool = True,
    output_dir: Path = WEB_PUBLIC_DATA_DIR,
) -> Path:
    """Download official RVD, Land Registry, and HA TPS open datasets and write market-stats.json."""
    rvd_dir = RAW_MARKET_DIR / "rvd"
    lr_dir = RAW_MARKET_DIR / "landreg"
    ha_dir = RAW_MARKET_DIR / "housing"

    print("[market] Fetching RVD Property Market Statistics CSVs...")
    rvd_texts: dict[str, str] = {}
    for fname in RVD_FILES:
        url = f"{RVD_MARKET_BASE_URL}/{fname}"
        rvd_texts[fname] = _download_cached(url, rvd_dir / fname, force=force)

    current_year = datetime.now(timezone.utc).year
    print(f"[market] Fetching Land Registry monthly statistics ({LR_START_YEAR}–{current_year})...")
    lr_by_year: dict[int, list[dict[str, Any]]] = {}
    for yr in range(LR_START_YEAR, current_year + 1):
        url = f"{LR_MARKET_BASE_URL}/consideration_{yr}.json"
        dest = lr_dir / f"consideration_{yr}.json"
        # Always refresh current year & prior year when force=True, otherwise cache historical years
        try:
            txt = _download_cached(url, dest, force=force or (yr >= current_year and not dest.is_file()))
            lr_by_year[yr] = json.loads(txt)
        except urllib.error.HTTPError as exc:
            if exc.code == 404 and yr >= current_year:
                continue
            raise

    tps_en: list[dict[str, Any]] | None = None
    tps_tc: list[dict[str, Any]] | None = None
    if include_tps:
        try:
            print("[market] Fetching Housing Authority TPS open transaction records...")
            en_txt = _download_cached(HA_TPS_EN_URL, ha_dir / "tps_sale_transactions_en.json", force=force)
            tc_txt = _download_cached(HA_TPS_TC_URL, ha_dir / "tps_sale_transactions_tc.json", force=force)
            tps_en = json.loads(en_txt).get("records", [])
            tps_tc = json.loads(tc_txt).get("records", [])
            print(f"[market] Loaded {len(tps_en):,} HA TPS records.")
        except Exception as exc:
            print(f"[market] Warning: HA TPS fetch skipped ({exc}). Continuing with RVD + Land Registry.")

    payload = build_market_stats(rvd_texts, lr_by_year, tps_en=tps_en, tps_tc=tps_tc)
    output_dir.mkdir(parents=True, exist_ok=True)
    out_path = output_dir / "market-stats.json"
    out_path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    size_kb = out_path.stat().st_size / 1024
    print(
        f"[market] Wrote {out_path.name} ({size_kb:.1f} KB) — "
        f"RVD {payload['byYear'][0]['year']}–{payload['byYear'][-1]['year']} "
        f"(latest {payload['latestMonth']}), "
        f"LR through {payload['latestLrMonth']}, "
        f"{len(payload['tpsEstates'])} TPS estates."
    )
    return out_path


def validate_market_stats(path: Path) -> list[str]:
    """Validate exported market-stats.json structure and key metrics."""
    errors: list[str] = []
    if not path.is_file():
        return [f"Missing market stats file: {path}"]
    try:
        mkt = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"Invalid JSON in {path}: {exc}"]
    if not isinstance(mkt, dict):
        return [f"Expected JSON object in {path}"]
    by_year = mkt.get("byYear")
    if not isinstance(by_year, list) or not by_year or by_year[0].get("year") != 1979:
        errors.append("market-stats.json byYear should start at 1979.")
    latest_month = mkt.get("latestMonth")
    if not isinstance(latest_month, str) or not re.match(r"^\d{4}-\d{2}$", latest_month):
        errors.append(f"market-stats.json invalid latestMonth: {latest_month!r}")
    hk_a_psf = mkt.get("latest", {}).get("domestic", {}).get("Hong Kong", {}).get("A", {}).get("pricePsf")
    if not isinstance(hk_a_psf, (int, float)) or hk_a_psf <= 0:
        errors.append(f"market-stats.json invalid latest Hong Kong Class A pricePsf: {hk_a_psf!r}")
    return errors


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch and export official HKSAR property market statistics")
    parser.add_argument("--force", action="store_true", help="Re-download files even if cached locally")
    parser.add_argument("--validate", action="store_true", help="Validate written market-stats.json before exiting")
    args = parser.parse_args()

    out_path = fetch_and_export_market_data(force=args.force)
    if args.validate:
        errors = validate_market_stats(out_path)
        if errors:
            for err in errors:
                print(f"[market] ERROR: {err}")
            raise SystemExit(1)
        print(f"[market] VALIDATE PASS — {out_path}")


if __name__ == "__main__":
    main()
