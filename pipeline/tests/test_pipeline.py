"""Unit tests for the HK ChronoBuild geospatial data pipeline."""

from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import Polygon

from pipeline.config import CRS_WGS84
from pipeline.generate_statistics import generate_statistics
from pipeline.match_buildings import match_buildings
from pipeline.normalize import is_valid_hk_coord, normalize_bd_csv, parse_permit_date
from pipeline.process_geometry import derive_physical_height


class TestDateParsing:
    def test_valid_iso_date(self) -> None:
        iso, year, status = parse_permit_date("1984-05-03")
        assert iso == "1984-05-03"
        assert year == 1984
        assert status == "valid"

    def test_missing_or_blank_never_becomes_1970_or_zero(self) -> None:
        for val in (None, "", "   "):
            iso, year, status = parse_permit_date(val)
            assert iso is None
            assert year is None
            assert status == "missing"

    def test_malformed_dates(self) -> None:
        for val in ("03/05/1984", "1984-13-01", "1984-02-30", "N/A", "2020"):
            iso, year, status = parse_permit_date(val)
            assert iso is None
            assert year is None
            assert status == "malformed"

    def test_out_of_range_years(self) -> None:
        iso, year, status = parse_permit_date("1700-01-01")
        assert iso is None
        assert year is None
        assert status == "out_of_range"

        iso, year, status = parse_permit_date("2099-01-01")
        assert iso is None
        assert year is None
        assert status == "out_of_range"


class TestCoordinatesAndHeight:
    def test_hk_coord_validation(self) -> None:
        assert is_valid_hk_coord(22.282, 114.158) is True
        # Swapped lat/lng must be rejected
        assert is_valid_hk_coord(114.158, 22.282) is False
        assert is_valid_hk_coord(None, 114.158) is False
        assert is_valid_hk_coord(0.0, 0.0) is False

    def test_derive_physical_height(self) -> None:
        assert derive_physical_height(3.7, 127.5) == 123.8
        assert derive_physical_height(50.0, 50.0) is None
        assert derive_physical_height(60.0, 50.0) is None
        assert derive_physical_height(None, 100.0) is None
        assert derive_physical_height(3.7, None) is None
        assert derive_physical_height("bad", 100.0) is None


class TestNormalization:
    def test_normalize_bd_csv_handles_bom_and_missing(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "sample.csv"
        header = (
            "OBJECTID,ADDRESS_E,ADDRESS_C,SEARCH1_E,SEARCH1_C,SEARCH2_E,SEARCH2_C,"
            "NSEARCH1_E,NSEARCH2_E,NSEARCH3_E,NSEARCH4_E,NSEARCH4_C,NSEARCH5_E,NSEARCH5_C,LATITUDE,LONGITUDE\n"
        )
        rows = (
            "1,1 CONNAUGHT PLACE,康樂廣場1號,Central & Western,中西區,Hong Kong,香港,1001,HK1/73,1973-01-15,Tower,座,Office/Commercial,寫字樓/商業,22.2829,114.1592\n"
            "2,UNDATED SITE,無日期,Central & Western,中西區,Hong Kong,香港,1002,, ,Podium,平台,Others,其他,22.2810,114.1580\n"
            "3,SWAPPED COORD,錯誤坐標,Central & Western,中西區,Hong Kong,香港,1003,HK2/90,1990-05-01,Tower,座,Residential/Composite,住宅/綜合用途,114.1580,22.2810\n"
        )
        csv_path.write_bytes(("\ufeff" + header + rows).encode("utf-8"))
        out_parquet = tmp_path / "norm.parquet"
        df = normalize_bd_csv(csv_path, output_path=out_parquet)

        assert len(df) == 2  # swapped coordinate dropped
        row1 = df[df["id"] == "1001"].iloc[0]
        assert int(row1["permitYear"]) == 1973
        row2 = df[df["id"] == "1002"].iloc[0]
        assert pd.isna(row2["permitYear"])
        assert row2["dateStatus"] == "missing"


class TestSpatialMatching:
    def _make_records(self, rows: list[dict]) -> pd.DataFrame:
        df = pd.DataFrame(rows)
        df["permitYear"] = pd.array(df["permitYear"], dtype="Int64")
        df["storeys"] = pd.array([None] * len(df), dtype="Int64")
        return df

    def test_tower_podium_disambiguation_and_conflict_detection(self, tmp_path: Path) -> None:
        # Overlapping tower + podium polygons around Central (114.159, 22.283)
        poly_podium = Polygon([
            (114.1585, 22.2825), (114.1595, 22.2825),
            (114.1595, 22.2835), (114.1585, 22.2835),
        ])
        poly_tower = Polygon([
            (114.1588, 22.2828), (114.1592, 22.2828),
            (114.1592, 22.2832), (114.1588, 22.2832),
        ])
        poly_conflict = Polygon([
            (114.1600, 22.2825), (114.1610, 22.2825),
            (114.1610, 22.2835), (114.1600, 22.2835),
        ])

        fps = gpd.GeoDataFrame(
            {
                "footprintId": ["fp_podium", "fp_tower", "fp_conflict"],
                "landsdBuildingId": pd.array([9999991, 9999992, 9999993], dtype="Int64"),
                "blockType": ["Podium", "Tower", "Tower"],
                "nameEn": ["Test Podium", "Test Tower", "Conflict Tower"],
                "nameZh": ["測試平台", "測試大樓", "衝突大樓"],
                "baseElevation": [4.0, 4.0, 4.0],
                "roofElevation": [24.0, 124.0, 84.0],
                "heightMeters": [20.0, 120.0, 80.0],
                "storeys": pd.array([4, 30, 20], dtype="Int64"),
                "areaSqm": [10000.0, 1600.0, 10000.0],
            },
            geometry=[poly_podium, poly_tower, poly_conflict],
            crs=CRS_WGS84,
        )

        records = self._make_records([
            {
                "id": "b1", "blockId": "b1", "buildingType": "Tower", "permitYear": 1975,
                "usageEn": "Office/Commercial", "districtEn": "Central & Western",
                "addressEn": "A", "addressZh": "甲", "latitude": 22.2830, "longitude": 114.1590,
            },
            {
                "id": "b2", "blockId": "b2", "buildingType": "Podium", "permitYear": 1974,
                "usageEn": "Office/Commercial", "districtEn": "Central & Western",
                "addressEn": "A", "addressZh": "甲", "latitude": 22.2830, "longitude": 114.1590,
            },
            {
                "id": "c1", "blockId": "c1", "buildingType": "Tower", "permitYear": 1980,
                "usageEn": "Residential/Composite", "districtEn": "Central & Western",
                "addressEn": "B", "addressZh": "乙", "latitude": 22.2830, "longitude": 114.1604,
            },
            {
                "id": "c2", "blockId": "c2", "buildingType": "Tower", "permitYear": 1995,
                "usageEn": "Residential/Composite", "districtEn": "Central & Western",
                "addressEn": "B", "addressZh": "乙", "latitude": 22.2830, "longitude": 114.1606,
            },
        ])

        matched_rec, matched_fps, report = match_buildings(
            records,
            fps,
            coverage_bbox=(22.280, 114.155, 22.286, 114.165),
            output_parquet=tmp_path / "m_rec.parquet",
            output_footprints_parquet=tmp_path / "m_fp.parquet",
            report_path=tmp_path / "report.json",
            unmatched_csv_path=tmp_path / "unmatched.csv",
        )

        # Tower point matched Tower polygon; Podium point matched Podium polygon
        assert matched_rec[matched_rec["id"] == "b1"].iloc[0]["footprintId"] == "fp_tower"
        assert matched_rec[matched_rec["id"] == "b1"].iloc[0]["heightMeters"] == 120.0
        assert matched_rec[matched_rec["id"] == "b2"].iloc[0]["footprintId"] == "fp_podium"
        assert matched_rec[matched_rec["id"] == "b2"].iloc[0]["heightMeters"] == 20.0

        # Conflicting permit years flagged ambiguous instead of guessing
        conflict_fp = matched_fps[matched_fps["footprintId"] == "fp_conflict"].iloc[0]
        assert conflict_fp["matchConfidence"] == "ambiguous"
        assert pd.isna(conflict_fp["permitYear"])
        assert report["ambiguousFootprints"] == 1


class TestStatistics:
    def test_statistics_sums_match(self, tmp_path: Path) -> None:
        df = pd.DataFrame({
            "id": ["1", "2", "3", "4"],
            "permitYear": pd.array([1960, 1960, 1980, None], dtype="Int64"),
            "permitDate": ["1960-01-01", "1960-06-01", "1980-03-01", None],
            "districtEn": ["Central & Western", "Central & Western", "Wan Chai", "Wan Chai"],
            "districtZh": ["中西區", "中西區", "灣仔區", "灣仔區"],
            "usageEn": ["Residential/Composite", "Office/Commercial", "Residential/Composite", "Others"],
            "buildingType": ["Tower", "Tower", "Podium", "Tower"],
            "latitude": [22.28, 22.28, 22.27, 22.27],
            "longitude": [114.15, 114.16, 114.17, 114.18],
        })
        out = tmp_path / "stats.json"
        stats = generate_statistics(df, output_path=out)
        assert stats["totalRecords"] == 4
        assert stats["datedRecords"] == 3
        assert stats["undatedRecords"] == 1
        assert stats["minYear"] == 1960
        assert stats["maxYear"] == 1980
        assert sum(x["count"] for x in stats["byYear"]) == 3
        assert json.loads(out.read_text())["totalRecords"] == 4


class TestNameEnrichment:
    def test_addr_and_name_normalization(self) -> None:
        from pipeline.enrich_names import (
            extract_bd_legacy_name_en,
            extract_bd_legacy_name_zh,
            normalize_addr_en,
            normalize_addr_zh,
            normalize_name_key,
        )

        assert normalize_addr_zh("駿業街58號 宏開工業大廈") == "駿業街58號"
        assert normalize_addr_zh("告士打道108號 光大中心") == "告士打道108號"
        assert normalize_addr_en("58 TSUN YIP ST WIDER INDUSTRIAL BUILDING") == "58 TSUN YIP ST"
        assert normalize_addr_en("58 Tsun Yip Street") == "58 TSUN YIP ST"
        assert normalize_addr_en("GROUND FLOOR: 100 CONNAUGHT RD. C. UPPER FLOORS: 199 DES VOEUX RD. C.") == "199 DES VOEUX RD C"
        # Formatting-only differences normalize identically
        assert normalize_name_key("A. Lei Wah Building") == normalize_name_key("A Lei Wah Building")
        assert normalize_name_key("YF Life Tower") == normalize_name_key("YF LIFE TOWER")
        assert extract_bd_legacy_name_en("58 TSUN YIP ST WIDER INDUSTRIAL BUILDING") == "WIDER INDUSTRIAL BUILDING"
        assert extract_bd_legacy_name_zh("駿業街58號 宏開工業大廈") == "宏開工業大廈"

    def test_rvd_archive_diff_and_stale_podium_fix(self, tmp_path: Path) -> None:
        from pipeline.enrich_names import enrich_building_names, parse_rvd_xml

        snap_2020 = parse_rvd_xml(b"""<?xml version="1.0" encoding="UTF-8"?>
        <data-set>
          <Record>
            <EnglishBuildingName1>TY Wider</EnglishBuildingName1>
            <ChineseBuildingName1>&#23439;&#38283;&#20013;&#24515;</ChineseBuildingName1>
            <EnglishAddress1>58 Tsun Yip St.</EnglishAddress1>
            <ChineseAddress1>&#39423;&#26989;&#34903;58&#34399;</ChineseAddress1>
            <YearBuild>1981</YearBuild>
          </Record>
          <Record>
            <EnglishBuildingName1>A. Lei Wah Building</EnglishBuildingName1>
            <ChineseBuildingName1>&#21033;&#33775;&#27155;</ChineseBuildingName1>
            <EnglishAddress1>8 Ashley Rd.</EnglishAddress1>
            <ChineseAddress1>&#20126;&#22763;&#21400;&#36947;8&#34399;</ChineseAddress1>
            <YearBuild>1971</YearBuild>
          </Record>
        </data-set>""")
        snap_cur = parse_rvd_xml(b"""<?xml version="1.0" encoding="UTF-8"?>
        <data-set>
          <Record>
            <EnglishBuildingName1>Telecom Digital Tower</EnglishBuildingName1>
            <ChineseBuildingName1>&#38651;&#35338;&#25976;&#30908;&#22823;&#27155;</ChineseBuildingName1>
            <EnglishAddress1>58 Tsun Yip St.</EnglishAddress1>
            <ChineseAddress1>&#39423;&#26989;&#34903;58&#34399;</ChineseAddress1>
            <YearBuild>1981</YearBuild>
          </Record>
          <Record>
            <EnglishBuildingName1>A Lei Wah Building</EnglishBuildingName1>
            <ChineseBuildingName1>&#21033;&#33775;&#27155;</ChineseBuildingName1>
            <EnglishAddress1>8 Ashley Rd.</EnglishAddress1>
            <ChineseAddress1>&#20126;&#22763;&#21400;&#36947;8&#34399;</ChineseAddress1>
            <YearBuild>1971</YearBuild>
          </Record>
        </data-set>""")

        records = pd.DataFrame([
            {
                "id": "1003909",
                "permitYear": 1981,
                "addressEn": "58 TSUN YIP ST WIDER INDUSTRIAL BUILDING",
                "addressZh": "駿業街58號 宏開工業大廈",
                "nameEn": None,
                "nameZh": None,
                "footprintId": None,
            },
            {
                "id": "2000001",
                "permitYear": 1971,
                "addressEn": "8 ASHLEY RD A. LEI WAH BUILDING",
                "addressZh": "亞士厘道8號 利華樓",
                "nameEn": None,
                "nameZh": None,
                "footprintId": None,
            },
            {
                "id": "3000001",
                "permitYear": 1993,
                "addressEn": "33 LOCKHART RD YF LIFE TOWER",
                "addressZh": "駱克道33號 萬通保險大廈",
                "nameEn": "MASSMUTUAL TOWER",
                "nameZh": "美國萬通大廈",
                "footprintId": "pod_33",
            },
        ])
        records["permitYear"] = pd.array(records["permitYear"], dtype="Int64")

        pod_poly = Polygon([
            (114.1700, 22.2775), (114.1710, 22.2775),
            (114.1710, 22.2785), (114.1700, 22.2785),
        ])
        tow_poly = Polygon([
            (114.1702, 22.2777), (114.1708, 22.2777),
            (114.1708, 22.2783), (114.1702, 22.2783),
        ])
        fps = gpd.GeoDataFrame(
            {
                "footprintId": ["pod_33", "tow_33"],
                "blockType": ["Podium", "Tower"],
                "nameEn": ["MASSMUTUAL TOWER", "YF Life Tower"],
                "nameZh": ["美國萬通大廈", "萬通保險大廈"],
                "dateStamp": ["2/5/2023", "25/5/2023"],
                "matchedRecordId": ["3000001", None],
            },
            geometry=[pod_poly, tow_poly],
            crs=CRS_WGS84,
        )

        enriched, enriched_fps, report = enrich_building_names(
            records,
            footprints_gdf=fps,
            snapshots=[("2020", snap_2020), ("2023", snap_2020), ("current", snap_cur)],
            rvd_meta={"archiveYears": ["2020", "2023"]},
            output_records_parquet=tmp_path / "rec.parquet",
            output_footprints_parquet=tmp_path / "fp.parquet",
            report_path=tmp_path / "name-report.json",
        )

        # 58 Tsun Yip St gets Telecom Digital Tower + both TY Wider (2020–2023) & WIDER INDUSTRIAL BUILDING
        r1 = enriched[enriched["id"] == "1003909"].iloc[0]
        assert r1["nameEn"] == "Telecom Digital Tower"
        assert r1["nameZh"] == "電訊數碼大樓"
        former1 = json.loads(r1["formerNamesJson"])
        assert any(f["nameEn"] == "TY Wider" and f["period"] == "2020–2023" for f in former1)
        assert any(f["nameEn"] == "WIDER INDUSTRIAL BUILDING" and f["source"] == "bd-record" for f in former1)

        # Formatting-only difference (A. Lei Wah vs A Lei Wah) must NOT emit former names
        r2 = enriched[enriched["id"] == "2000001"].iloc[0]
        assert pd.isna(r2["formerNamesJson"])

        # Stale ALL-CAPS podium overridden by Tower name
        assert enriched_fps is not None
        assert enriched_fps[enriched_fps["footprintId"] == "pod_33"].iloc[0]["nameEn"] == "YF Life Tower"
        r3 = enriched[enriched["id"] == "3000001"].iloc[0]
        assert r3["nameEn"] == "YF Life Tower"
        former3 = json.loads(r3["formerNamesJson"])
        assert any(f["nameEn"] == "MASSMUTUAL TOWER" and f["source"] == "landsd-podium" for f in former3)
        assert report["stalePodiumsFixed"] == 1


class TestMarketDataPipeline:
    def test_rvd_csv_and_unit_conversion(self) -> None:
        from pipeline.fetch_market_data import (
            aggregate_tps_estates,
            normalize_month_key,
            parse_float,
            parse_landreg_year,
            parse_rvd_csv,
            sqm_to_psf,
        )

        assert parse_float("144,874") == 144874.0
        assert parse_float("-") is None
        assert parse_float("n/a") is None
        assert sqm_to_psf(144874.0, 0) == 13459
        assert normalize_month_key("10-2026") == "2026-10"

        sample_csv = (
            "PRIVATE DOMESTIC - PRICE INDICES [MONTHLY],,,,\n"
            "Month,Class A,Class A - Remarks,All Classes,All Classes - Remarks\n"
            "09-2026,341,P,320.9,P\n"
            "10-2026,339.2,P,319,P\n"
        )
        rows = parse_rvd_csv(sample_csv)
        assert len(rows) == 2
        assert rows[1][0] == "10-2026"
        assert rows[1][1]["All Classes"] == 319.0
        assert "All Classes - Remarks" not in rows[1][1]

        lr_sample = [
            {"Range of Consideration ($ million)": "Less than 1", "Jan": "10", "Feb": "12"},
            {"Range of Consideration ($ million)": "Total", "Jan": "3,600", "Feb": "3,200", "Mar": ""},
        ]
        total, months = parse_landreg_year(lr_sample)
        assert total == 6800
        assert months == 2

        tps_en = [
            {
                "estate_name": "LEUNG KING ESTATE",
                "estate_map_latitude": "22.40756",
                "estate_map_longitude": "113.96332",
                "transaction_price": "610600",
                "transaction_price_per_sq": "14893/1378",
                "discount_rate": "79",
                "assignment_date": "22-12-2026",
            },
            {
                "estate_name": "LEUNG KING ESTATE",
                "estate_map_latitude": "22.40756",
                "estate_map_longitude": "113.96332",
                "transaction_price": "590000",
                "transaction_price_per_sq": "14000/1300",
                "discount_rate": "75",
                "assignment_date": "10-06-2026",
            },
        ]
        tps_tc = [
            {
                "estate_name": "良景邨",
                "estate_map_latitude": "22.40756",
                "estate_map_longitude": "113.96332",
            }
        ]
        estates = aggregate_tps_estates(tps_en, tps_tc)
        assert len(estates) == 1
        assert estates[0]["nameZh"] == "良景邨"
        assert estates[0]["totalDeals"] == 2
        assert estates[0]["recentDeals12m"] == 2
        assert estates[0]["medianPsfRecent"] == 1339
        assert estates[0]["latestDate"] == "2026-12-22"


class TestDetailShards:
    def test_fnv1a_shard_key_and_writer(self, tmp_path: Path) -> None:
        from pipeline.export_geojson import detail_shard_key, write_detail_shards

        assert detail_shard_key("1003909") == "37"
        assert detail_shard_key("606599") == "dc"
        assert detail_shard_key("101") == "2f"

        sample = {
            "1003909": {"id": "1003909", "nameEn": "Telecom Digital Tower"},
            "606599": {"id": "606599", "nameEn": "Nam Hoi Mansion"},
            "101": {"id": "101", "nameEn": "Jardine House"},
        }
        count, total_bytes = write_detail_shards(sample, tmp_path / "details")
        assert count == 256
        assert total_bytes > 0
        assert json.loads((tmp_path / "details" / "37.json").read_text())["1003909"]["nameEn"] == "Telecom Digital Tower"
        assert json.loads((tmp_path / "details" / "dc.json").read_text())["606599"]["nameEn"] == "Nam Hoi Mansion"
        assert json.loads((tmp_path / "details" / "2f.json").read_text())["101"]["nameEn"] == "Jardine House"



