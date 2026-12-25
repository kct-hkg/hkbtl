"""Generate precomputed statistics JSON from normalized & matched building records."""

from __future__ import annotations

import json
import statistics
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd

from pipeline.config import WEB_PUBLIC_DATA_DIR


def _decade_label(year: int) -> str:
    if year < 1950:
        return "pre-1950"
    if year >= 2020:
        return "2020+"
    start = (year // 10) * 10
    return f"{start}-{start + 9}"


def generate_statistics(
    records_df: pd.DataFrame,
    footprints_gdf: gpd.GeoDataFrame | None = None,
    matching_report: dict[str, Any] | None = None,
    coverage_bbox: tuple[float, float, float, float] | None = None,
    output_path: Path = WEB_PUBLIC_DATA_DIR / "statistics.json",
) -> dict[str, Any]:
    """Compute annual, cumulative, decade, district, usage, and age statistics."""
    total_records = len(records_df)
    dated_df = records_df[records_df["permitYear"].notna()].copy()
    dated_years = [int(y) for y in dated_df["permitYear"].tolist()]
    undated_records = total_records - len(dated_years)

    if not dated_years:
        raise ValueError("Cannot generate statistics: no valid permit years found.")

    min_year = min(dated_years)
    max_year = max(dated_years)

    counts_by_year = dated_df["permitYear"].astype(int).value_counts().to_dict()
    by_year: list[dict[str, Any]] = []
    cumulative = 0
    seen_years: list[int] = []

    for y in range(min_year, max_year + 1):
        cnt = int(counts_by_year.get(y, 0))
        cumulative += cnt
        if cnt > 0:
            seen_years.extend([y] * cnt)
        # Median age of all buildings present at year y (y - permitYear)
        median_age_at_year = None
        if seen_years:
            med_year = statistics.median(seen_years)
            median_age_at_year = round(y - med_year, 1)
        by_year.append(
            {
                "year": y,
                "count": cnt,
                "cumulative": cumulative,
                "medianAgeAtYear": median_age_at_year,
            }
        )

    # Decades
    decade_order = [
        "pre-1950",
        "1950-1959",
        "1960-1969",
        "1970-1979",
        "1980-1989",
        "1990-1999",
        "2000-2009",
        "2010-2019",
        "2020+",
    ]
    decade_counts: dict[str, int] = {k: 0 for k in decade_order}
    for y in dated_years:
        decade_counts[_decade_label(y)] += 1
    by_decade = [{"decade": k, "count": decade_counts[k]} for k in decade_order]

    # Districts
    district_zh_fallback = {"Out Of District": "分區以外"}
    district_stats: list[dict[str, Any]] = []
    for district_en, grp in records_df.groupby(records_df["districtEn"].fillna("Unknown")):
        district_zh_vals = grp["districtZh"].dropna()
        district_zh = (
            str(district_zh_vals.iloc[0])
            if len(district_zh_vals) > 0
            else district_zh_fallback.get(str(district_en), str(district_en))
        )
        yrs = grp["permitYear"].dropna().astype(int)
        district_stats.append(
            {
                "districtEn": str(district_en),
                "districtZh": district_zh,
                "total": int(len(grp)),
                "dated": int(len(yrs)),
                "medianYear": int(round(float(yrs.median()))) if len(yrs) > 0 else None,
                "minLat": round(float(grp["latitude"].min()), 5),
                "maxLat": round(float(grp["latitude"].max()), 5),
                "minLng": round(float(grp["longitude"].min()), 5),
                "maxLng": round(float(grp["longitude"].max()), 5),
                "centerLat": round(float(grp["latitude"].median()), 5),
                "centerLng": round(float(grp["longitude"].median()), 5),
            }
        )
    district_stats.sort(key=lambda d: d["total"], reverse=True)

    # Usage & type
    by_usage = {str(k): int(v) for k, v in records_df["usageEn"].fillna("Unknown").value_counts().items()}
    by_type = {str(k): int(v) for k, v in records_df["buildingType"].fillna("Unknown").value_counts().items()}

    # Mean & median approximate age relative to latest permit year
    ages_at_latest = [max_year - y for y in dated_years]
    oldest_df = dated_df.sort_values(["permitYear", "permitDate"], ascending=True).head(10)
    oldest_records = [
        {
            "id": str(row["id"]),
            "nameEn": None if pd.isna(row.get("nameEn")) else str(row["nameEn"]),
            "nameZh": None if pd.isna(row.get("nameZh")) else str(row["nameZh"]),
            "addressEn": None if pd.isna(row.get("addressEn")) else str(row["addressEn"]),
            "addressZh": None if pd.isna(row.get("addressZh")) else str(row["addressZh"]),
            "districtEn": None if pd.isna(row.get("districtEn")) else str(row["districtEn"]),
            "permitYear": int(row["permitYear"]),
            "permitDate": None if pd.isna(row.get("permitDate")) else str(row["permitDate"]),
            "lat": round(float(row["latitude"]), 6),
            "lng": round(float(row["longitude"]), 6),
        }
        for _, row in oldest_df.iterrows()
    ]

    coverage_3d = None
    if footprints_gdf is not None:
        coverage_3d = {
            "bbox": list(coverage_bbox) if coverage_bbox else None,
            "polygonCount": int(len(footprints_gdf)),
            "matchedPolygons": int((footprints_gdf["matchMethod"] != "unmatched").sum())
            if "matchMethod" in footprints_gdf.columns
            else 0,
            "withHeight": int(footprints_gdf["heightMeters"].notna().sum())
            if "heightMeters" in footprints_gdf.columns
            else 0,
        }

    stats: dict[str, Any] = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "minYear": min_year,
        "maxYear": max_year,
        "totalRecords": total_records,
        "datedRecords": len(dated_years),
        "undatedRecords": undated_records,
        "missingDatePct": round(undated_records / max(total_records, 1) * 100, 2),
        "medianYearAtLatest": int(round(statistics.median(dated_years))),
        "medianAgeAtLatest": round(statistics.median(ages_at_latest), 1),
        "meanAgeAtLatest": round(statistics.mean(ages_at_latest), 1),
        "byYear": by_year,
        "byDecade": by_decade,
        "byDistrict": district_stats,
        "byUsage": by_usage,
        "byType": by_type,
        "oldestRecords": oldest_records,
        "matchingSummary": {
            "ageRecordsInBbox": matching_report.get("ageRecordsInCoverageBbox"),
            "matchedAgeRecordsInBbox": matching_report.get("matchedAgeRecordsInBbox"),
            "matchRateInBboxPct": matching_report.get("matchRateInBboxPct"),
            "highConfidenceRateInBboxPct": matching_report.get("highConfidenceRateInBboxPct"),
            "matchedFootprints": matching_report.get("matchedFootprints"),
            "ambiguousFootprints": matching_report.get("ambiguousFootprints"),
            "footprintsWithoutAge": matching_report.get("footprintsWithoutAge"),
        }
        if matching_report
        else None,
        "coverage3D": coverage_3d,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(stats, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"[statistics] Exported statistics ({min_year}–{max_year}, {len(by_year)} years) → {output_path}")
    return stats
