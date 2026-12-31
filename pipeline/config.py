"""Central configuration and constants for the HK ChronoBuild data pipeline."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
RAW_BD_DIR = DATA_DIR / "raw" / "buildings-department"
RAW_LANDSD_DIR = DATA_DIR / "raw" / "lands-department"
RAW_RVD_DIR = DATA_DIR / "raw" / "rvd"
RAW_MARKET_DIR = DATA_DIR / "raw" / "market"
RAW_ESTATES_DIR = DATA_DIR / "raw" / "estates"
PROCESSED_DIR = DATA_DIR / "processed"
REPORTS_DIR = DATA_DIR / "reports"
DOCS_DIR = ROOT_DIR / "docs"
WEB_PUBLIC_DIR = ROOT_DIR / "web" / "public"
WEB_PUBLIC_DATA_DIR = WEB_PUBLIC_DIR / "data"

# Public website origin for canonical URLs, sitemap, JSON-LD, and llms.txt
SITE_ORIGIN = "https://hkbtl.kcth.dev"

# Official Hong Kong government open data endpoints
BD_DATASET_PAGE = "https://data.gov.hk/en-data/dataset/hk-bd-opendata-building-information"
BD_DOWNLOAD_URL = "https://static.csdi.gov.hk/csdi-webpage/download/0e55c533715b5da3ae0ca6e6024e90b4/csv"
BD_SCHEMA_URL = "https://static.csdi.gov.hk/csdi-webpage/view/0e55c533715b5da3ae0ca6e6024e90b4/sds_view"

LANDSD_DATASET_PAGE = "https://data.gov.hk/en-data/dataset/hk-landsd-openmap-landsd-building"
LANDSD_CSDI_PORTAL = "https://portal.csdi.gov.hk/geoportal/?datasetId=landsd_rcd_1637211194312_35158&lang=en"
LANDSD_WFS_URL = "https://portal.csdi.gov.hk/server/services/common/landsd_rcd_1637211194312_35158/MapServer/WFSServer"
LANDSD_MAPSERVER_QUERY_URL = (
    "https://portal.csdi.gov.hk/server/rest/services/common/landsd_rcd_1637211194312_35158/MapServer/0/query"
)
LANDSD_WFS_TYPENAME = "Building"
LANDSD_WFS_PAGE_SIZE = 2000
LANDSD_REST_BATCH_SIZE = 3000
PMTILES_LAYER_NAME = "buildings"

RVD_DATASET_PAGE = "https://data.gov.hk/en-data/dataset/hk-rvd-tsinfo_rvd-names-of-buildings"
RVD_URBAN_URL = "https://www.rvd.gov.hk/datagovhk/bnb-u.xml"
RVD_NT_URL = "https://www.rvd.gov.hk/datagovhk/bnb-nt.xml"
# DATA.GOV.HK historical archive API keys RVD URLs under http://
RVD_URBAN_ARCHIVE_KEY = "http://www.rvd.gov.hk/datagovhk/bnb-u.xml"
RVD_NT_ARCHIVE_KEY = "http://www.rvd.gov.hk/datagovhk/bnb-nt.xml"
HISTORICAL_ARCHIVE_LIST_URL = "https://api.data.gov.hk/v1/historical-archive/list-file-versions"
HISTORICAL_ARCHIVE_GET_URL = "https://api.data.gov.hk/v1/historical-archive/get-file"
RVD_ARCHIVE_START = "20200101"

# Official Property Market Open Data (RVD, Land Registry, Housing Authority)
RVD_MARKET_DATASET_PAGE = "https://data.gov.hk/en-data/dataset/hk-rvd-tsinfo_rvd-property-market-statistics"
RVD_MARKET_BASE_URL = "https://www.rvd.gov.hk/datagovhk"
LR_MARKET_DATASET_PAGE = "https://data.gov.hk/en-data/dataset/hk-lr-data5-landreg"
LR_MARKET_BASE_URL = "https://www.landreg.gov.hk/datagovhk"
LR_START_YEAR = 2005
HA_TPS_DATASET_PAGE = "https://data.gov.hk/en-data/dataset/hk-housing-tpssale-tpssale"
HA_TPS_EN_URL = "https://data.housingauthority.gov.hk/dataset/hass/tps_sale_transactions_en.json"
HA_TPS_TC_URL = "https://data.housingauthority.gov.hk/dataset/hass/tps_sale_transactions_tc.json"
SQFT_PER_SQM = 10.7639104167

# Official Public Housing & Major Estate Catalogs (DATA.GOV.HK)
HA_PRH_ESTATES_URL = "https://www.housingauthority.gov.hk/datagovhk/prh-estates.json"
HA_HOS_COURTS_URL = "https://www.housingauthority.gov.hk/datagovhk/hos-courts.json"
HKHS_ENDPOINTS: dict[str, tuple[str, str, str]] = {
    "rental": (
        "https://www.hkhs.com/api/json?type=ha&id=4_5",
        "HKHS Rental Estate",
        "房協出租屋邨",
    ),
    "ffs": (
        "https://www.hkhs.com/api/json?type=ha&id=1",
        "HKHS Flat-for-Sale Scheme",
        "房協住宅發售計劃",
    ),
    "sandwich": (
        "https://www.hkhs.com/api/json?type=ha&id=6",
        "HKHS Sandwich Class Housing",
        "房協夾心階層住屋計劃",
    ),
    "ssf": (
        "https://www.hkhs.com/api/json?type=ha&id=8",
        "HKHS Subsidised Sale Flats",
        "房協資助出售房屋",
    ),
}
CENTALINE_CCI_URL = "https://hk.centanet.com/opendata/CCI%20Estate%20for%20Opendata.csv"
CENTALINE_CCI_FALLBACK_URL = "http://hk.centanet.com/opendata/CCI%20Estate%20for%20Opendata.csv"

# Hong Kong WGS84 sanity bounds
HK_LAT_MIN = 22.14
HK_LAT_MAX = 22.58
HK_LNG_MIN = 113.80
HK_LNG_MAX = 114.46

# Projected CRS for metric distance and area calculations (Hong Kong 1980 Grid)
CRS_WGS84 = "EPSG:4326"
CRS_HK1980 = "EPSG:2326"

# Valid occupation permit year bounds
MIN_VALID_YEAR = 1840
MAX_VALID_YEAR = datetime.now(timezone.utc).year + 1

# Proximity fallback thresholds (metres in EPSG:2326)
PROXIMITY_MEDIUM_M = 2.0
PROXIMITY_LOW_M = 5.0

# Footprint bbox presets in (min_lat, min_lng, max_lat, max_lng) order
FOOTPRINT_REGIONS: dict[str, tuple[float, float, float, float]] = {
    "pilot": (22.273, 114.148, 22.288, 114.172),
    # Victoria Harbour core: Sheung Wan, Central, Admiralty, Mid-Levels, Wan Chai,
    # Causeway Bay, Tin Hau, TST, West Kowloon, Jordan, Yau Ma Tei, Hung Hom
    "harbour": (22.270, 114.140, 22.312, 114.192),
    "full": (22.14, 113.80, 22.58, 114.46),
}

DEFAULT_FOOTPRINT_REGION = "full"

# Compact usage codes for exported GeoJSON
USAGE_CODE_MAP: dict[str, str] = {
    "Residential/Composite": "R",
    "Office/Commercial": "O",
    "Industrial": "I",
    "Others": "X",
}

TYPE_CODE_MAP: dict[str, str] = {
    "Tower": "T",
    "Podium": "P",
}

# Spatial matching compatibility mapping
COMPATIBLE_BLOCK_TYPES: dict[str, set[str]] = {
    "Tower": {"Tower"},
    "Podium": {"Podium"},
}

HTTP_TIMEOUT_S = 60
HTTP_USER_AGENT = "HK-ChronoBuild/0.1 (open-data pipeline)"
