"""Export compact static GeoJSON, PMTiles 3D vector tiles, detail lookup, search index, and metadata."""

from __future__ import annotations

import json
import re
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
    CRS_HK1980,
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

# Explicit government building / department patterns (exempt from BD OPs under Cap. 123 s.41)
_GOV_STRONG_EN_RE = re.compile(
    r"(?:"
    r"\b(?:Hong\s+Kong|East\s+Kowloon|West\s+Kowloon|Kowloon|Tsuen\s+Wan|Sha\s+Tin|Shatin|"
    r"Tuen\s+Mun|Yuen\s+Long|Tai\s+Po|North\s+District|Kwai\s+Tsing|Sai\s+Kung|Ko\s+Shan|"
    r"Ngau\s+Chi\s+Wan|Sheung\s+Wan)\s+(?:Cultural\s+Centre|Civic\s+Centre|Town\s+Hall)\b"
    r"|\b(?:Hong\s+Kong\s+)?(?:Space\s+Museum|Museum\s+of\s+Art|Museum\s+of\s+History|Science\s+Museum|"
    r"Heritage\s+Museum|Museum\s+of\s+Coastal\s+Defence|Railway\s+Museum|Film\s+Archive|"
    r"Dr\s+Sun\s+Yat-sen\s+Museum|Flagstaff\s+House\s+Museum\s+of\s+Tea\s+Ware|"
    r"Central\s+Library|City\s+Hall|Hong\s+Kong\s+Observatory)\b"
    r"|\b(?:Central\s+)?Government\s+(?:Offices?|Complex|Dockyard|Depot|Quarters|House|"
    r"Warehouse|Records|Flying\s+Service|Laboratory|Logistics|Pier)\b"
    r"|\b(?:Legislative\s+Council|Chief\s+Executive'?s\s+Office|Department\s+of\s+Justice|"
    r"Justice\s+Place|Judiciary)\b"
    r"|\b(?:Court\s+of\s+Final\s+Appeal|High\s+Court|District\s+Court|Magistrates'?\s+Courts?|"
    r"Law\s+Courts?\s+Building|Labour\s+Tribunal|Lands\s+Tribunal|Small\s+Claims\s+Tribunal)\b"
    r"|\b(?:Police\s+(?:Station|Headquarters|Post|College|Married\s+Quarters|Operational\s+Base|"
    r"Tactical\s+Unit)|Marine\s+Police)\b"
    r"|\b(?:Fire\s+(?:Station|Services\s+(?:Department|Headquarters|Ambulance|Quarters|Married\s+Quarters))|"
    r"Ambulance\s+Depot)\b"
    r"|\b(?:Immigration\s+Tower|Customs\s+Headquarters|Revenue\s+Tower|Inland\s+Revenue\s+Centre|"
    r"Trade\s+and\s+Industry\s+Tower|Wanchai\s+Tower)\b"
    r"|\b(?:Correctional\s+(?:Institution|Centre)|Prison|Detention\s+Centre|Reception\s+Centre)\b"
    r"|\b(?:Municipal\s+Services\s+Building|Public\s+Library|Community\s+Hall|Community\s+Complex|"
    r"District\s+Community\s+Centre)\b"
    r"|\b(?:Public\s+(?:Market|Swimming\s+Pool|Toilet|Mortuary|Cargo\s+Working\s+Area)|"
    r"Cooked\s+Food\s+(?:Market|Centre)|Wholesale\s+Food\s+Market|Slaughterhouse)\b"
    r"|\b(?:Sports\s+Ground|Sports\s+Centre|Velodrome|Hong\s+Kong\s+Stadium|Hong\s+Kong\s+Coliseum|"
    r"Queen\s+Elizabeth\s+Stadium)\b"
    r"|\b(?:General\s+Post\s+Office|Central\s+Mail\s+Centre|Air\s+Mail\s+Centre|Post\s+Office|Hongkong\s+Post)\b"
    r"|\b(?:Water\s+Treatment\s+Works|Sewage\s+Treatment\s+Works|Sewage\s+Screening|Pumping\s+Station|"
    r"Refuse\s+(?:Collection\s+Point|Transfer\s+Station)|Crematorium|Columbarium)\b"
    r"|\b(?:Boundary\s+Control\s+Point|Control\s+Point|Passenger\s+Clearance\s+Building)\b"
    r"|\b(?:Departmental\s+Quarters|Disciplined\s+Services\s+Quarters|Customs\s+Staff\s+Quarters)\b"
    r"|\b(?:Food\s+and\s+Environmental\s+Hygiene|Leisure\s+and\s+Cultural\s+Services|"
    r"Drainage\s+Services|Water\s+Supplies|Architectural\s+Services|Highways\s+Department|"
    r"Electrical\s+and\s+Mechanical\s+Services|Civil\s+Engineering|Transport\s+Department|"
    r"Social\s+Welfare\s+Department|Home\s+Affairs\s+Department|Department\s+of\s+Health)\b"
    r")",
    re.I,
)
_GOV_STRONG_ZH_RE = re.compile(
    r"(?:政府合署|政府總部|政府大樓|政府船塢|政府宿舍|政府飛行服務隊|政府化驗所|政府物流|政府碼頭|"
    r"立法會綜合大樓|禮賓府|律政中心|終審法院|高等法院|區域法院|裁判法院|法院大樓|"
    r"警署|警察總部|警察學院|水警|消防局|消防處|救護站|"
    r"入境事務大樓|海關總部|稅務大樓|稅務中心|工業貿易大樓|"
    r"懲教所|懲教院所|監獄|羈留中心|壁屋|赤柱監獄|荔枝角收押所|"
    r"市政大廈|公共圖書館|大會堂|(?:牛池灣|上環|大埔|西灣河|香港)文娛中心|香港文化中心|東九文化中心|社區會堂|社區綜合大樓|"
    r"香港太空館|香港藝術館|香港歷史博物館|香港科學館|香港文化博物館|香港海防博物館|"
    r"香港鐵路博物館|香港電影資料館|孫中山紀念館|茶具文物館|"
    r"公眾街市|政府街市|熟食市場|熟食中心|批發市場|屠房|"
    r"公眾游泳池|香港體育館|伊利沙伯體育館|香港大球場|單車館|運動場|體育館|"
    r"郵政總局|中央郵件中心|空郵中心|郵政局|"
    r"濾水廠|污水處理廠|抽水站|泵房|垃圾收集站|垃圾站|廢物轉運站|公廁|火葬場|靈灰安置所|公眾殮房|"
    r"管制站|旅檢大樓|香港天文台|紀律部隊宿舍|部門宿舍|警察宿舍|消防宿舍|"
    r"康樂及文化事務署|食物環境衞生署|渠務署|水務署|路政署|機電工程署|"
    r"土木工程拓展署|建築署|海事處|民航處|民政事務總署|社會福利署)"
)
_GOV_EXPLICIT_DEPT_EN_RE = re.compile(
    r"\b(?:Home\s+Affairs\s+Department|Police|Fire\s+Station|Post\s+Office|Public\s+Library|"
    r"Government\s+Offices?|Refuse\s+Collection|Public\s+Toilet|Pumping\s+Station|"
    r"Community\s+Hall|Sports\s+Centre|Municipal\s+Services)\b",
    re.I,
)
_GOV_EXPLICIT_DEPT_ZH_RE = re.compile(
    r"(?:民政事務總署|警署|消防局|郵政局|公共圖書館|政府合署|垃圾收集站|垃圾站|公廁|抽水站|社區會堂|體育館|市政大廈)"
)
_GOV_EXCL_EN_RE = re.compile(
    r"\b(?:University|College|School|Jockey\s+Club|Buddhist|Catholic|Christian|Baptist|"
    r"YMCA|YWCA|Club|Hotel|Plaza|Mall|Mansion|Garden|Racing\s+Museum|Maritime\s+Museum|"
    r"Discovery\s+Bay|Science\s+Museum\s+Rd)\b",
    re.I,
)
_GOV_EXCL_ZH_RE = re.compile(
    r"(?:大學|書院|中學|小學|學校|賽馬會|佛教|基督教|天主教|酒店|商場|廣場|花園|苑|愉景灣)"
)
_HOSP_EN_RE = re.compile(
    r"(?:\b(?:Queen\s+Mary|Queen\s+Elizabeth|Prince\s+of\s+Wales|Pamela\s+Youde|Tuen\s+Mun|"
    r"Princess\s+Margaret|United\s+Christian|Kwong\s+Wah|Caritas\s+Medical|Alice\s+Ho\s+Miu\s+Ling|"
    r"North\s+District|Pok\s+Oi|Tin\s+Shui\s+Wai|Tseung\s+Kwan\s+O|Yan\s+Chai|Ruttonjee|"
    r"Tang\s+Shiu\s+Kin|Tung\s+Wah|Grantham|MacLehose|Duchess\s+of\s+Kent|Kowloon|"
    r"Castle\s+Peak|Siu\s+Lam|Tai\s+Po|Shatin|Cheshire|Bradbury|North\s+Lantau|"
    r"Hong\s+Kong\s+Children'?s|Hong\s+Kong\s+Eye)\s+Hospital\b"
    r"|\b(?:General\s+Out-?patient\s+Clinic|Maternal\s+and\s+Child\s+Health|"
    r"Specialist\s+Out-?patient|Student\s+Health\s+Service|Health\s+Centre|Public\s+Clinic|Polyclinic)\b)",
    re.I,
)
_HOSP_ZH_RE = re.compile(
    r"(?:瑪麗醫院|伊利沙伯醫院|威爾斯親王醫院|東區尤德夫人那打素醫院|屯門醫院|瑪嘉烈醫院|"
    r"基督教聯合醫院|廣華醫院|明愛醫院|雅麗氏何妙齡那打素醫院|北區醫院|博愛醫院|天水圍醫院|"
    r"將軍澳醫院|仁濟醫院|律敦治醫院|鄧肇堅醫院|東華醫院|葛量洪醫院|大口環根德公爵夫人兒童醫院|"
    r"九龍醫院|青山醫院|小欖醫院|大埔醫院|沙田醫院|北大嶼山醫院|香港兒童醫院|香港眼科醫院|"
    r"普通科門診|母嬰健康院|專科門診|健康院|診療所)"
)


def compute_extrusion_geometry(
    footprints_gdf: gpd.GeoDataFrame,
) -> tuple[dict[str, float], dict[str, float], set[str]]:
    """Compute stacked 3D extrusion geometry (eb, et) and detect sloped hillside podiums (sp).

    On steep hillsides (e.g. Black's Link, The Peak, Mid-Levels, Tai Po villa slopes),
    LandsD Podium polygons span from the downhill toe (`baseElevation`) to the uphill
    terrace (`roofElevation`), so `roofElevation - baseElevation` reflects terrain drop
    rather than true vertical building thickness. On a flat map without 3D terrain,
    extruding those podiums at full `heightMeters` and stacking houses on top creates
    unrealistic cliff-like platforms and buries downhill houses.

    Rather than inventing assumed heights, sloped hillside podiums are flagged (`sp: 1`)
    so the renderer draws them flat (0 m) while preserving raw LandsD `h`/`be`/`re`
    in the detail panel.

    Returns:
      - eb_map: {footprintId: eb_meters} extrusion base above the podium's ground plane
      - et_map: {footprintId: et_meters} official roof height above podium ground
        (`tower.roofElevation - podium.baseElevation`) for multi-tier podium towers
        whose base is anchored flush onto the visible lower podium roof when LandsD
        omits an intermediate podium tier (`0.5 < u_be - l_re <= 35.0 m`)
      - sloped_podiums: set of footprintIds for sloped/stepped hillside podiums
    """
    needed = {"footprintId", "blockType", "baseElevation", "roofElevation", "heightMeters", "geometry"}
    if not needed.issubset(footprints_gdf.columns) or len(footprints_gdf) == 0:
        return {}, {}, set()

    valid_mask = (
        footprints_gdf["baseElevation"].notna()
        & footprints_gdf["roofElevation"].notna()
        & (footprints_gdf["heightMeters"].fillna(0) > 0)
    )
    cols = ["footprintId", "blockType", "baseElevation", "roofElevation", "heightMeters", "geometry"]
    if "storeys" in footprints_gdf.columns:
        cols.append("storeys")
    fv = footprints_gdf[valid_mask][cols].copy()
    if len(fv) == 0:
        return {}, {}, set()

    podiums = fv[fv["blockType"] == "Podium"]
    if len(podiums) == 0:
        return {}, {}, set()

    fv_proj = fv.to_crs(CRS_HK1980)
    podiums_p = fv_proj[fv_proj["blockType"] == "Podium"]
    non_podiums_p = fv_proj[fv_proj["blockType"] != "Podium"]

    geom_by_fid = dict(zip(fv_proj["footprintId"].astype(str).tolist(), fv_proj.geometry.tolist()))

    # Collect intersecting upper blocks per podium (overlap >= 35% of upper block area)
    valid_pairs: list[tuple[str, str, float, float, float, float, float]] = []
    pod_upper: dict[str, dict[str, list[float]]] = {}

    if len(non_podiums_p) > 0:
        jp = gpd.sjoin(
            non_podiums_p[["footprintId", "baseElevation", "roofElevation", "heightMeters", "geometry"]],
            podiums_p[["footprintId", "baseElevation", "roofElevation", "geometry"]],
            how="inner",
            predicate="intersects",
            lsuffix="u",
            rsuffix="l",
        )
        for u_fid, l_fid, u_be, u_re, u_h, l_be, l_re in zip(
            jp["footprintId_u"].astype(str).tolist(),
            jp["footprintId_l"].astype(str).tolist(),
            jp["baseElevation_u"].tolist(),
            jp["roofElevation_u"].tolist(),
            jp["heightMeters"].tolist(),
            jp["baseElevation_l"].tolist(),
            jp["roofElevation_l"].tolist(),
        ):
            ug = geom_by_fid.get(u_fid)
            lg = geom_by_fid.get(l_fid)
            if ug is None or lg is None or ug.area <= 0:
                continue
            if ug.intersection(lg).area / ug.area < 0.35:
                continue
            u_be_f, u_re_f, u_h_f = float(u_be), float(u_re), float(u_h)
            l_be_f, l_re_f = float(l_be), float(l_re)
            valid_pairs.append((u_fid, l_fid, u_be_f, u_re_f, u_h_f, l_be_f, l_re_f))
            acc = pod_upper.setdefault(l_fid, {"t_be": [], "t_re": [], "t_h": []})
            acc["t_be"].append(u_be_f)
            acc["t_re"].append(u_re_f)
            acc["t_h"].append(u_h_f)

    # Identify sloped / stepped hillside podiums to render flat (0 m, zero assumed height)
    has_storeys = "storeys" in podiums_p.columns
    sloped_podiums: set[str] = set()

    for row in podiums_p.itertuples():
        pfid = str(row.footprintId)
        p_be = float(row.baseElevation)
        p_re = float(row.roofElevation)
        p_h = float(row.heightMeters)
        st_raw = getattr(row, "storeys", None) if has_storeys else None
        st: int | None = int(st_raw) if (st_raw is not None and pd.notna(st_raw) and int(st_raw) > 0) else None

        acc = pod_upper.get(pfid)
        if acc:
            n_t = len(acc["t_h"])
            max_th = max(acc["t_h"])
            min_tbe = min(acc["t_be"])
            max_tbe = max(acc["t_be"])
            below_roof = p_re - min_tbe
            spread = max_tbe - min_tbe
            buried = any(re < p_re - 1.0 for re in acc["t_re"])
        else:
            n_t = 0
            max_th = 0.0
            below_roof = 0.0
            spread = 0.0
            buried = False

        # Rule A: Elevated hillside podium with no recorded storeys (retaining wall / stepped terrace)
        is_hillside_terrace = (
            st is None
            and p_be >= 35.0
            and p_h >= 8.0
            and (max_th < 35.0 or buried or spread >= 6.0 or below_roof >= 4.0)
        )
        # Rule B: Coastal/foothill multi-villa sloped resort deck (e.g. The Beverly Hills)
        is_villa_slope_deck = (
            st is None
            and p_h >= 12.0
            and n_t >= 2
            and max_th < 25.0
            and (buried or spread >= 8.0)
        )
        # Rule C: Physically impossible metres-per-storey on sloped/buried podium
        is_impossible_storey_height = (
            st is not None
            and p_h > st * 7.5 + 8.0
            and (p_be >= 30.0 or buried or spread >= 10.0)
        )

        if is_hillside_terrace or is_villa_slope_deck or is_impossible_storey_height:
            sloped_podiums.add(pfid)

    # Compute stacked extrusion geometry ONLY for upper blocks on genuine flat-ground podiums.
    # For multi-tier podiums where LandsD omits an intermediate podium deck (0.5 < gap <= 35 m,
    # e.g. Fortune Metropolis, Elements, Tseung Kwan O Depot), anchor `eb` flush to the visible
    # lower podium roof (`l_re_max - l_be_min`) and export exact official `et = u_re - l_be_min`
    # so the tower never floats in mid-air and still reaches its true official roof elevation.
    # For true high-altitude skybridges (`gap > 35 m`, e.g. Chatham Gate, Manulife Financial Centre),
    # preserve `eb = u_be - l_be_min` so they render as floating linking spans.
    eb_min_lower: dict[str, float] = {}
    eb_max_roof: dict[str, float] = {}
    upper_base_map: dict[str, float] = {}
    upper_roof_map: dict[str, float] = {}

    for u_fid, l_fid, u_be_f, u_re_f, _u_h_f, l_be_f, l_re_f in valid_pairs:
        if l_fid in sloped_podiums:
            continue
        if u_be_f <= l_be_f + 0.5:
            continue
        # Never stack an upper block whose roof is lower than the podium roof
        if u_re_f < l_re_f - 1.0:
            continue
        upper_base_map[u_fid] = u_be_f
        upper_roof_map[u_fid] = u_re_f
        prev_be = eb_min_lower.get(u_fid)
        if prev_be is None or l_be_f < prev_be:
            eb_min_lower[u_fid] = l_be_f
        prev_re = eb_max_roof.get(u_fid)
        if prev_re is None or l_re_f > prev_re:
            eb_max_roof[u_fid] = l_re_f

    eb_map: dict[str, float] = {}
    et_map: dict[str, float] = {}
    skybridge_count = 0
    for u_fid, l_be_min in eb_min_lower.items():
        u_be_f = upper_base_map[u_fid]
        u_re_f = upper_roof_map[u_fid]
        l_re_max = eb_max_roof[u_fid]
        gap = u_be_f - l_re_max
        if 0.5 < gap <= 35.0:
            # Multi-tier podium with omitted intermediate deck: sit flush on visible podium roof,
            # extrude to exact official roof height above street (u_re - l_be_min).
            eb = round(max(0.0, l_re_max - l_be_min), 1)
            et = round(u_re_f - l_be_min, 1)
            if eb > 0:
                eb_map[u_fid] = eb
            if et > eb:
                et_map[u_fid] = et
        else:
            eb = round(u_be_f - l_be_min, 1)
            if eb > 0:
                eb_map[u_fid] = eb
                if gap > 35.0:
                    skybridge_count += 1
    print(
        f"[export] stacked 3D extrusion bases computed: {len(eb_map):,} upper footprints "
        f"(incl. {len(et_map):,} multi-tier podium anchors, {skybridge_count:,} skybridges) | "
        f"sloped hillside podiums rendered flat (0 m): {len(sloped_podiums):,}"
    )
    return eb_map, et_map, sloped_podiums


def compute_extrusion_bases(footprints_gdf: gpd.GeoDataFrame) -> dict[str, float]:
    """Backwards-compatible helper returning only stacked extrusion bases (eb)."""
    eb_map, _, _ = compute_extrusion_geometry(footprints_gdf)
    return eb_map


def classify_unmatched_footprint(
    block_type: str | None,
    name_en: str | None,
    name_zh: str | None,
    match_method: str | None,
) -> str | None:
    """Classify an unmatched LandsD footprint for contextual notes in the UI."""
    if match_method == "ambiguous":
        return "amb"
    en = name_en or ""
    zh = name_zh or ""
    has_name = bool(en.strip() or zh.strip())

    if has_name:
        gov_hit = bool(_GOV_STRONG_EN_RE.search(en) or _GOV_STRONG_ZH_RE.search(zh))
        gov_excl = bool(_GOV_EXCL_EN_RE.search(en) or _GOV_EXCL_ZH_RE.search(zh))
        explicit_dept = bool(_GOV_EXPLICIT_DEPT_EN_RE.search(en) or _GOV_EXPLICIT_DEPT_ZH_RE.search(zh))
        estate_only = bool(re.search(r"\bEstate\b", en, re.I) or "邨" in zh)
        if gov_hit and not gov_excl and (not estate_only or explicit_dept):
            return "gov"
        if _HOSP_EN_RE.search(en) or _HOSP_ZH_RE.search(zh):
            return "hosp"

    if block_type in ("Open-sided Structure", "Temporary Structure"):
        return "struct"
    if has_name:
        return "named"
    return None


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
        amb_years_col = (
            footprints_gdf["ambiguousYears"].tolist()
            if "ambiguousYears" in footprints_gdf.columns
            else [None] * len(footprints_gdf)
        )
        eb_map, et_map, sloped_podiums = compute_extrusion_geometry(footprints_gdf)
        special_methods = {
            "swapped-type-containment",
            "podium-tower-reroute",
            "name-verified-proximity",
            "podium-inherited",
            "tower-linked-podium",
        }

        nr_counts: dict[str, int] = {}
        with ndjson_path.open("w", encoding="utf-8") as fh:
            for idx, geom_s in enumerate(simplified_geoms):
                if geom_s is None or geom_s.is_empty:
                    continue
                gmap = mapping(geom_s)
                gmap["coordinates"] = _round_coords(gmap["coordinates"], precision=6)
                usage = _opt_str(usages[idx])
                method_val = _opt_str(methods[idx])
                rec_id_val = _opt_str(ids[idx])
                yr_val = _opt_int(years[idx])
                bt_val = _opt_str(btypes[idx])
                ne_val = _opt_str(names_en[idx])
                nt_val = _opt_str(names_zh[idx])
                nr_val: str | None = None
                if rec_id_val is None and yr_val is None:
                    nr_val = classify_unmatched_footprint(bt_val, ne_val, nt_val, method_val)
                    if nr_val:
                        nr_counts[nr_val] = nr_counts.get(nr_val, 0) + 1
                ay_val = _opt_str(amb_years_col[idx]) if method_val == "ambiguous" else None
                raw_props: dict[str, Any] = {
                    "fid": fids[idx],
                    "id": rec_id_val,
                    "y": yr_val,
                    "h": _opt_float(heights[idx], 1),
                    "sp": 1 if fids[idx] in sloped_podiums else None,
                    "eb": eb_map.get(fids[idx]),
                    "et": et_map.get(fids[idx]),
                    "be": _opt_float(bases[idx], 1),
                    "re": _opt_float(roofs[idx], 1),
                    "st": _opt_int(storeys_col[idx]),
                    "ne": ne_val,
                    "nt": nt_val,
                    "bt": bt_val,
                    "u": USAGE_CODE_MAP.get(usage, None) if usage else None,
                    "d": _opt_str(districts[idx]),
                    "mc": _opt_str(confs[idx]) or "unknown",
                    "mm": method_val if method_val in special_methods else None,
                    "nr": nr_val,
                    "ay": ay_val,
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
        print(f"[export] unmatched note tags: {nr_counts}")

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
