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

    def test_swapped_tower_podium_labels_ifc2_pattern(self, tmp_path: Path) -> None:
        # Podium surrounds Tower; BD swaps Tower/Podium labels (Mall labeled Tower, IFC2 labeled Podium)
        poly_podium = Polygon([
            (114.1575, 22.2845), (114.1600, 22.2845),
            (114.1600, 22.2860), (114.1575, 22.2860),
        ])
        poly_tower = Polygon([
            (114.1590, 22.2850), (114.1596, 22.2850),
            (114.1596, 22.2856), (114.1590, 22.2856),
        ])
        fps = gpd.GeoDataFrame(
            {
                "footprintId": ["fp_pod", "fp_ifc2"],
                "landsdBuildingId": pd.array([251270, 239374], dtype="Int64"),
                "blockType": ["Podium", "Tower"],
                "nameEn": ["International Finance Centre", "Two International Finance Centre"],
                "nameZh": ["國際金融中心", "國際金融中心二期"],
                "baseElevation": [5.0, 29.7],
                "roofElevation": [45.6, 408.2],
                "heightMeters": [40.6, 378.5],
                "storeys": pd.array([6, pd.NA], dtype="Int64"),
                "areaSqm": [25000.0, 3500.0],
            },
            geometry=[poly_podium, poly_tower],
            crs=CRS_WGS84,
        )
        records = self._make_records([
            {
                "id": "5241876", "blockId": "5241876", "buildingType": "Tower", "permitYear": 2003,
                "usageEn": "Office/Commercial", "districtEn": "Central & Western",
                "addressEn": "8 FINANCE ST INTERNATIONAL FINANCE CENTRE MALL",
                "addressZh": "金融街8號 國際金融中心商場",
                "latitude": 22.2855, "longitude": 114.1583,
            },
            {
                "id": "5241877", "blockId": "5241877", "buildingType": "Podium", "permitYear": 2003,
                "usageEn": "Office/Commercial", "districtEn": "Central & Western",
                "addressEn": "8 FINANCE ST TWO INTERNATIONAL FINANCE CENTRE",
                "addressZh": "金融街8號 國際金融中心二期",
                "latitude": 22.2853, "longitude": 114.1593,
            },
        ])
        matched_rec, matched_fps, report = match_buildings(
            records, fps,
            coverage_bbox=(22.284, 114.157, 22.287, 114.161),
            output_parquet=tmp_path / "m_rec.parquet",
            output_footprints_parquet=tmp_path / "m_fp.parquet",
            report_path=tmp_path / "report.json",
            unmatched_csv_path=tmp_path / "unmatched.csv",
        )
        t_fp = matched_fps[matched_fps["footprintId"] == "fp_ifc2"].iloc[0]
        p_fp = matched_fps[matched_fps["footprintId"] == "fp_pod"].iloc[0]
        assert t_fp["matchedRecordId"] == "5241877"
        assert t_fp["permitYear"] == 2003
        assert t_fp["matchMethod"] == "swapped-type-containment"
        assert p_fp["matchedRecordId"] == "5241876"
        assert p_fp["permitYear"] == 2003
        assert matched_rec[matched_rec["id"] == "5241877"].iloc[0]["footprintId"] == "fp_ifc2"
        assert matched_rec[matched_rec["id"] == "5241877"].iloc[0]["heightMeters"] == 378.5
        assert pd.isna(matched_rec[matched_rec["id"] == "5241877"].iloc[0]["storeys"])
        assert matched_rec[matched_rec["id"] == "5241876"].iloc[0]["footprintId"] == "fp_pod"
        assert matched_rec[matched_rec["id"] == "5241876"].iloc[0]["heightMeters"] == 40.6
        assert matched_rec[matched_rec["id"] == "5241876"].iloc[0]["storeys"] == 6
        assert report["swappedTypeTowerFootprints"] == 1

    def test_offset_tower_on_podium_and_donut_cutout(self, tmp_path: Path) -> None:
        # Case A: Overlapping podium with both BD Podium and offset BD Tower point -> rerouted, podium keeps own BD rec
        pod_a = Polygon([(114.160, 22.280), (114.162, 22.280), (114.162, 22.282), (114.160, 22.282)])
        tow_a = Polygon([(114.1605, 22.2805), (114.1610, 22.2805), (114.1610, 22.2810), (114.1605, 22.2810)])

        # Case B: Donut podium wrapping around Tower (0 overlap area, BD Tower point inside podium adjacent to tower)
        tow_b = Polygon([(114.1705, 22.2805), (114.1710, 22.2805), (114.1710, 22.2810), (114.1705, 22.2810)])
        pod_b = Polygon(
            [(114.1700, 22.2800), (114.1715, 22.2800), (114.1715, 22.2815), (114.1700, 22.2815)],
            holes=[list(tow_b.exterior.coords)],
        )

        # Case C: Single BD Tower record on podium (no separate BD Podium record) -> tower-linked-podium
        pod_c = Polygon([(114.180, 22.280), (114.182, 22.280), (114.182, 22.282), (114.180, 22.282)])
        tow_c = Polygon([(114.1805, 22.2805), (114.1810, 22.2805), (114.1810, 22.2810), (114.1805, 22.2810)])

        fps = gpd.GeoDataFrame(
            {
                "footprintId": ["pod_a", "tow_a", "pod_b", "tow_b", "pod_c", "tow_c"],
                "landsdBuildingId": pd.array([1, 2, 3, 4, 5, 6], dtype="Int64"),
                "blockType": ["Podium", "Tower", "Podium", "Tower", "Podium", "Tower"],
                "nameEn": [
                    "Grand Central", "Grand Central Tower 1",
                    "Harbour Grand Hong Kong", "Harbour Grand Hong Kong",
                    "Manhattan Place", "Manhattan Place",
                ],
                "nameZh": ["凱滙", "凱滙第1座", "港島海逸君綽酒店", "港島海逸君綽酒店", "曼克頓廣場", "曼克頓廣場"],
                "baseElevation": [5.0, 20.0, 5.0, 5.0, 5.0, 20.0],
                "roofElevation": [25.0, 146.6, 25.0, 164.5, 25.0, 166.1],
                "heightMeters": [20.0, 126.6, 20.0, 159.5, 20.0, 146.1],
                "storeys": pd.array([4, 40, 4, 42, 4, 41], dtype="Int64"),
                "areaSqm": [20000.0, 2500.0, 18000.0, 2000.0, 20000.0, 2500.0],
            },
            geometry=[pod_a, tow_a, pod_b, tow_b, pod_c, tow_c],
            crs=CRS_WGS84,
        )
        records = self._make_records([
            {
                "id": "a_pod", "blockId": "a_pod", "buildingType": "Podium", "permitYear": 2020,
                "usageEn": "Residential/Composite", "districtEn": "Kwun Tong",
                "addressEn": "33 HIP WO ST GRAND CENTRAL PODIUM", "addressZh": "協和街33號 凱滙平台",
                "latitude": 22.2802, "longitude": 114.1602,
            },
            {
                "id": "a_tow", "blockId": "a_tow", "buildingType": "Tower", "permitYear": 2020,
                "usageEn": "Residential/Composite", "districtEn": "Kwun Tong",
                "addressEn": "DOMESTIC BLOCK (TOWER 1) 33 HIP WO ST GRAND CENTRAL", "addressZh": "協和街33號 凱滙第1座",
                "latitude": 22.28047, "longitude": 114.16075,  # just outside tow_a on pod_a
            },
            {
                "id": "b_pod", "blockId": "b_pod", "buildingType": "Podium", "permitYear": 2008,
                "usageEn": "Office/Commercial", "districtEn": "Eastern",
                "addressEn": "23 OIL ST HARBOUR GRAND HONG KONG", "addressZh": "油街23號 港島海逸君綽酒店",
                "latitude": 22.2802, "longitude": 114.1702,
            },
            {
                "id": "b_tow", "blockId": "b_tow", "buildingType": "Tower", "permitYear": 2008,
                "usageEn": "Office/Commercial", "districtEn": "Eastern",
                "addressEn": "23 OIL ST HARBOUR GRAND HONG KONG", "addressZh": "油街23號 港島海逸君綽酒店",
                "latitude": 22.28049, "longitude": 114.17075,  # inside donut podium just touching tow_b
            },
            {
                "id": "c_tow", "blockId": "c_tow", "buildingType": "Tower", "permitYear": 2008,
                "usageEn": "Office/Commercial", "districtEn": "Kwun Tong",
                "addressEn": "23 WANG TAI RD MANHATTAN PLACE", "addressZh": "宏泰道23號 曼克頓廣場",
                "latitude": 22.2804, "longitude": 114.1807,
            },
        ])
        matched_rec, matched_fps, report = match_buildings(
            records, fps,
            coverage_bbox=(22.279, 114.159, 22.283, 114.183),
            output_parquet=tmp_path / "m_rec.parquet",
            output_footprints_parquet=tmp_path / "m_fp.parquet",
            report_path=tmp_path / "report.json",
            unmatched_csv_path=tmp_path / "unmatched.csv",
        )
        assert matched_fps[matched_fps["footprintId"] == "tow_a"].iloc[0]["matchMethod"] == "podium-tower-reroute"
        assert matched_fps[matched_fps["footprintId"] == "pod_a"].iloc[0]["matchedRecordId"] == "a_pod"
        assert matched_fps[matched_fps["footprintId"] == "tow_b"].iloc[0]["matchMethod"] == "podium-tower-reroute"
        assert matched_fps[matched_fps["footprintId"] == "pod_b"].iloc[0]["matchedRecordId"] == "b_pod"
        assert matched_fps[matched_fps["footprintId"] == "tow_c"].iloc[0]["matchMethod"] == "podium-tower-reroute"
        assert matched_fps[matched_fps["footprintId"] == "pod_c"].iloc[0]["matchMethod"] == "tower-linked-podium"
        assert matched_rec[matched_rec["id"] == "c_tow"].iloc[0]["footprintId"] == "tow_c"
        assert report["reroutedTowerFootprints"] == 3
        assert report["towerLinkedPodiumFootprints"] == 1

    def test_podium_inheritance_and_multiphase_guard(self, tmp_path: Path) -> None:
        # Estate 1: Single-year podium with agreeing sibling tower -> unmatched Tower 1 inherits 2006
        pod_1 = Polygon([(114.190, 22.310), (114.192, 22.310), (114.192, 22.312), (114.190, 22.312)])
        tow_1a = Polygon([(114.1902, 22.3102), (114.1907, 22.3102), (114.1907, 22.3107), (114.1902, 22.3107)])
        tow_1b = Polygon([(114.1912, 22.3102), (114.1917, 22.3102), (114.1917, 22.3107), (114.1912, 22.3107)])

        # Estate 2: Multi-phase podium with unrelated tower name -> must stay unmatched!
        pod_2 = Polygon([(114.200, 22.310), (114.202, 22.310), (114.202, 22.312), (114.200, 22.312)])
        tow_2 = Polygon([(114.2005, 22.3105), (114.2010, 22.3105), (114.2010, 22.3110), (114.2005, 22.3110)])

        # Estate 3: Podium with conflicting sibling tower year -> unmatched Tower 3 must stay unmatched!
        pod_3 = Polygon([(114.210, 22.310), (114.212, 22.310), (114.212, 22.312), (114.210, 22.312)])
        tow_3_sib = Polygon([(114.2102, 22.3102), (114.2107, 22.3102), (114.2107, 22.3107), (114.2102, 22.3107)])
        tow_3_unm = Polygon([(114.2112, 22.3102), (114.2117, 22.3102), (114.2117, 22.3107), (114.2112, 22.3107)])

        fps = gpd.GeoDataFrame(
            {
                "footprintId": ["pod_1", "tow_1a", "tow_1b", "pod_2", "tow_2", "pod_3", "tow_3_sib", "tow_3_unm"],
                "landsdBuildingId": pd.array([11, 12, 13, 21, 22, 31, 32, 33], dtype="Int64"),
                "blockType": ["Podium", "Tower", "Tower", "Podium", "Tower", "Podium", "Tower", "Tower"],
                "nameEn": [
                    "Grand Waterfront", "Grand Waterfront Tower 1", "Grand Waterfront Tower 3",
                    "The LOHAS", "Park Seasons Tower 2A",
                    "Mega Estate", "Mega Estate Tower 2", "Mega Estate Tower 1",
                ],
                "nameZh": ["翔龍灣", "翔龍灣第1座", "翔龍灣第3座", "康城商場", "日出康城第2A座", "大型屋苑", "大型屋苑第2座", "大型屋苑第1座"],
                "baseElevation": [5.0] * 8,
                "roofElevation": [25.0, 150.0, 150.0, 30.0, 195.0, 25.0, 140.0, 140.0],
                "heightMeters": [20.0, 145.0, 145.0, 25.0, 190.0, 20.0, 135.0, 135.0],
                "storeys": pd.array([4, 40, 40, 5, 50, 4, 38, 38], dtype="Int64"),
                "areaSqm": [20000.0, 2000.0, 2000.0, 20000.0, 2000.0, 20000.0, 2000.0, 2000.0],
            },
            geometry=[pod_1, tow_1a, tow_1b, pod_2, tow_2, pod_3, tow_3_sib, tow_3_unm],
            crs=CRS_WGS84,
        )
        records = self._make_records([
            {
                "id": "p1", "blockId": "p1", "buildingType": "Podium", "permitYear": 2006,
                "usageEn": "Residential/Composite", "districtEn": "Kowloon City",
                "addressEn": "38 SAN MA TAU ST GRAND WATERFRONT PLAZA", "addressZh": "新碼頭街38號 翔龍灣廣場",
                "latitude": 22.3115, "longitude": 114.1910,
            },
            {
                "id": "t1b", "blockId": "t1b", "buildingType": "Tower", "permitYear": 2006,
                "usageEn": "Residential/Composite", "districtEn": "Kowloon City",
                "addressEn": "38 SAN MA TAU ST GRAND WATERFRONT TOWER 3", "addressZh": "新碼頭街38號 翔龍灣第3座",
                "latitude": 22.31045, "longitude": 114.19145,
            },
            {
                "id": "p2", "blockId": "p2", "buildingType": "Podium", "permitYear": 2019,
                "usageEn": "Office/Commercial", "districtEn": "Sai Kung",
                "addressEn": "1 LOHAS PARK RD THE LOHAS", "addressZh": "康城路1號 康城商場",
                "latitude": 22.3115, "longitude": 114.2010,
            },
            {
                "id": "p3", "blockId": "p3", "buildingType": "Podium", "permitYear": 2015,
                "usageEn": "Residential/Composite", "districtEn": "Sha Tin",
                "addressEn": "1 MEGA RD MEGA ESTATE PODIUM", "addressZh": "大型路1號 大型屋苑平台",
                "latitude": 22.3115, "longitude": 114.2110,
            },
            {
                "id": "t3s", "blockId": "t3s", "buildingType": "Tower", "permitYear": 2018,
                "usageEn": "Residential/Composite", "districtEn": "Sha Tin",
                "addressEn": "1 MEGA RD MEGA ESTATE TOWER 2", "addressZh": "大型路1號 大型屋苑第2座",
                "latitude": 22.31045, "longitude": 114.21045,
            },
        ])
        _matched_rec, matched_fps, report = match_buildings(
            records, fps,
            coverage_bbox=(22.309, 114.189, 22.313, 114.213),
            output_parquet=tmp_path / "m_rec.parquet",
            output_footprints_parquet=tmp_path / "m_fp.parquet",
            report_path=tmp_path / "report.json",
            unmatched_csv_path=tmp_path / "unmatched.csv",
        )
        t1a_fp = matched_fps[matched_fps["footprintId"] == "tow_1a"].iloc[0]
        assert t1a_fp["matchMethod"] == "podium-inherited"
        assert t1a_fp["permitYear"] == 2006
        assert t1a_fp["matchedRecordId"] == "p1"
        assert matched_fps[matched_fps["footprintId"] == "tow_2"].iloc[0]["matchMethod"] == "unmatched"
        assert matched_fps[matched_fps["footprintId"] == "tow_3_unm"].iloc[0]["matchMethod"] == "unmatched"
        assert report["podiumInheritedTowerFootprints"] == 1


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

    def test_podium_inherited_tower_keeps_own_name(self, tmp_path: Path) -> None:
        from pipeline.enrich_names import enrich_building_names

        records = pd.DataFrame(
            {
                "id": ["p1"],
                "permitYear": pd.array([2006], dtype="Int64"),
                "addressEn": ["38 SAN MA TAU ST GRAND WATERFRONT PLAZA"],
                "addressZh": ["新碼頭街38號 翔龍灣廣場"],
                "nameEn": ["Grand Waterfront Plaza"],
                "nameZh": ["翔龍灣廣場"],
                "footprintId": ["pod_1"],
            }
        )
        fps = gpd.GeoDataFrame(
            {
                "footprintId": ["pod_1", "tow_1a"],
                "blockType": ["Podium", "Tower"],
                "matchedRecordId": ["p1", "p1"],
                "nameEn": ["Grand Waterfront Plaza", "Grand Waterfront Tower 1"],
                "nameZh": ["翔龍灣廣場", "翔龍灣第1座"],
                "dateStamp": [None, None],
            },
            geometry=[
                Polygon([(114.190, 22.310), (114.192, 22.310), (114.192, 22.312), (114.190, 22.312)]),
                Polygon([(114.195, 22.315), (114.196, 22.315), (114.196, 22.316), (114.195, 22.316)]),
            ],
            crs=CRS_WGS84,
        )
        _rec, enriched_fps, _rep = enrich_building_names(
            records,
            footprints_gdf=fps,
            snapshots=[("current", [])],
            rvd_meta={"archiveYears": []},
            output_records_parquet=tmp_path / "rec.parquet",
            output_footprints_parquet=tmp_path / "fp.parquet",
            report_path=tmp_path / "name-report.json",
        )
        assert enriched_fps is not None
        assert enriched_fps[enriched_fps["footprintId"] == "tow_1a"].iloc[0]["nameEn"] == "Grand Waterfront Tower 1"
        assert enriched_fps[enriched_fps["footprintId"] == "tow_1a"].iloc[0]["nameZh"] == "翔龍灣第1座"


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


class TestUpdateChecker:
    def test_compare_fingerprints_detects_market_vs_buildings_changes(self) -> None:
        from pipeline.check_updates import compare_fingerprints, decide_actions

        base = {
            "market": {
                "rvdMarket": {"1.1M.csv": {"lastModified": "Thu, 26 Nov 2026 02:00:06 GMT"}},
                "landRegistry": {"2026": {"lastModified": "Thu, 10 Dec 2026 04:00:05 GMT"}},
                "haTps": {"lastModified": "Tue, 22 Dec 2026 13:08:34 GMT", "etag": "v1"},
            },
            "buildings": {
                "buildingsDepartment": {"csvSha256": "abc", "csvBytes": 100},
                "rvdNames": {"urban": {"lastModified": "Fri, 30 Oct 2026 02:00:09 GMT"}},
                "landsdFootprints": {"featureCount": 341716, "maxDateStamp": 1797292800000},
            },
        }

        # Unchanged -> neither triggers
        same = compare_fingerprints(base, base)
        assert not same["marketChanged"]
        assert not same["buildingsChanged"]
        assert decide_actions("auto", False, same["marketChanged"], same["buildingsChanged"]) == (False, False)

        # Transient None probe does not trigger spurious change
        flaky = {
            "market": {**base["market"], "haTps": None},
            "buildings": {**base["buildings"], "landsdFootprints": None},
        }
        diff_flaky = compare_fingerprints(base, flaky)
        assert not diff_flaky["marketChanged"]
        assert not diff_flaky["buildingsChanged"]

        # Market-only change triggers market job only
        mkt_new = {
            "market": {**base["market"], "haTps": {"lastModified": "Mon, 28 Dec 2026 10:00:00 GMT", "etag": "v2"}},
            "buildings": base["buildings"],
        }
        diff_mkt = compare_fingerprints(base, mkt_new)
        assert diff_mkt["marketChanged"] and not diff_mkt["buildingsChanged"]
        assert diff_mkt["changedSources"] == ["market.haTps"]
        assert decide_actions("auto", False, diff_mkt["marketChanged"], diff_mkt["buildingsChanged"]) == (True, False)

        # Buildings/3D change triggers full job (and suppresses redundant market-only job)
        bldg_new = {
            "market": mkt_new["market"],
            "buildings": {**base["buildings"], "landsdFootprints": {"featureCount": 341800, "maxDateStamp": 1799999999999}},
        }
        diff_bldg = compare_fingerprints(base, bldg_new)
        assert diff_bldg["marketChanged"] and diff_bldg["buildingsChanged"]
        assert decide_actions("auto", False, diff_bldg["marketChanged"], diff_bldg["buildingsChanged"]) == (False, True)

    def test_merge_fingerprints_market_scope_preserves_buildings(self) -> None:
        from pipeline.check_updates import merge_fingerprints

        prev = {
            "checkedAt": "2026-12-27T00:00:00+00:00",
            "market": {
                "rvdMarket": {"1.1M.csv": {"lastModified": "old"}},
                "landRegistry": {"2026": {"lastModified": "old-lr"}},
                "haTps": {"lastModified": "old-tps"},
            },
            "buildings": {
                "buildingsDepartment": {"csvSha256": "keep-bd"},
                "rvdNames": {"urban": {"lastModified": "keep-rvd"}},
                "landsdFootprints": {"featureCount": 341716, "maxDateStamp": 1797292800000},
            },
        }
        cur = {
            "market": {
                "rvdMarket": None,  # failed probe should preserve old value
                "landRegistry": {"2026": {"lastModified": "new-lr"}},
                "haTps": {"lastModified": "new-tps"},
            },
            "buildings": {
                "buildingsDepartment": {"csvSha256": "should-not-write"},
                "rvdNames": {"urban": {"lastModified": "should-not-write"}},
                "landsdFootprints": {"featureCount": 999999, "maxDateStamp": 999999},
            },
        }
        merged = merge_fingerprints(prev, cur, scope="market")
        assert merged["market"]["rvdMarket"] == {"1.1M.csv": {"lastModified": "old"}}
        assert merged["market"]["landRegistry"] == {"2026": {"lastModified": "new-lr"}}
        assert merged["market"]["haTps"] == {"lastModified": "new-tps"}
        assert merged["buildings"] == prev["buildings"]


class TestIrregularityFixesAndNotes:
    def _make_records(self, rows: list[dict]) -> pd.DataFrame:
        df = pd.DataFrame(rows)
        df["permitYear"] = pd.array(df["permitYear"], dtype="Int64")
        if "permitDate" not in df.columns:
            df["permitDate"] = [f"{int(y)}-01-01" if pd.notna(y) else None for y in df["permitYear"]]
        if "addressZh" not in df.columns:
            df["addressZh"] = None
        if "storeys" not in df.columns:
            df["storeys"] = pd.array([None] * len(df), dtype="Int64")
        return df

    def test_pass_e_ambiguous_podium_reroute_and_guards(self, tmp_path: Path) -> None:
        # Case 1: K11 Musea (2017/2018 ambiguous podium) + K11 Artus offset BD Tower (6.7m away) -> rerouted
        pod_k11 = Polygon([(114.1735, 22.2935), (114.1750, 22.2935), (114.1750, 22.2950), (114.1735, 22.2950)])
        tow_artus = Polygon([(114.1743, 22.2940), (114.1748, 22.2940), (114.1748, 22.2945), (114.1743, 22.2945)])

        # Case 2: YMCA year-conflicted tower (1974 and 1991 both near tower) -> must STAY unmatched
        pod_ymca = Polygon([(114.1690, 22.2935), (114.1705, 22.2935), (114.1705, 22.2950), (114.1690, 22.2950)])
        tow_ymca = Polygon([(114.1695, 22.2940), (114.1700, 22.2940), (114.1700, 22.2945), (114.1695, 22.2945)])

        # Case 3: Unrelated distinct BD building name ("FESTIVAL CITY") near school tower -> must NOT match school
        pod_mtr = Polygon([(114.1800, 22.3700), (114.1820, 22.3700), (114.1820, 22.3720), (114.1800, 22.3720)])
        tow_school = Polygon([(114.1805, 22.3705), (114.1810, 22.3705), (114.1810, 22.3710), (114.1805, 22.3710)])

        fps = gpd.GeoDataFrame(
            {
                "footprintId": ["pod_k11", "tow_artus", "pod_ymca", "tow_ymca", "pod_mtr", "tow_school"],
                "landsdBuildingId": pd.array([1, 2, 3, 4, 5, 6], dtype="Int64"),
                "blockType": ["Podium", "Tower", "Podium", "Tower", "Podium", "Tower"],
                "nameEn": [
                    "K11 Musea", "K11 Artus",
                    "YMCA of Hong Kong", "YMCA of Hong Kong",
                    "MTR Tai Wai Depot", "Shatin Tsung Tsin Secondary School",
                ],
                "nameZh": ["K11人文購物藝術館", "K11寓館", "香港基督教青年會", "香港基督教青年會", "港鐵大圍車廠", "沙田崇真中學"],
                "baseElevation": [5.5, 48.5, 5.0, 20.0, 5.0, 15.0],
                "roofElevation": [48.5, 100.0, 20.0, 61.3, 25.0, 42.7],
                "heightMeters": [43.0, 51.5, 15.0, 41.3, 20.0, 27.7],
                "storeys": pd.array([5, 17, 3, 12, 4, 7], dtype="Int64"),
                "areaSqm": [20000.0, 2500.0, 18000.0, 2500.0, 25000.0, 2500.0],
            },
            geometry=[pod_k11, tow_artus, pod_ymca, tow_ymca, pod_mtr, tow_school],
            crs=CRS_WGS84,
        )
        records = self._make_records([
            {
                "id": "k11_p1", "blockId": "k11_p1", "buildingType": "Podium", "permitYear": 2017,
                "usageEn": "Office/Commercial", "districtEn": "Yau Tsim Mong",
                "addressEn": "18/24 SALISBURY RD", "latitude": 22.2937, "longitude": 114.1737,
            },
            {
                "id": "k11_p2", "blockId": "k11_p2", "buildingType": "Podium", "permitYear": 2018,
                "usageEn": "Office/Commercial", "districtEn": "Yau Tsim Mong",
                "addressEn": "Phase 2, Hotel Podium 18/24 SALISBURY RD", "latitude": 22.2938, "longitude": 114.1738,
            },
            {
                "id": "k11_artus", "blockId": "k11_artus", "buildingType": "Tower", "permitYear": 2018,
                "usageEn": "Office/Commercial", "districtEn": "Yau Tsim Mong",
                "addressEn": "Phase 2, Hotel Tower 18/24 SALISBURY RD", "addressZh": "18/24號梳士巴利道",
                "latitude": 22.29394, "longitude": 114.17455,
            },
            {
                "id": "ymca_74", "blockId": "ymca_74", "buildingType": "Tower", "permitYear": 1974,
                "usageEn": "Others", "districtEn": "Yau Tsim Mong",
                "addressEn": "41 SALISBURY RD Y.M.C.A. HOSTEL", "latitude": 22.29396, "longitude": 114.16975,
            },
            {
                "id": "ymca_91", "blockId": "ymca_91", "buildingType": "Tower", "permitYear": 1991,
                "usageEn": "Others", "districtEn": "Yau Tsim Mong",
                "addressEn": "41 SALISBURY RD Y.M.C.A. OF HONG KONG", "latitude": 22.29396, "longitude": 114.16976,
            },
            {
                "id": "fest_10", "blockId": "fest_10", "buildingType": "Tower", "permitYear": 2010,
                "usageEn": "Residential/Composite", "districtEn": "Sha Tin",
                "addressEn": "FESTIVAL CITY 1 MEI TIN RD", "latitude": 22.37046, "longitude": 114.18075,
            },
            {
                "id": "mtr_12", "blockId": "mtr_12", "buildingType": "Podium", "permitYear": 2012,
                "usageEn": "Office/Commercial", "districtEn": "Sha Tin",
                "addressEn": "1 MEI TIN RD", "latitude": 22.3715, "longitude": 114.1815,
            },
        ])
        matched_rec, matched_fps, _rep = match_buildings(
            records, fps,
            coverage_bbox=(22.290, 114.165, 22.380, 114.185),
            output_parquet=tmp_path / "m_rec.parquet",
            output_footprints_parquet=tmp_path / "m_fp.parquet",
            report_path=tmp_path / "report.json",
            unmatched_csv_path=tmp_path / "unmatched.csv",
        )
        artus = matched_fps[matched_fps["footprintId"] == "tow_artus"].iloc[0]
        assert artus["matchedRecordId"] == "k11_artus"
        assert artus["permitYear"] == 2018
        assert artus["matchMethod"] == "podium-tower-reroute"
        musea = matched_fps[matched_fps["footprintId"] == "pod_k11"].iloc[0]
        assert musea["matchMethod"] == "ambiguous"
        assert musea["ambiguousYears"] == "2017, 2018"
        assert matched_fps[matched_fps["footprintId"] == "tow_ymca"].iloc[0]["matchMethod"] == "unmatched"
        assert matched_fps[matched_fps["footprintId"] == "tow_school"].iloc[0]["matchMethod"] == "unmatched"
        assert matched_rec[matched_rec["id"] == "fest_10"].iloc[0]["matchMethod"] == "unmatched"

    def test_pass_d_podium_linking_and_institutional_guard(self, tmp_path: Path) -> None:
        # Case 1: Regent/InterContinental podium (unmatched) under single-year matched Tower -> tower-linked-podium
        pod_reg = Polygon([(114.1710, 22.2930), (114.1725, 22.2930), (114.1725, 22.2945), (114.1710, 22.2945)])
        tow_reg = Polygon([(114.1715, 22.2935), (114.1720, 22.2935), (114.1720, 22.2940), (114.1715, 22.2940)])

        # Case 2: Institutional podium (IVE Chai Wan) under residential Knight Court -> must STAY unmatched
        pod_ive = Polygon([(114.2300, 22.2650), (114.2315, 22.2650), (114.2315, 22.2665), (114.2300, 22.2665)])
        tow_kc = Polygon([(114.2305, 22.2655), (114.2310, 22.2655), (114.2310, 22.2660), (114.2305, 22.2660)])

        fps = gpd.GeoDataFrame(
            {
                "footprintId": ["pod_reg", "tow_reg", "pod_ive", "tow_kc"],
                "landsdBuildingId": pd.array([10, 11, 20, 21], dtype="Int64"),
                "blockType": ["Podium", "Tower", "Podium", "Tower"],
                "nameEn": [
                    "HOTEL INTER-CONTINENTAL HONG KONG", "Regent Hong Kong",
                    "HONG KONG INSTITUTE OF VOCATIONAL EDUCATION (CHAI WAN)", "Knight Court",
                ],
                "nameZh": ["香港洲際酒店", "香港麗晶酒店", "香港專業教育學院(柴灣)", "爵士花園"],
                "baseElevation": [4.0, 35.6, 5.0, 20.0],
                "roofElevation": [35.6, 59.3, 25.0, 95.5],
                "heightMeters": [31.6, 23.7, 20.0, 75.5],
                "storeys": pd.array([None, 14, 4, 24], dtype="Int64"),
                "areaSqm": [15000.0, 2500.0, 15000.0, 2500.0],
            },
            geometry=[pod_reg, tow_reg, pod_ive, tow_kc],
            crs=CRS_WGS84,
        )
        records = self._make_records([
            {
                "id": "229486", "blockId": "229486", "buildingType": "Tower", "permitYear": 1983,
                "usageEn": "Office/Commercial", "districtEn": "Yau Tsim Mong",
                "addressEn": "18 SALISBURY RD NEW WORLD CENTRE HOTEL INTER-CONTINENTAL HONG KONG",
                "latitude": 22.29375, "longitude": 114.17175,
            },
            {
                "id": "kc_96", "blockId": "kc_96", "buildingType": "Tower", "permitYear": 1996,
                "usageEn": "Residential/Composite", "districtEn": "Eastern",
                "addressEn": "1 KNIGHT RD KNIGHT COURT",
                "latitude": 22.26575, "longitude": 114.23075,
            },
        ])
        _rec, matched_fps, _rep = match_buildings(
            records, fps,
            coverage_bbox=(22.260, 114.170, 22.300, 114.235),
            output_parquet=tmp_path / "m_rec.parquet",
            output_footprints_parquet=tmp_path / "m_fp.parquet",
            report_path=tmp_path / "report.json",
            unmatched_csv_path=tmp_path / "unmatched.csv",
        )
        p_reg = matched_fps[matched_fps["footprintId"] == "pod_reg"].iloc[0]
        assert p_reg["permitYear"] == 1983
        assert p_reg["matchMethod"] == "tower-linked-podium"
        assert p_reg["matchedRecordId"] == "229486"
        assert matched_fps[matched_fps["footprintId"] == "pod_ive"].iloc[0]["matchMethod"] == "unmatched"

    def test_pass_b2_and_pass_c2_stepped_subblocks(self, tmp_path: Path) -> None:
        # Pass B2: Mount Parker Residences (~7m offset, strong name match) vs Primary/Secondary guard (~7m offset)
        fp_mp = Polygon([(114.2150, 22.2830), (114.2154, 22.2830), (114.2154, 22.2834), (114.2150, 22.2834)])
        fp_sec = Polygon([(114.1850, 22.2750), (114.1854, 22.2750), (114.1854, 22.2754), (114.1850, 22.2754)])

        # Pass C2: H Zentre podium + matched tower + unnamed stepped box sharing baseElevation=14.1m
        pod_hz = Polygon([(114.1740, 22.2950), (114.1755, 22.2950), (114.1755, 22.2965), (114.1740, 22.2965)])
        tow_hz = Polygon([(114.1743, 22.2953), (114.1748, 22.2953), (114.1748, 22.2958), (114.1743, 22.2958)])
        tow_hz_step = Polygon([(114.1748, 22.2953), (114.1752, 22.2953), (114.1752, 22.2958), (114.1748, 22.2958)])

        fps = gpd.GeoDataFrame(
            {
                "footprintId": ["fp_mp", "fp_sec", "pod_hz", "tow_hz", "tow_hz_step"],
                "landsdBuildingId": pd.array([30, 31, 40, 41, 42], dtype="Int64"),
                "blockType": ["Tower", "Tower", "Podium", "Tower", "Tower"],
                "nameEn": ["MOUNT PARKER RESIDENCES", "St. Paul's Secondary School", "H Zentre", "H Zentre", None],
                "nameZh": ["柏傲山", "聖保祿中學", "H Zentre", "H Zentre", None],
                "baseElevation": [10.0, 10.0, 4.2, 14.1, 14.1],
                "roofElevation": [84.3, 28.1, 39.7, 90.0, 84.7],
                "heightMeters": [74.3, 18.1, 35.5, 75.9, 70.6],
                "storeys": pd.array([22, 6, 6, 15, None], dtype="Int64"),
                "areaSqm": [1600.0, 1600.0, 20000.0, 2500.0, 1800.0],
            },
            geometry=[fp_mp, fp_sec, pod_hz, tow_hz, tow_hz_step],
            crs=CRS_WGS84,
        )
        records = self._make_records([
            {
                "id": "mp_13", "blockId": "mp_13", "buildingType": "Tower", "permitYear": 2013,
                "usageEn": "Residential/Composite", "districtEn": "Eastern",
                "addressEn": "1 SAI WAN TERRACE MOUNT PARKER RESIDENCES",
                "latitude": 22.28293, "longitude": 114.2152,  # ~7.7m south of fp_mp
            },
            {
                "id": "pri_60", "blockId": "pri_60", "buildingType": "Tower", "permitYear": 1960,
                "usageEn": "Others", "districtEn": "Wan Chai",
                "addressEn": "81A WONG NAI CHUNG RD ST PAUL'S PRIMARY CATHOLIC SCHOOL",
                "latitude": 22.27493, "longitude": 114.1852,  # ~7.7m south of Secondary School
            },
            {
                "id": "hz_pod", "blockId": "hz_pod", "buildingType": "Podium", "permitYear": 2019,
                "usageEn": "Office/Commercial", "districtEn": "Yau Tsim Mong",
                "addressEn": "15 MIDDLE RD H ZENTRE", "latitude": 22.2962, "longitude": 114.1742,
            },
            {
                "id": "hz_tow", "blockId": "hz_tow", "buildingType": "Tower", "permitYear": 2019,
                "usageEn": "Office/Commercial", "districtEn": "Yau Tsim Mong",
                "addressEn": "15 MIDDLE RD H ZENTRE", "latitude": 22.29555, "longitude": 114.17455,
            },
        ])
        _rec, matched_fps, _rep = match_buildings(
            records, fps,
            coverage_bbox=(22.270, 114.170, 22.300, 114.220),
            output_parquet=tmp_path / "m_rec.parquet",
            output_footprints_parquet=tmp_path / "m_fp.parquet",
            report_path=tmp_path / "report.json",
            unmatched_csv_path=tmp_path / "unmatched.csv",
        )
        assert matched_fps[matched_fps["footprintId"] == "fp_mp"].iloc[0]["matchMethod"] == "name-verified-proximity"
        assert matched_fps[matched_fps["footprintId"] == "fp_sec"].iloc[0]["matchMethod"] == "unmatched"
        step = matched_fps[matched_fps["footprintId"] == "tow_hz_step"].iloc[0]
        assert step["matchMethod"] == "podium-inherited"
        assert step["permitYear"] == 2019
        assert step["matchedRecordId"] == "hz_tow"

    def test_extrusion_bases_and_unmatched_classifier(self) -> None:
        from pipeline.export_geojson import (
            classify_unmatched_footprint,
            compute_extrusion_bases,
            compute_extrusion_geometry,
        )

        # 1. Flat-ground urban podium + tower (Regent / InterContinental) -> stacked eb preserved, no rh override
        pod = Polygon([(114.1710, 22.2930), (114.1725, 22.2930), (114.1725, 22.2945), (114.1710, 22.2945)])
        tow = Polygon([(114.1715, 22.2935), (114.1720, 22.2935), (114.1720, 22.2940), (114.1715, 22.2940)])
        # 2. Steep hillside villa terrace (21 Black's Link: 196-238.1m, storeys=NA, houses on uphill & downhill steps)
        bl_pod = Polygon([(114.1890, 22.2580), (114.1900, 22.2580), (114.1900, 22.2590), (114.1890, 22.2590)])
        bl_up = Polygon([(114.1891, 22.2581), (114.1894, 22.2581), (114.1894, 22.2584), (114.1891, 22.2584)])
        bl_dn = Polygon([(114.1895, 22.2585), (114.1898, 22.2585), (114.1898, 22.2588), (114.1895, 22.2588)])
        # 3. Impossible height-per-storey hillside podium (2 storeys = 36.2m, buried villa)
        mb_pod = Polygon([(114.1650, 22.3400), (114.1660, 22.3400), (114.1660, 22.3410), (114.1650, 22.3410)])
        mb_tow = Polygon([(114.1652, 22.3402), (114.1655, 22.3402), (114.1655, 22.3405), (114.1652, 22.3405)])

        # 4. Multi-tier podium with omitted intermediate deck (Harbour Plaza Metropolis on Fortune Metropolis)
        fm_pod = Polygon([(114.1820, 22.3010), (114.1840, 22.3010), (114.1840, 22.3030), (114.1820, 22.3030)])
        hpm_tow = Polygon([(114.1825, 22.3015), (114.1832, 22.3015), (114.1832, 22.3022), (114.1825, 22.3022)])
        # 5. High-altitude skybridge spanning between towers (Manulife Financial Centre)
        mfc_pod = Polygon([(114.2210, 22.3110), (114.2230, 22.3110), (114.2230, 22.3130), (114.2210, 22.3130)])
        mfc_br = Polygon([(114.2215, 22.3115), (114.2222, 22.3115), (114.2222, 22.3122), (114.2215, 22.3122)])

        gdf = gpd.GeoDataFrame(
            {
                "footprintId": ["p", "t", "bl_p", "bl_up", "bl_dn", "mb_p", "mb_t", "fm_p", "hpm_t", "mfc_p", "mfc_b"],
                "blockType": ["Podium", "Tower", "Podium", "Tower", "Tower", "Podium", "Tower", "Podium", "Tower", "Podium", "Tower"],
                "baseElevation": [4.0, 35.6, 196.0, 238.1, 207.9, 55.2, 75.0, 3.8, 37.1, 3.9, 77.7],
                "roofElevation": [35.6, 59.3, 238.1, 249.6, 230.4, 91.4, 88.0, 21.7, 65.0, 19.3, 100.0],
                "heightMeters": [31.6, 23.7, 42.1, 11.5, 22.5, 36.2, 13.0, 17.9, 27.9, 15.4, 22.3],
                "storeys": pd.array([None, 14, None, 3, 3, 2, 3, None, 9, 4, 20], dtype="Int64"),
            },
            geometry=[pod, tow, bl_pod, bl_up, bl_dn, mb_pod, mb_tow, fm_pod, hpm_tow, mfc_pod, mfc_br],
            crs=CRS_WGS84,
        )
        eb, et, sloped = compute_extrusion_geometry(gdf)
        # Flat-ground Regent stacked; Harbour Plaza Metropolis anchored flush at 17.9m; Manulife skybridge floats at 73.8m
        assert eb == {"t": 31.6, "hpm_t": 17.9, "mfc_b": 73.8}
        # Only multi-tier podium tower emits et = official roof above street (65.0 - 3.8 = 61.2m)
        assert et == {"hpm_t": 61.2}
        assert sloped == {"bl_p", "mb_p"}  # Sloped podiums flagged for 0 m flat render; flat-ground podium untouched
        assert compute_extrusion_bases(gdf) == {"t": 31.6, "hpm_t": 17.9, "mfc_b": 73.8}

        # Government & hospital classifications + exclusions
        assert classify_unmatched_footprint("Tower", "HONG KONG SPACE MUSEUM", "香港太空館", "unmatched") == "gov"
        assert classify_unmatched_footprint("Podium", "Hong Kong Museum Of Art", "香港藝術館", "unmatched") == "gov"
        assert classify_unmatched_footprint("Tower", "East Kowloon Cultural Centre", "東九文化中心", "unmatched") == "gov"
        assert classify_unmatched_footprint("Tower", "Home Affairs Department Fu Shin Community Hall", "民政事務總署富善社區會堂", "unmatched") == "gov"
        assert classify_unmatched_footprint("Tower", "Queen Mary Hospital", "瑪麗醫院", "unmatched") == "hosp"
        assert classify_unmatched_footprint("Podium", "K11 Musea", "K11人文購物藝術館", "ambiguous") == "amb"
        assert classify_unmatched_footprint("Open-sided Structure", None, None, "unmatched") == "struct"
        assert classify_unmatched_footprint("Tower", "Some Private Mansion", "某私人大廈", "unmatched") == "named"
        assert classify_unmatched_footprint("Tower", None, None, "unmatched") is None
        # Private/university exclusions must NOT be tagged gov
        assert classify_unmatched_footprint("Tower", "Chong Yuet Ming Cultural Centre", "莊月明文化中心", "unmatched") == "named"
        assert classify_unmatched_footprint("Tower", "The Hong Kong Racing Museum", "香港賽馬博物館", "unmatched") == "named"
        assert classify_unmatched_footprint("Tower", "MADAM KWOK CHUNG BO FUN SPORTS & CULTURAL CENTRE", "郭鐘寶芬女士康體文娛中心", "unmatched") == "named"
        assert classify_unmatched_footprint("Tower", "Discovery Bay Fire Station", "愉景灣消防局", "unmatched") == "named"


class TestCsdiRateLimitingAndCacheKey:
    def test_build_landsd_cache_key(self) -> None:
        from pipeline.check_updates import build_landsd_cache_key

        assert build_landsd_cache_key({"buildings": {"landsdFootprints": {"featureCount": 341716, "maxDateStamp": 1797292800000}}}) == "341716-1797292800000"
        assert build_landsd_cache_key({"buildings": {"landsdFootprints": None}}) == "unknown"
        assert build_landsd_cache_key({"buildings": {"landsdFootprints": {"featureCount": 341716}}}) == "unknown"
        assert build_landsd_cache_key({}) == "unknown"

    def test_rate_controller_pacing_and_shared_cooldown(self, monkeypatch) -> None:
        from pipeline import download_footprints as df_mod

        fake_now = [100.0]
        sleeps: list[float] = []

        def fake_monotonic() -> float:
            return fake_now[0]

        def fake_sleep(secs: float) -> None:
            sleeps.append(secs)
            fake_now[0] += secs

        monkeypatch.setattr(df_mod.time, "monotonic", fake_monotonic)
        monkeypatch.setattr(df_mod.time, "sleep", fake_sleep)

        rc = df_mod._RateController(min_interval_s=0.85)
        rc.wait_turn()
        assert fake_now[0] == 100.0
        assert sleeps == []

        rc.wait_turn()
        assert round(fake_now[0], 2) == 100.85
        assert len(sleeps) == 1 and round(sleeps[0], 2) == 0.85

        rc.trigger_cooldown(12.0)
        rc.wait_turn()
        # Cooldown enforced in <= 5.0s increments until target reached
        assert max(sleeps) <= 5.0
        assert round(fake_now[0], 2) == 112.85

    def test_fetch_rest_chunk_retries_after_403_with_retry_after(self, monkeypatch) -> None:
        import requests
        from pipeline import download_footprints as df_mod

        calls = {"n": 0}
        cooldowns: list[float] = []

        class _FakeResp:
            def __init__(self, status_code: int, payload: dict, headers: dict | None = None) -> None:
                self.status_code = status_code
                self._payload = payload
                self.headers = headers or {}

            def raise_for_status(self) -> None:
                if self.status_code >= 400:
                    raise requests.HTTPError(f"{self.status_code} Client Error", response=self)

            def json(self) -> dict:
                return self._payload

        class _FakeSession:
            def get(self, url, params=None, headers=None, timeout=None):
                calls["n"] += 1
                if calls["n"] == 1:
                    return _FakeResp(403, {}, headers={"Retry-After": "65"})
                return _FakeResp(200, {"type": "FeatureCollection", "features": [{"properties": {"OBJECTID": 285001}}]})

        class _FakeRC:
            def wait_turn(self) -> None:
                return None

            def trigger_cooldown(self, seconds: float) -> None:
                cooldowns.append(seconds)

        monkeypatch.setattr(df_mod.time, "sleep", lambda _s: None)
        monkeypatch.setattr(df_mod.random, "uniform", lambda _a, _b: 1.0)

        feats = df_mod._fetch_rest_chunk(
            285001, 288000, retries=3, session=_FakeSession(), rate_controller=_FakeRC()
        )
        assert len(feats) == 1
        assert calls["n"] == 2
        assert cooldowns == [65.0]


class TestSeoPageGeneration:
    def test_seo_helpers_slugify_bom_and_districts(self) -> None:
        from pipeline.generate_seo_pages import (
            clean_text,
            normalize_district_en,
            slugify,
            split_blocks,
        )

        assert slugify("Central & Western") == "central-and-western"
        assert slugify("Taikoo Shing (Phase 1)") == "taikoo-shing-phase-1"
        assert clean_text("\ufeff4,200") == "4,200"
        assert split_blocks("Block A<br>Block B<br/>Block C") == ["Block A", "Block B", "Block C"]
        assert split_blocks("\ufeff德瑜樓\n德璋樓\n") == ["德瑜樓", "德璋樓"]
        assert normalize_district_en("Central and Western District") == "Central & Western"
        assert normalize_district_en("中西區") == "Central & Western"
        assert normalize_district_en("Kwun Tong") == "Kwun Tong"
        assert normalize_district_en("", fallback_address="將軍澳康城路1號") == "Sai Kung"

    def test_generate_seo_pages_end_to_end(self, tmp_path: Path) -> None:
        import re
        import xml.etree.ElementTree as ET
        from pipeline.generate_seo_pages import generate_seo_pages

        records_df = pd.DataFrame(
            [
                {
                    "id": "1001",
                    "nameEn": "TAIKOO SHING PO ON MANSION",
                    "nameZh": "太古城寶安閣",
                    "addressEn": "1 TAIKOO SHING RD",
                    "addressZh": "太古城道1號",
                    "districtEn": "Eastern",
                    "permitYear": 1979,
                    "permitDate": "1979-06-15",
                    "permitNumber": "HK123/79",
                    "buildingType": "Tower",
                    "usageEn": "Residential/Composite",
                    "heightMeters": 82.4,
                    "storeys": 28,
                    "latitude": 22.2860,
                    "longitude": 114.2175,
                    "formerNamesJson": None,
                },
                *[
                    {
                        "id": f"200{i}",
                        "nameEn": f"HARBOUR VIEW GARDENS TOWER {i}",
                        "nameZh": f"海景花園第{i}座",
                        "addressEn": f"{i} HARBOUR RD",
                        "addressZh": f"海景道{i}號",
                        "districtEn": "Kwun Tong",
                        "permitYear": 1995 + i,
                        "permitDate": f"{1995 + i}-03-01",
                        "permitNumber": f"NK{i}/95",
                        "buildingType": "Tower",
                        "usageEn": "Residential/Composite",
                        "heightMeters": 75.0 + i,
                        "storeys": 26,
                        "latitude": 22.3100 + i * 0.0001,
                        "longitude": 114.2250,
                        "formerNamesJson": None,
                    }
                    for i in range(1, 5)
                ],
            ]
        )

        stats = {
            "minYear": 1947,
            "maxYear": 2025,
            "totalRecords": 5,
            "datedRecords": 5,
            "medianYearAtLatest": 1996,
            "coverage3D": {"polygonCount": 341639},
            "matchingSummary": {"matchRateInBboxPct": 96.6},
            "byDistrict": [
                {"districtEn": "Eastern", "districtZh": "東區", "total": 1, "dated": 1, "medianYear": 1979, "centerLat": 22.286, "centerLng": 114.217},
                {"districtEn": "Kwun Tong", "districtZh": "觀塘區", "total": 4, "dated": 4, "medianYear": 1997, "centerLat": 22.310, "centerLng": 114.225},
            ],
        }
        market_stats = {
            "latestMonth": "2026-10",
            "latest": {
                "month": "2026-10",
                "domestic": {
                    "Hong Kong": {"A": {"pricePsf": 13459, "rentPsf": 49.7, "yieldPct": 3.6, "yoyPct": 9.9}},
                    "Kowloon": {"A": {"pricePsf": 11948, "rentPsf": 45.0, "yieldPct": 3.6, "yoyPct": 8.4}},
                    "New Territories": {"A": {"pricePsf": 10200, "rentPsf": 38.0, "yieldPct": 3.5, "yoyPct": 6.1}},
                },
            },
            "tpsEstates": [
                {
                    "nameEn": "CHEUNG ON ESTATE",
                    "nameZh": "長安邨",
                    "totalDeals": 6768,
                    "recentDeals12m": 31,
                    "latestDate": "2026-12-16",
                    "medianPsfRecent": 1552,
                    "medianPriceRecent": 523800,
                    "avgDiscountPct": 52.7,
                }
            ],
        }
        catalogs = {
            "ha_prh": [
                {
                    "Estate Name": {"en": "Cheung On Estate", "zh-Hant": "長安邨"},
                    "District Name": {"en": "Kwai Tsing", "zh-Hant": "葵青區"},
                    "Estate Map Latitude": "22.3599",
                    "Estate Map Longitude": "114.1043",
                    "Type of Estate": {"en": "Tenants Purchase Scheme", "zh-Hant": "租者置其屋計劃"},
                    "Year of Intake": "1988",
                    "No. of Blocks": "10",
                    "Name of Block(s)": {"en": "On Ching House<br>On Hoi House", "zh-Hant": "安清樓\n安海樓"},
                    "No. of Rental Flats": "\ufeff1,200",
                    "Flat Size (m2)": {"en": "15.1 - 50.2", "zh-Hant": "15.1 - 50.2"},
                }
            ],
            "ha_hos": [
                {
                    "Estate Name": {"en": 'Tak Long & "Phase 1" <script>x</script>', "zh-Hant": "德朗苑"},
                    "District Name": {"en": "Kowloon City", "zh-Hant": "九龍城區"},
                    "Estate Map Latitude": "22.3330",
                    "Estate Map Longitude": "114.2050",
                    "Sold Under": {"en": "HOS", "zh-Hant": "居屋"},
                    "Year of Completion": "2015",
                    "No. of Blocks": "2",
                    "Name of Block(s)": {"en": "Block A<br>Block B", "zh-Hant": "A座\nB座"},
                    "No. of Flats": "800",
                }
            ],
            "hkhs": {"rental": [], "ffs": [], "sandwich": [], "ssf": []},
            "cci": [
                {
                    "c_estate": "太古城",
                    "e_estate": "Taikoo Shing",
                    "pc_addr": "太古城道1號",
                    "pe_addr": "1 Taikoo Shing Rd",
                    "min_opdate": "1976-12-01",
                    "max_opdate": "1987-06-01",
                    "blgcount": "61",
                    "pc_dev": "太古地產",
                    "pe_dev": "Swire Properties",
                }
            ],
        }

        summary = generate_seo_pages(
            records_df=records_df,
            stats=stats,
            market_stats=market_stats,
            catalogs=catalogs,
            output_dir=tmp_path,
        )

        assert summary["districts"] == 18
        assert summary["privateEstates"] == 2  # Taikoo Shing (CCI) + Harbour View Gardens (BD auto)
        assert summary["publicHousing"] == 2
        assert summary["sitemapUrls"] == 2 + 18 + 2 + 2

        # Verify sitemap.xml parses cleanly
        sm_root = ET.fromstring((tmp_path / "sitemap.xml").read_text(encoding="utf-8"))
        locs = [el.text for el in sm_root.findall(".//{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
        assert "https://hkbtl.kcth.dev/estates/taikoo-shing.html" in locs
        assert "https://hkbtl.kcth.dev/public-housing/cheung-on-estate.html" in locs
        assert "https://hkbtl.kcth.dev/districts/central-and-western.html" in locs

        # Verify JSON-LD parses cleanly and HTML escaping worked
        taikoo_html = (tmp_path / "estates" / "taikoo-shing.html").read_text(encoding="utf-8")
        assert "太古城" in taikoo_html and "Swire Properties" in taikoo_html and "HK123/79" in taikoo_html
        ld_match = re.search(r'<script type="application/ld\+json">(.*?)</script>', taikoo_html, re.S)
        assert ld_match is not None
        ld_obj = json.loads(ld_match.group(1))
        assert ld_obj["@context"] == "https://schema.org"

        # Verify TPS data joined on PRH estate, BOM stripped, dict unwrapped, blocks split into 2 tags, favicon present
        prh_html = (tmp_path / "public-housing" / "cheung-on-estate.html").read_text(encoding="utf-8")
        assert "\ufeff" not in prh_html
        assert "{'en':" not in prh_html
        assert "15.1 - 50.2" in prh_html
        assert "HK$1,552" in prh_html
        assert "Residential Blocks · 座別列表 (2)" in prh_html
        assert "On Ching House · 安清樓" in prh_html
        assert "On Hoi House · 安海樓" in prh_html
        assert "class='badge badge-tps'" not in prh_html
        assert 'href="/favicon.ico"' in prh_html
        assert 'href="/apple-touch-icon.png"' in prh_html

        # Verify HTML tags stripped and special characters (& / ") escaped in HTML
        hos_html = (tmp_path / "public-housing" / "tak-long-and-phase-1-x.html").read_text(encoding="utf-8")
        assert "<script>x</script>" not in hos_html
        assert "Tak Long &amp; &quot;Phase 1&quot; x" in hos_html

        # Verify llms.txt & directory.html
        llms_text = (tmp_path / "llms.txt").read_text(encoding="utf-8")
        assert "# Hong Kong Building Timeline" in llms_text
        assert "https://hkbtl.kcth.dev/estates/taikoo-shing.html" in llms_text
        dir_html = (tmp_path / "directory.html").read_text(encoding="utf-8")
        assert "/estates/taikoo-shing.html" in dir_html
        assert "/public-housing/cheung-on-estate.html" in dir_html





