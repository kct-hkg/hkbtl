"""Generate static SEO & AI-crawlable HTML pages, /llms.txt, and /sitemap.xml.

Produces:
- web/public/directory.html          (bilingual hub linking all districts, private estates & public housing)
- web/public/districts/{slug}.html   (18 official Hong Kong districts)
- web/public/estates/{slug}.html     (popular private residential estates: 150 CCI + major BD multi-block estates)
- web/public/public-housing/{slug}.html (all HA PRH, HA HOS/PSPS/GSH, and HKHS estates/courts)
- web/public/llms.txt                (structured Markdown summary for AI search engines)
- web/public/sitemap.xml             (XML sitemap covering all static pages)

All facts are derived strictly from official HKSAR / DATA.GOV.HK open datasets.
"""

from __future__ import annotations

import csv
import html
import io
import json
import re
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import pandas as pd
import requests

from pipeline.config import (
    CENTALINE_CCI_FALLBACK_URL,
    CENTALINE_CCI_URL,
    HA_HOS_COURTS_URL,
    HA_PRH_ESTATES_URL,
    HK_LAT_MAX,
    HK_LAT_MIN,
    HK_LNG_MAX,
    HK_LNG_MIN,
    HKHS_ENDPOINTS,
    HTTP_TIMEOUT_S,
    HTTP_USER_AGENT,
    PROCESSED_DIR,
    RAW_ESTATES_DIR,
    SITE_ORIGIN,
    WEB_PUBLIC_DATA_DIR,
    WEB_PUBLIC_DIR,
)

# Canonical 18 official Hong Kong districts: (districtEn, districtZh, regionEn, regionZh, rvdRegionKey)
OFFICIAL_DISTRICTS: list[tuple[str, str, str, str, str]] = [
    ("Central & Western", "中西區", "Hong Kong Island", "香港島", "Hong Kong"),
    ("Wan Chai", "灣仔區", "Hong Kong Island", "香港島", "Hong Kong"),
    ("Eastern", "東區", "Hong Kong Island", "香港島", "Hong Kong"),
    ("Southern", "南區", "Hong Kong Island", "香港島", "Hong Kong"),
    ("Yau Tsim Mong", "油尖旺區", "Kowloon", "九龍", "Kowloon"),
    ("Sham Shui Po", "深水埗區", "Kowloon", "九龍", "Kowloon"),
    ("Kowloon City", "九龍城區", "Kowloon", "九龍", "Kowloon"),
    ("Wong Tai Sin", "黃大仙區", "Kowloon", "九龍", "Kowloon"),
    ("Kwun Tong", "觀塘區", "Kowloon", "九龍", "Kowloon"),
    ("Kwai Tsing", "葵青區", "New Territories", "新界", "New Territories"),
    ("Tsuen Wan", "荃灣區", "New Territories", "新界", "New Territories"),
    ("Tuen Mun", "屯門區", "New Territories", "新界", "New Territories"),
    ("Yuen Long", "元朗區", "New Territories", "新界", "New Territories"),
    ("North", "北區", "New Territories", "新界", "New Territories"),
    ("Tai Po", "大埔區", "New Territories", "新界", "New Territories"),
    ("Sha Tin", "沙田區", "New Territories", "新界", "New Territories"),
    ("Sai Kung", "西貢區", "New Territories", "新界", "New Territories"),
    ("Islands", "離島區", "New Territories", "新界", "New Territories"),
]

DISTRICT_META: dict[str, dict[str, str]] = {
    en: {
        "districtEn": en,
        "districtZh": zh,
        "regionEn": reg_en,
        "regionZh": reg_zh,
        "rvdRegion": rvd_key,
    }
    for en, zh, reg_en, reg_zh, rvd_key in OFFICIAL_DISTRICTS
}

_DISTRICT_ALIAS_MAP: dict[str, str] = {}
for _en, _zh, *_ in OFFICIAL_DISTRICTS:
    _DISTRICT_ALIAS_MAP[_en.lower()] = _en
    _DISTRICT_ALIAS_MAP[_en.lower().replace("&", "and")] = _en
    _DISTRICT_ALIAS_MAP[f"{_en.lower()} district"] = _en
    _DISTRICT_ALIAS_MAP[f"{_en.lower().replace('&', 'and')} district"] = _en
    _DISTRICT_ALIAS_MAP[_zh] = _en
    if _zh.endswith("區") and len(_zh) > 2:
        _DISTRICT_ALIAS_MAP[_zh[:-1]] = _en
_DISTRICT_ALIAS_MAP.update(
    {
        "central and western": "Central & Western",
        "central & western": "Central & Western",
        "central/western": "Central & Western",
        "wanchai": "Wan Chai",
        "shatin": "Sha Tin",
        "yautsimmong": "Yau Tsim Mong",
        "shamshuipo": "Sham Shui Po",
        "wongtaisin": "Wong Tai Sin",
        "kwuntong": "Kwun Tong",
        "kwaitsing": "Kwai Tsing",
        "tsuenwan": "Tsuen Wan",
        "tuenmun": "Tuen Mun",
        "yuenlong": "Yuen Long",
        "taipo": "Tai Po",
        "saikung": "Sai Kung",
        "kowlooncity": "Kowloon City",
        "northern": "North",
        "island": "Islands",
        "東": "Eastern",
        "南": "Southern",
        "北": "North",
        "港島東": "Eastern",
        "港島南": "Southern",
    }
)

# Chinese address keyword → canonical districtEn fallback (for HKHS records without explicit district)
_ADDRESS_DISTRICT_HINTS: list[tuple[str, str]] = [
    ("將軍澳", "Sai Kung"),
    ("西貢", "Sai Kung"),
    ("沙田", "Sha Tin"),
    ("馬鞍山", "Sha Tin"),
    ("大埔", "Tai Po"),
    ("粉嶺", "North"),
    ("上水", "North"),
    ("沙頭角", "North"),
    ("元朗", "Yuen Long"),
    ("天水圍", "Yuen Long"),
    ("洪水橋", "Yuen Long"),
    ("屯門", "Tuen Mun"),
    ("荃灣", "Tsuen Wan"),
    ("深井", "Tsuen Wan"),
    ("青衣", "Kwai Tsing"),
    ("葵涌", "Kwai Tsing"),
    ("葵興", "Kwai Tsing"),
    ("大嶼山", "Islands"),
    ("東涌", "Islands"),
    ("長洲", "Islands"),
    ("坪洲", "Islands"),
    ("梅窩", "Islands"),
    ("觀塘", "Kwun Tong"),
    ("藍田", "Kwun Tong"),
    ("牛頭角", "Kwun Tong"),
    ("九龍灣", "Kwun Tong"),
    ("秀茂坪", "Kwun Tong"),
    ("油塘", "Kwun Tong"),
    ("黃大仙", "Wong Tai Sin"),
    ("鑽石山", "Wong Tai Sin"),
    ("慈雲山", "Wong Tai Sin"),
    ("樂富", "Wong Tai Sin"),
    ("橫頭磡", "Wong Tai Sin"),
    ("土瓜灣", "Kowloon City"),
    ("紅磡", "Kowloon City"),
    ("何文田", "Kowloon City"),
    ("九龍城", "Kowloon City"),
    ("啟德", "Kowloon City"),
    ("深水埗", "Sham Shui Po"),
    ("長沙灣", "Sham Shui Po"),
    ("荔枝角", "Sham Shui Po"),
    ("石硤尾", "Sham Shui Po"),
    ("旺角", "Yau Tsim Mong"),
    ("大角咀", "Yau Tsim Mong"),
    ("油麻地", "Yau Tsim Mong"),
    ("尖沙咀", "Yau Tsim Mong"),
    ("香港仔", "Southern"),
    ("鴨脷洲", "Southern"),
    ("薄扶林", "Southern"),
    ("赤柱", "Southern"),
    ("柴灣", "Eastern"),
    ("筲箕灣", "Eastern"),
    ("北角", "Eastern"),
    ("鰂魚涌", "Eastern"),
    ("太古", "Eastern"),
    ("小西灣", "Eastern"),
    ("杏花邨", "Eastern"),
    ("銅鑼灣", "Wan Chai"),
    ("灣仔", "Wan Chai"),
    ("跑馬地", "Wan Chai"),
    ("大坑", "Wan Chai"),
    ("堅尼地城", "Central & Western"),
    ("西營盤", "Central & Western"),
    ("上環", "Central & Western"),
    ("中環", "Central & Western"),
    ("半山", "Central & Western"),
    ("TSEUNG KWAN O", "Sai Kung"),
    ("SAI KUNG", "Sai Kung"),
    ("SHA TIN", "Sha Tin"),
    ("MA ON SHAN", "Sha Tin"),
    ("TAI PO", "Tai Po"),
    ("FANLING", "North"),
    ("SHEUNG SHUI", "North"),
    ("SHA TAU KOK", "North"),
    ("YUEN LONG", "Yuen Long"),
    ("TIN SHUI WAI", "Yuen Long"),
    ("TUEN MUN", "Tuen Mun"),
    ("TSUEN WAN", "Tsuen Wan"),
    ("TSING YI", "Kwai Tsing"),
    ("KWAI CHUNG", "Kwai Tsing"),
    ("TUNG CHUNG", "Islands"),
    ("LANTAU", "Islands"),
    ("KWUN TONG", "Kwun Tong"),
    ("LAM TIN", "Kwun Tong"),
    ("NGAU TAU KOK", "Kwun Tong"),
    ("KOWLOON BAY", "Kwun Tong"),
    ("WONG TAI SIN", "Wong Tai Sin"),
    ("DIAMOND HILL", "Wong Tai Sin"),
    ("TO KWA WAN", "Kowloon City"),
    ("HUNG HOM", "Kowloon City"),
    ("HO MAN TIN", "Kowloon City"),
    ("KAI TAK", "Kowloon City"),
    ("SHAM SHUI PO", "Sham Shui Po"),
    ("CHEUNG SHA WAN", "Sham Shui Po"),
    ("LAI CHI KOK", "Sham Shui Po"),
    ("MONG KOK", "Yau Tsim Mong"),
    ("TAI KOK TSUI", "Yau Tsim Mong"),
    ("ABERDEEN", "Southern"),
    ("AP LEI CHAU", "Southern"),
    ("POK FU LAM", "Southern"),
    ("CHAI WAN", "Eastern"),
    ("SHAU KEI WAN", "Eastern"),
    ("NORTH POINT", "Eastern"),
    ("QUARRY BAY", "Eastern"),
    ("WAN CHAI", "Wan Chai"),
    ("CAUSEWAY BAY", "Wan Chai"),
    ("TAI HANG", "Wan Chai"),
    ("KENNEDY TOWN", "Central & Western"),
    ("SAI YING PUN", "Central & Western"),
    ("SHEUNG WAN", "Central & Western"),
    ("CENTRAL", "Central & Western"),
]

# RVD class display labels
RVD_CLASSES: list[tuple[str, str, str]] = [
    ("A", "Class A (<430 ft²)", "A 類（430 呎以下）"),
    ("B", "Class B (431–752 ft²)", "B 類（431–752 呎）"),
    ("C", "Class C (753–1,075 ft²)", "C 類（753–1,075 呎）"),
    ("D", "Class D (1,076–1,721 ft²)", "D 類（1,076–1,721 呎）"),
    ("E", "Class E (≥1,722 ft²)", "E 類（1,722 呎或以上）"),
]

# Stop-names for automatic BD residential estate extraction
_GENERIC_ESTATE_STOPWORDS = {
    "APARTMENT",
    "APARTMENTS",
    "BLOCK",
    "BUILDING",
    "CENTRE",
    "CENTER",
    "COURT",
    "ESTATE",
    "GARDEN",
    "GARDENS",
    "HOUSE",
    "MANSION",
    "MANSIONS",
    "PHASE",
    "PLAZA",
    "RESIDENCE",
    "RESIDENCES",
    "TERRACE",
    "TOWER",
    "TOWERS",
    "VILLA",
    "VILLAS",
    "VILLAGE",
    "ROAD",
    "STREET",
    "AVENUE",
    "LANE",
    "PATH",
    "DRIVE",
    "RESIDENTIAL",
    "DEVELOPMENT",
    "HOUSING",
    "STAFF QUARTERS",
    "QUARTERS",
    "MARRIED QUARTERS",
    "DISCIPLINED SERVICES QUARTERS",
    "POLICE QUARTERS",
    "FIRE SERVICES QUARTERS",
    "CUSTOMS STAFF QUARTERS",
}

_STREET_SUFFIX_RE = re.compile(
    r"\b(ROAD|STREET|AVENUE|LANE|PATH|DRIVE|TERRACE ROAD|HIGHWAY|BOULEVARD|CIRCUIT)\b$"
)

# Public housing & institutional keywords to exclude from private-estate auto-discovery
_PUBLIC_HOUSING_RE = re.compile(
    r"\b(PUBLIC HOUSING|HOUSING AUTHORITY|HOS|PSPS|GSH|PRH|RENTAL ESTATE|INTERIM HOUSING|"
    r"TRANSITIONAL HOUSING|UNIVERSITY|COLLEGE|HOSTEL|QUARTERS|BARRACKS|HOSPITAL|SCHOOL|PRISON|POLICE)\b"
)


# ---------------------------------------------------------------------------
# String cleaning, normalization, and formatting helpers
# ---------------------------------------------------------------------------

def clean_text(value: Any) -> str:
    """Clean BOM characters, HTML <br> tags, and excess whitespace from open-data strings."""
    if value is None:
        return ""
    if isinstance(value, dict):
        value = value.get("en") or value.get("zh-Hant") or next((v for v in value.values() if v), "")
    if isinstance(value, float) and pd.isna(value):
        return ""
    text = str(value).replace("\ufeff", "").replace("\u200b", "")
    text = re.sub(r"<\s*br\s*/?\s*>", ", ", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def split_blocks(value: Any) -> list[str]:
    """Split block name strings that use <br> tags or newlines into a clean list."""
    if value is None:
        return []
    if isinstance(value, float) and pd.isna(value):
        return []
    raw = str(value).replace("\ufeff", "").replace("\u200b", "")
    parts = re.split(r"<\s*br\s*/?\s*>|\r?\n", raw, flags=re.IGNORECASE)
    cleaned: list[str] = []
    for p in parts:
        item = re.sub(r"<[^>]+>", "", p).strip(" ,;·•")
        item = re.sub(r"\s+", " ", item).strip()
        if item:
            cleaned.append(item)
    return cleaned


def slugify(text: str) -> str:
    """Convert an English name into a clean lowercase URL slug (`&` -> `and`)."""
    s = clean_text(text).lower()
    s = s.replace("&", " and ").replace("'", "").replace("’", "")
    s = re.sub(r"[^a-z0-9]+", "-", s)
    s = re.sub(r"-{2,}", "-", s).strip("-")
    return s or "item"


def normalize_name_key(text: str) -> str:
    """Normalize an English or Chinese building/estate name for deduplication & matching."""
    s = clean_text(text).upper()
    s = re.sub(r"[()\[\]（）「」『』.,'’\"·•\-_/]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def normalize_zh_key(text: str) -> str:
    """Normalize a Chinese name (strip spaces, punctuation, and phase/block suffixes)."""
    s = clean_text(text)
    s = re.sub(r"[\s()\[\]（）「」『』.,，。、·•\-_/]", "", s)
    return s


def normalize_district_en(raw: Any, fallback_address: str = "") -> str | None:
    """Map any HKSAR district spelling (EN or TC) to the 18 canonical districtEn values."""
    text = clean_text(raw)
    if text:
        low = text.lower()
        if low in _DISTRICT_ALIAS_MAP:
            return _DISTRICT_ALIAS_MAP[low]
        stripped = re.sub(r"\s+district$", "", low).strip()
        if stripped in _DISTRICT_ALIAS_MAP:
            return _DISTRICT_ALIAS_MAP[stripped]
        if text in _DISTRICT_ALIAS_MAP:
            return _DISTRICT_ALIAS_MAP[text]
    if fallback_address:
        addr_upper = fallback_address.upper()
        for keyword, dist in _ADDRESS_DISTRICT_HINTS:
            if keyword in fallback_address or keyword in addr_upper:
                return dist
    return None


def _safe_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        v = float(str(value).replace("\ufeff", "").replace(",", "").strip())
        if pd.isna(v):
            return None
        return v
    except (ValueError, TypeError):
        return None


def _safe_int(value: Any) -> int | None:
    s = clean_text(value).replace(",", "")
    if not s:
        return None
    m = re.search(r"-?\d+", s)
    if not m:
        return None
    try:
        return int(m.group(0))
    except ValueError:
        return None


def _valid_hk_coords(lat: float | None, lng: float | None) -> bool:
    if lat is None or lng is None:
        return False
    return HK_LAT_MIN <= lat <= HK_LAT_MAX and HK_LNG_MIN <= lng <= HK_LNG_MAX


def _pick_raw_lang(field: Any, lang: str) -> str:
    """Extract raw localized string without collapsing <br>/newlines (for block list splitting)."""
    if isinstance(field, dict):
        return str(field.get(lang) or "")
    return "" if field is None else str(field)


def _pick_lang(field: Any, lang: str) -> str:
    if isinstance(field, dict):
        return clean_text(field.get(lang) or "")
    return clean_text(field)


def _fmt_int(value: int | float | None) -> str:
    if value is None:
        return "—"
    return f"{int(round(value)):,}"


def _fmt_hkd(value: int | float | None) -> str:
    if value is None:
        return "—"
    return f"HK${int(round(value)):,}"


def _fmt_price_million(value: int | float | None) -> str:
    if value is None:
        return "—"
    if value >= 1_000_000:
        return f"HK${value / 1_000_000:.2f}M"
    return f"HK${int(round(value)):,}"


def _esc(text: Any) -> str:
    return html.escape(str(text), quote=True)


def _json_ld_script(payload: dict[str, Any]) -> str:
    # Escape </script> defensively in JSON-LD
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return f'<script type="application/ld+json">{raw}</script>'


def _map_link(
    *,
    lat: float | None = None,
    lng: float | None = None,
    zoom: float = 16.5,
    pitch: int = 52,
    building: str | None = None,
    district: str | None = None,
    year: int | None = None,
) -> str:
    params: list[tuple[str, str]] = []
    if district:
        params.append(("district", district))
    if building:
        params.append(("building", str(building)))
    if year is not None:
        params.append(("year", str(year)))
    if _valid_hk_coords(lat, lng):
        params.append(("lat", f"{lat:.4f}"))
        params.append(("lng", f"{lng:.4f}"))
        params.append(("zoom", f"{zoom:.1f}"))
        params.append(("pitch", str(pitch)))
    return "/?" + urlencode(params) if params else "/"


def _unique_slug(base: str, used: set[str], suffix: str = "") -> str:
    candidate = slugify(base)
    if candidate not in used:
        used.add(candidate)
        return candidate
    if suffix:
        cand2 = slugify(f"{candidate}-{suffix}")
        if cand2 not in used:
            used.add(cand2)
            return cand2
    n = 2
    while f"{candidate}-{n}" in used:
        n += 1
    final = f"{candidate}-{n}"
    used.add(final)
    return final


# ---------------------------------------------------------------------------
# Fetch & cache official HKSAR / DATA.GOV.HK estate catalogs
# ---------------------------------------------------------------------------

def _http_get_bytes(url: str, *, retries: int = 2, timeout: int = 25) -> bytes:
    headers = {"User-Agent": HTTP_USER_AGENT, "Accept": "*/*"}
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            resp = requests.get(url, headers=headers, timeout=timeout)
            resp.raise_for_status()
            return resp.content
        except Exception as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(1.2 * (attempt + 1))
    raise RuntimeError(f"GET {url} failed after {retries + 1} attempts: {last_err}")


def _fetch_or_load_json(
    url: str,
    cache_path: Path,
    *,
    force: bool = False,
    required: bool = False,
) -> list[dict[str, Any]]:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    if cache_path.is_file() and not force:
        try:
            data = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except Exception:
            pass
    try:
        raw = _http_get_bytes(url, retries=2, timeout=min(HTTP_TIMEOUT_S, 25))
        data = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(data, list):
            raise ValueError(f"Expected JSON list from {url}")
        cache_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return data
    except Exception as exc:
        if cache_path.is_file():
            print(f"[seo] WARN: failed to refresh {url} ({exc}); falling back to cached {cache_path.name}")
            return json.loads(cache_path.read_text(encoding="utf-8"))
        if required:
            raise
        print(f"[seo] WARN: skipping optional catalog {url} ({exc})")
        return []


def _fetch_or_load_cci_csv(cache_path: Path, *, force: bool = False) -> list[dict[str, str]]:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    raw_text: str | None = None
    if cache_path.is_file() and not force:
        raw_text = cache_path.read_text(encoding="utf-8-sig")
    else:
        for url in (CENTALINE_CCI_URL, CENTALINE_CCI_FALLBACK_URL):
            try:
                raw = _http_get_bytes(url, retries=1, timeout=20)
                raw_text = raw.decode("utf-8-sig", errors="replace")
                cache_path.write_text(raw_text, encoding="utf-8")
                break
            except Exception as exc:
                print(f"[seo] WARN: Centaline CCI fetch failed from {url}: {exc}")
        if raw_text is None and cache_path.is_file():
            print(f"[seo] WARN: falling back to cached {cache_path.name}")
            raw_text = cache_path.read_text(encoding="utf-8-sig")
    if not raw_text:
        return []
    reader = csv.DictReader(io.StringIO(raw_text))
    rows: list[dict[str, str]] = []
    for row in reader:
        cleaned = {clean_text(k): clean_text(v) for k, v in row.items() if k is not None}
        if cleaned.get("e_estate") or cleaned.get("c_estate"):
            rows.append(cleaned)
    return rows


def fetch_estate_catalogs(
    raw_dir: Path = RAW_ESTATES_DIR,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Download/cache official HA PRH, HA HOS, HKHS, and Centaline CCI catalogs."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    ha_prh = _fetch_or_load_json(HA_PRH_ESTATES_URL, raw_dir / "ha-prh-estates.json", force=force)
    ha_hos = _fetch_or_load_json(HA_HOS_COURTS_URL, raw_dir / "ha-hos-courts.json", force=force)

    hkhs_by_key: dict[str, list[dict[str, Any]]] = {}
    for key, (url, _, _) in HKHS_ENDPOINTS.items():
        hkhs_by_key[key] = _fetch_or_load_json(url, raw_dir / f"hkhs-{key}.json", force=force)

    cci = _fetch_or_load_cci_csv(raw_dir / "centaline-cci.csv", force=force)

    print(
        f"[seo] Catalogs loaded — HA PRH: {len(ha_prh)}, HA HOS: {len(ha_hos)}, "
        f"HKHS: {sum(len(v) for v in hkhs_by_key.values())}, Centaline CCI: {len(cci)}"
    )
    return {
        "ha_prh": ha_prh,
        "ha_hos": ha_hos,
        "hkhs": hkhs_by_key,
        "cci": cci,
    }


# ---------------------------------------------------------------------------
# BD record indexing & matching helpers
# ---------------------------------------------------------------------------

class _BdIndex:
    """Fast in-memory lookup index over Buildings Department records."""

    def __init__(self, df: pd.DataFrame) -> None:
        self.df = df
        self.rows: list[dict[str, Any]] = []
        self.by_en_token: dict[str, list[int]] = defaultdict(list)
        self.by_zh_sub: list[tuple[str, int]] = []
        self.en_names: list[str] = []
        self.zh_names: list[str] = []
        self.en_addrs: list[str] = []
        self.zh_addrs: list[str] = []

        for idx, rec in enumerate(df.to_dict(orient="records")):
            name_en = clean_text(rec.get("nameEn"))
            name_zh = clean_text(rec.get("nameZh"))
            addr_en = clean_text(rec.get("addressEn"))
            addr_zh = clean_text(rec.get("addressZh"))
            dist_en = normalize_district_en(rec.get("districtEn"))
            permit_year_raw = rec.get("permitYear")
            permit_year = int(permit_year_raw) if pd.notna(permit_year_raw) else None
            height_raw = rec.get("heightMeters")
            height_m = round(float(height_raw), 1) if pd.notna(height_raw) and float(height_raw) > 0 else None
            storeys_raw = rec.get("storeys")
            storeys = int(storeys_raw) if pd.notna(storeys_raw) and int(storeys_raw) > 0 else None
            lat = _safe_float(rec.get("latitude"))
            lng = _safe_float(rec.get("longitude"))
            former_raw = rec.get("formerNamesJson")
            former_names: list[dict[str, Any]] = []
            if isinstance(former_raw, str) and former_raw.strip():
                try:
                    parsed = json.loads(former_raw)
                    if isinstance(parsed, list):
                        former_names = parsed
                except Exception:
                    pass

            item = {
                "id": str(rec.get("id", "")),
                "nameEn": name_en,
                "nameZh": name_zh,
                "addressEn": addr_en,
                "addressZh": addr_zh,
                "districtEn": dist_en,
                "permitYear": permit_year,
                "permitDate": clean_text(rec.get("permitDate")),
                "permitNumber": clean_text(rec.get("permitNumber")),
                "buildingType": clean_text(rec.get("buildingType")),
                "usageEn": clean_text(rec.get("usageEn")),
                "heightMeters": height_m,
                "storeys": storeys,
                "lat": lat,
                "lng": lng,
                "formerNames": former_names,
            }
            self.rows.append(item)

            en_norm = normalize_name_key(name_en)
            zh_norm = normalize_zh_key(name_zh)
            self.en_names.append(en_norm)
            self.zh_names.append(zh_norm)
            self.en_addrs.append(normalize_name_key(addr_en))
            self.zh_addrs.append(normalize_zh_key(addr_zh))

            if en_norm:
                for tok in set(en_norm.split()):
                    if len(tok) >= 3:
                        self.by_en_token[tok].append(idx)

    def match_estate(
        self,
        name_en: str,
        name_zh: str,
        *,
        addr_en: str = "",
        addr_zh: str = "",
        district_en: str | None = None,
    ) -> list[dict[str, Any]]:
        """Find BD records belonging to an estate using name, sub-name, and address passes."""
        matched_indices: list[int] = []
        en_norm = normalize_name_key(name_en)
        zh_norm = normalize_zh_key(name_zh)

        # Build candidate English name variants (full name + sub-part after phase/space if multi-part)
        en_variants: list[str] = []
        if en_norm and len(en_norm) >= 4:
            en_variants.append(en_norm)
        # Strip trailing "PHASE 1", "STAGE I", "1", etc. as a fallback only if full name finds nothing
        en_base = re.sub(r"\s+(PHASE|STAGE)\s+[A-Z0-9]+$", "", en_norm).strip()
        if en_base and en_base != en_norm and len(en_base) >= 5:
            en_variants.append(en_base)

        zh_variants: list[str] = []
        if zh_norm and len(zh_norm) >= 2:
            zh_variants.append(zh_norm)
        # Handle space-separated Chinese names like "會展中心 會景閣" -> try second part "會景閣"
        zh_parts = [normalize_zh_key(p) for p in re.split(r"[\s/]+", clean_text(name_zh)) if p.strip()]
        for p in zh_parts:
            if len(p) >= 3 and p not in zh_variants and not re.match(r"^\d+期$", p):
                zh_variants.append(p)
        # Strip trailing "1期" / "第一期"
        zh_no_phase = re.sub(r"第?[0-9一二三四五六七八九十]+期$", "", zh_norm).strip()
        if len(zh_no_phase) >= 3 and zh_no_phase not in zh_variants:
            zh_variants.append(zh_no_phase)

        def _district_ok(idx: int) -> bool:
            if not district_en:
                return True
            rec_dist = self.rows[idx]["districtEn"]
            return rec_dist is None or rec_dist == district_en

        # Pass 1: Direct full English name match (prefix or whole-word substring)
        if en_norm and len(en_norm) >= 4:
            tokens = [t for t in en_norm.split() if len(t) >= 3]
            if tokens:
                # Start from rarest token for speed
                rarest = min(tokens, key=lambda t: len(self.by_en_token.get(t, [])))
                cand_idxs = self.by_en_token.get(rarest, [])
                pat = re.compile(rf"(?:^|\s){re.escape(en_norm)}(?:\s|$)")
                for idx in cand_idxs:
                    if not _district_ok(idx):
                        continue
                    if pat.search(self.en_names[idx]):
                        matched_indices.append(idx)

        # Pass 2: Direct Chinese name match (full zh_norm)
        if not matched_indices and zh_norm and len(zh_norm) >= 2:
            for idx, r_zh in enumerate(self.zh_names):
                if not r_zh or not _district_ok(idx):
                    continue
                if zh_norm in r_zh:
                    matched_indices.append(idx)

        # Pass 2.5: Estate name embedded in BD addressEn / addressZh (e.g., Mei Foo Sun Chuen, The Arch)
        if not matched_indices:
            if zh_norm and len(zh_norm) >= 3:
                for idx, r_az in enumerate(self.zh_addrs):
                    if r_az and zh_norm in r_az and _district_ok(idx):
                        matched_indices.append(idx)
            if not matched_indices and en_norm and len(en_norm) >= 5:
                pat_addr = re.compile(rf"(?:^|\s){re.escape(en_norm)}(?:\s|$)")
                for idx, r_ae in enumerate(self.en_addrs):
                    if r_ae and pat_addr.search(r_ae) and _district_ok(idx):
                        matched_indices.append(idx)

        # Pass 3: Sub-name match (e.g., "會展中心 會景閣" -> "會景閣")
        if not matched_indices and len(zh_variants) > 1:
            for zv in zh_variants[1:]:
                if len(zv) < 3:
                    continue
                hits = [
                    idx
                    for idx, r_zh in enumerate(self.zh_names)
                    if r_zh and zv in r_zh and _district_ok(idx)
                ]
                if hits:
                    matched_indices.extend(hits)
                    break

        # Pass 4: Address street match (exact Chinese street+number or English street+number)
        if not matched_indices and (addr_zh or addr_en):
            # Extract first street number + road from address, e.g. "康城路1號" or "1 LOHAS PARK ROAD"
            az = normalize_zh_key(addr_zh)
            ae = normalize_name_key(addr_en)
            m_zh = re.search(r"([\u4e00-\u9fff]{2,8}(?:道|街|路|里|徑|圍|坊)\d+號?)", az)
            m_en = re.search(r"(\d+[A-Z]?\s+[A-Z][A-Z\s]{2,25}(?:ROAD|STREET|AVENUE|DRIVE|PATH|LANE))", ae)
            if m_zh:
                key_zh = m_zh.group(1)
                matched_indices = [
                    idx for idx, r_az in enumerate(self.zh_addrs) if r_az and key_zh in r_az and _district_ok(idx)
                ]
            if not matched_indices and m_en:
                key_en = m_en.group(1).strip()
                matched_indices = [
                    idx for idx, r_ae in enumerate(self.en_addrs) if r_ae and key_en in r_ae and _district_ok(idx)
                ]

        # Deduplicate preserving order, preferring Towers first then Permit Year asc
        seen: set[int] = set()
        unique_rows: list[dict[str, Any]] = []
        for idx in matched_indices:
            if idx not in seen:
                seen.add(idx)
                unique_rows.append(self.rows[idx])

        unique_rows.sort(
            key=lambda r: (
                0 if r["buildingType"] == "Tower" else 1,
                r["permitYear"] or 9999,
                r["nameEn"] or r["nameZh"],
            )
        )
        return unique_rows


# ---------------------------------------------------------------------------
# Entity builders: Public Housing, Private Estates, and 18 Districts
# ---------------------------------------------------------------------------

def _build_public_housing_entries(
    catalogs: dict[str, Any],
    bd_index: _BdIndex,
    tps_by_key: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    used_slugs: set[str] = set()

    # 1. Housing Authority PRH Estates (~245)
    for rec in catalogs.get("ha_prh", []):
        name_en = _pick_lang(rec.get("Estate Name"), "en")
        name_zh = _pick_lang(rec.get("Estate Name"), "zh-Hant")
        if not name_en and not name_zh:
            continue
        dist_en = normalize_district_en(_pick_lang(rec.get("District Name"), "en"))
        if not dist_en:
            dist_en = normalize_district_en(_pick_lang(rec.get("District Name"), "zh-Hant"))
        lat = _safe_float(rec.get("Estate Map Latitude"))
        lng = _safe_float(rec.get("Estate Map Longitude"))
        if not _valid_hk_coords(lat, lng):
            lat, lng = None, None
        intake_year = _safe_int(rec.get("Year of Intake"))
        blocks_en = split_blocks(_pick_raw_lang(rec.get("Name of Block(s)"), "en"))
        blocks_zh = split_blocks(_pick_raw_lang(rec.get("Name of Block(s)"), "zh-Hant"))
        block_count = _safe_int(rec.get("No. of Blocks")) or (len(blocks_en) or None)
        flat_count = _safe_int(rec.get("No. of Rental Flats"))
        estate_type_en = _pick_lang(rec.get("Type of Estate"), "en") or "Public Rental Housing"
        estate_type_zh = _pick_lang(rec.get("Type of Estate"), "zh-Hant") or "公共租住房屋"
        block_types_en = _pick_lang(rec.get("Type(s) of Block(s)"), "en")
        block_types_zh = _pick_lang(rec.get("Type(s) of Block(s)"), "zh-Hant")
        flat_size = _pick_lang(rec.get("Flat Size (m2)"), "en")

        tps = tps_by_key.get(normalize_name_key(name_en)) or tps_by_key.get(normalize_zh_key(name_zh))

        slug = _unique_slug(name_en or name_zh, used_slugs, suffix="prh")
        entries.append(
            {
                "slug": slug,
                "category": "prh",
                "agencyEn": "Hong Kong Housing Authority",
                "agencyZh": "香港房屋委員會",
                "schemeEn": estate_type_en,
                "schemeZh": estate_type_zh,
                "nameEn": name_en or name_zh,
                "nameZh": name_zh,
                "districtEn": dist_en,
                "lat": lat,
                "lng": lng,
                "addressEn": "",
                "addressZh": "",
                "year": intake_year,
                "yearLabelEn": "Year of Intake",
                "yearLabelZh": "入伙年份",
                "blockCount": block_count,
                "flatCount": flat_count,
                "flatSizeM2": flat_size,
                "saleableAreaM2": "",
                "initialSalePrice": "",
                "blockTypesEn": block_types_en,
                "blockTypesZh": block_types_zh,
                "blocksEn": blocks_en,
                "blocksZh": blocks_zh,
                "facilitiesEn": "",
                "facilitiesZh": "",
                "tps": tps,
                "bdBlocks": [],
                "opExemptNote": True,
                "sourceEn": "Hong Kong Housing Authority Open Data (DATA.GOV.HK)",
                "sourceZh": "香港房屋委員會開放資料 (DATA.GOV.HK)",
            }
        )

    # 2. Housing Authority HOS / PSPS / GSH Courts (~246)
    for rec in catalogs.get("ha_hos", []):
        name_en = _pick_lang(rec.get("Estate Name"), "en")
        name_zh = _pick_lang(rec.get("Estate Name"), "zh-Hant")
        if not name_en and not name_zh:
            continue
        dist_en = normalize_district_en(_pick_lang(rec.get("District Name"), "en"))
        if not dist_en:
            dist_en = normalize_district_en(_pick_lang(rec.get("District Name"), "zh-Hant"))
        lat = _safe_float(rec.get("Estate Map Latitude"))
        lng = _safe_float(rec.get("Estate Map Longitude"))
        if not _valid_hk_coords(lat, lng):
            lat, lng = None, None
        comp_year = _safe_int(rec.get("Year of Completion"))
        blocks_en = split_blocks(_pick_raw_lang(rec.get("Name of Block(s)"), "en"))
        blocks_zh = split_blocks(_pick_raw_lang(rec.get("Name of Block(s)"), "zh-Hant"))
        block_count = _safe_int(rec.get("No. of Blocks")) or (len(blocks_en) or None)
        flat_count = _safe_int(rec.get("No. of Flats"))
        scheme_en = _pick_lang(rec.get("Sold Under"), "en") or "Home Ownership Scheme (HOS)"
        scheme_zh = _pick_lang(rec.get("Sold Under"), "zh-Hant") or "居者有其屋計劃"
        block_types_en = _pick_lang(rec.get("Type(s) of Block(s)"), "en")
        block_types_zh = _pick_lang(rec.get("Type(s) of Block(s)"), "zh-Hant")
        gfa = _pick_lang(rec.get("Gross Floor Area of Flat (m2)"), "en")
        saleable = _pick_lang(rec.get("Saleable Area of Flats (m2)"), "en")
        init_price = _pick_lang(rec.get("Initial Sale Price($)"), "en")

        bd_blocks = bd_index.match_estate(name_en, name_zh, district_en=dist_en)
        if not _valid_hk_coords(lat, lng) and bd_blocks:
            valid_pts = [(b["lat"], b["lng"]) for b in bd_blocks if _valid_hk_coords(b["lat"], b["lng"])]
            if valid_pts:
                lat = sum(p[0] for p in valid_pts) / len(valid_pts)
                lng = sum(p[1] for p in valid_pts) / len(valid_pts)

        slug = _unique_slug(name_en or name_zh, used_slugs, suffix="hos")
        entries.append(
            {
                "slug": slug,
                "category": "hos",
                "agencyEn": "Hong Kong Housing Authority",
                "agencyZh": "香港房屋委員會",
                "schemeEn": scheme_en,
                "schemeZh": scheme_zh,
                "nameEn": name_en or name_zh,
                "nameZh": name_zh,
                "districtEn": dist_en,
                "lat": lat,
                "lng": lng,
                "addressEn": "",
                "addressZh": "",
                "year": comp_year,
                "yearLabelEn": "Year of Completion",
                "yearLabelZh": "落成年份",
                "blockCount": block_count,
                "flatCount": flat_count,
                "flatSizeM2": gfa,
                "saleableAreaM2": saleable,
                "initialSalePrice": init_price,
                "blockTypesEn": block_types_en,
                "blockTypesZh": block_types_zh,
                "blocksEn": blocks_en,
                "blocksZh": blocks_zh,
                "facilitiesEn": "",
                "facilitiesZh": "",
                "tps": None,
                "bdBlocks": bd_blocks,
                "opExemptNote": len(bd_blocks) == 0,
                "sourceEn": "Hong Kong Housing Authority Open Data (DATA.GOV.HK)",
                "sourceZh": "香港房屋委員會開放資料 (DATA.GOV.HK)",
            }
        )

    # 3. Hong Kong Housing Society (HKHS) Estates & Projects
    hkhs_map = catalogs.get("hkhs", {})
    for key, (_, scheme_en, scheme_zh) in HKHS_ENDPOINTS.items():
        for rec in hkhs_map.get(key, []):
            name_en = clean_text(rec.get("name_en"))
            name_zh = clean_text(rec.get("name_tc"))
            if not name_en and not name_zh:
                continue
            addr_en = clean_text(rec.get("address_en"))
            addr_zh = clean_text(rec.get("address_tc"))
            dist_en = normalize_district_en("", fallback_address=f"{addr_zh} {addr_en}")
            bd_blocks = bd_index.match_estate(
                name_en,
                name_zh,
                addr_en=addr_en,
                addr_zh=addr_zh,
                district_en=dist_en,
            )
            if not dist_en and bd_blocks:
                dist_counts = Counter(b["districtEn"] for b in bd_blocks if b["districtEn"])
                if dist_counts:
                    dist_en = dist_counts.most_common(1)[0][0]

            lat, lng = None, None
            valid_pts = [(b["lat"], b["lng"]) for b in bd_blocks if _valid_hk_coords(b["lat"], b["lng"])]
            if valid_pts:
                lat = sum(p[0] for p in valid_pts) / len(valid_pts)
                lng = sum(p[1] for p in valid_pts) / len(valid_pts)

            comp_year = _safe_int(rec.get("completionyear_en") or rec.get("completionyear_tc"))
            block_count = _safe_int(rec.get("noofblocks_en") or rec.get("noofblocks_tc"))
            flat_count = _safe_int(rec.get("totalflat_en") or rec.get("totalflat_tc"))
            flat_area = clean_text(rec.get("flatarea_en") or rec.get("flatarea_tc"))
            facilities_en = clean_text(rec.get("facilities_en"))
            facilities_zh = clean_text(rec.get("facilities_tc"))

            slug = _unique_slug(name_en or name_zh, used_slugs, suffix=f"hkhs-{key}")
            entries.append(
                {
                    "slug": slug,
                    "category": f"hkhs-{key}",
                    "agencyEn": "Hong Kong Housing Society (HKHS)",
                    "agencyZh": "香港房屋協會（房協）",
                    "schemeEn": scheme_en,
                    "schemeZh": scheme_zh,
                    "nameEn": name_en or name_zh,
                    "nameZh": name_zh,
                    "districtEn": dist_en,
                    "lat": lat,
                    "lng": lng,
                    "addressEn": addr_en,
                    "addressZh": addr_zh,
                    "year": comp_year,
                    "yearLabelEn": "Year of Completion",
                    "yearLabelZh": "落成年份",
                    "blockCount": block_count,
                    "flatCount": flat_count,
                    "flatSizeM2": flat_area,
                    "saleableAreaM2": "",
                    "initialSalePrice": "",
                    "blockTypesEn": "",
                    "blockTypesZh": "",
                    "blocksEn": [],
                    "blocksZh": [],
                    "facilitiesEn": facilities_en,
                    "facilitiesZh": facilities_zh,
                    "tps": None,
                    "bdBlocks": bd_blocks,
                    "opExemptNote": False,
                    "sourceEn": "Hong Kong Housing Society Open Data (DATA.GOV.HK)",
                    "sourceZh": "香港房屋協會開放資料 (DATA.GOV.HK)",
                }
            )

    entries.sort(key=lambda e: (e["districtEn"] or "ZZZ", e["nameEn"].lower()))
    return entries


def _extract_bd_estate_name(name_en: str, name_zh: str) -> tuple[str, str]:
    """Extract base private estate name from a BD tower name (e.g. 'TAIKOO SHING BLOCK 1' -> 'TAIKOO SHING')."""
    en = clean_text(name_en)
    zh = clean_text(name_zh)
    if not en:
        return "", ""

    # Common multi-block patterns in BD English names
    patterns = [
        r"\s+(?:TOWER|BLOCK|BLK|COURT|WING|HOUSE|MANSION|PHASE|STAGE|SECTION|SITE)\s+[A-Z0-9].*$",
        r"\s+\([A-Z0-9\s\-]+\)$",
        r"\s+NO\.?\s*\d+.*$",
        r",\s*(?:TOWER|BLOCK|BLK|PHASE|STAGE).*$",
    ]
    base_en = en
    for pat in patterns:
        candidate = re.sub(pat, "", base_en, flags=re.IGNORECASE).strip(" ,-–—")
        if candidate and len(candidate) >= 4:
            base_en = candidate

    base_zh = zh
    if base_zh:
        base_zh = re.sub(r"[\s　]*(?:第?[0-9A-Za-z一二三四五六七八九十百]+[座幢期閣樓館]|[\(（][^\)）]+[\)）]).*$", "", base_zh).strip()

    return base_en, base_zh


def _is_valid_auto_estate_name(name_en: str) -> bool:
    norm = normalize_name_key(name_en)
    if len(norm) < 5:
        return False
    if norm in _GENERIC_ESTATE_STOPWORDS:
        return False
    if _PUBLIC_HOUSING_RE.search(norm):
        return False
    if _STREET_SUFFIX_RE.search(norm):
        return False
    # Reject purely numeric or lot/DD references
    if re.match(r"^(DD\s*\d+|LOT\s*\d+|IL\s*\d+|KIL\s*\d+|NKIL\s*\d+|STTL\s*\d+|TMTL\s*\d+|\d+)", norm):
        return False
    # Reject generic single-word names like "BLOCK" or "TOWER"
    if len(norm.split()) == 1 and len(norm) < 7:
        return False
    return True


def _build_private_estate_entries(
    catalogs: dict[str, Any],
    bd_index: _BdIndex,
    public_entries: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    used_slugs: set[str] = set()
    claimed_en_keys: set[str] = set()
    claimed_zh_keys: set[str] = set()
    claimed_bd_ids: set[str] = set()

    # Record public housing names so auto-discovery never duplicates a public housing estate/court
    public_en_keys = {normalize_name_key(e["nameEn"]) for e in public_entries if e["nameEn"]}
    public_zh_keys = {normalize_zh_key(e["nameZh"]) for e in public_entries if e["nameZh"]}

    # 1. All Centaline CCI Constituent Estates (150 popular HK private estates via DATA.GOV.HK)
    for row in catalogs.get("cci", []):
        name_en = clean_text(row.get("e_estate"))
        name_zh = clean_text(row.get("c_estate"))
        if not name_en and not name_zh:
            continue
        addr_en = clean_text(row.get("pe_addr"))
        addr_zh = clean_text(row.get("pc_addr"))
        dev_en = clean_text(row.get("pe_dev"))
        dev_zh = clean_text(row.get("pc_dev"))
        min_op_year = _safe_int((row.get("min_opdate") or "")[:4])
        max_op_year = _safe_int((row.get("max_opdate") or "")[:4])
        cci_blg_count = _safe_int(row.get("blgcount"))

        dist_hint = normalize_district_en("", fallback_address=f"{addr_zh} {addr_en}")
        bd_blocks = bd_index.match_estate(
            name_en,
            name_zh,
            addr_en=addr_en,
            addr_zh=addr_zh,
            district_en=dist_hint,
        )
        # Retry without district hint if hint was too narrow
        if not bd_blocks and dist_hint:
            bd_blocks = bd_index.match_estate(name_en, name_zh, addr_en=addr_en, addr_zh=addr_zh)

        dist_en = dist_hint
        if bd_blocks:
            dist_counts = Counter(b["districtEn"] for b in bd_blocks if b["districtEn"])
            if dist_counts:
                dist_en = dist_counts.most_common(1)[0][0]

        valid_pts = [(b["lat"], b["lng"]) for b in bd_blocks if _valid_hk_coords(b["lat"], b["lng"])]
        lat = sum(p[0] for p in valid_pts) / len(valid_pts) if valid_pts else None
        lng = sum(p[1] for p in valid_pts) / len(valid_pts) if valid_pts else None

        bd_years = [b["permitYear"] for b in bd_blocks if b["permitYear"] is not None]
        year_min = min(bd_years) if bd_years else min_op_year
        year_max = max(bd_years) if bd_years else max_op_year
        heights = [b["heightMeters"] for b in bd_blocks if b["heightMeters"] is not None]
        max_height = max(heights) if heights else None
        tower_count = sum(1 for b in bd_blocks if b["buildingType"] == "Tower")

        slug = _unique_slug(name_en or name_zh, used_slugs)
        entries.append(
            {
                "slug": slug,
                "isCci": True,
                "nameEn": name_en or name_zh,
                "nameZh": name_zh,
                "districtEn": dist_en,
                "addressEn": addr_en or (bd_blocks[0]["addressEn"] if bd_blocks else ""),
                "addressZh": addr_zh or (bd_blocks[0]["addressZh"] if bd_blocks else ""),
                "developerEn": dev_en,
                "developerZh": dev_zh,
                "yearMin": year_min,
                "yearMax": year_max,
                "cciYearMin": min_op_year,
                "cciYearMax": max_op_year,
                "blockCount": tower_count or len(bd_blocks) or cci_blg_count,
                "cciBlockCount": cci_blg_count,
                "maxHeightMeters": max_height,
                "lat": lat,
                "lng": lng,
                "bdBlocks": bd_blocks,
            }
        )
        claimed_en_keys.add(normalize_name_key(name_en))
        if name_zh:
            claimed_zh_keys.add(normalize_zh_key(name_zh))
        for b in bd_blocks:
            claimed_bd_ids.add(b["id"])

    # 2. Additional Major Multi-Block High-Rise Private Residential Estates from BD (>=4 dated towers, >=45m)
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    zh_votes: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    en_display: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)

    for b in bd_index.rows:
        if b["usageEn"] != "Residential/Composite":
            continue
        if b["buildingType"] != "Tower":
            continue
        if b["permitYear"] is None:
            continue
        if not b["nameEn"] or not b["districtEn"]:
            continue
        base_en, base_zh = _extract_bd_estate_name(b["nameEn"], b["nameZh"])
        if not _is_valid_auto_estate_name(base_en):
            continue
        key = (b["districtEn"], normalize_name_key(base_en))
        groups[key].append(b)
        en_display[key][base_en] += 1
        if base_zh and len(base_zh) >= 2:
            zh_votes[key][base_zh] += 1

    extra_candidates: list[dict[str, Any]] = []
    for (dist_en, norm_en), blocks in groups.items():
        if len(blocks) < 4:
            continue
        heights = [b["heightMeters"] for b in blocks if b["heightMeters"] is not None]
        max_h = max(heights) if heights else 0.0
        if max_h < 45.0:
            continue

        # Deduplicate against CCI and public housing
        if norm_en in claimed_en_keys or norm_en in public_en_keys:
            continue
        # Also skip if >40% of its BD records are already covered by a CCI estate
        overlap = sum(1 for b in blocks if b["id"] in claimed_bd_ids)
        if overlap / len(blocks) > 0.4:
            continue

        disp_en = en_display[(dist_en, norm_en)].most_common(1)[0][0]
        disp_zh = zh_votes[(dist_en, norm_en)].most_common(1)[0][0] if zh_votes[(dist_en, norm_en)] else ""
        norm_zh = normalize_zh_key(disp_zh)
        if norm_zh and (norm_zh in claimed_zh_keys or norm_zh in public_zh_keys):
            continue
        # Skip public-housing-like Chinese suffixes (邨 / 居屋) if not private
        if disp_zh.endswith("邨") and not any(w in norm_en for w in ("VILLAGE", "CHUEN", "VILLA")):
            continue

        blocks.sort(key=lambda r: (r["permitYear"] or 9999, r["nameEn"]))
        valid_pts = [(b["lat"], b["lng"]) for b in blocks if _valid_hk_coords(b["lat"], b["lng"])]
        lat = sum(p[0] for p in valid_pts) / len(valid_pts) if valid_pts else None
        lng = sum(p[1] for p in valid_pts) / len(valid_pts) if valid_pts else None
        years = [b["permitYear"] for b in blocks if b["permitYear"] is not None]

        extra_candidates.append(
            {
                "isCci": False,
                "nameEn": disp_en.title() if disp_en.isupper() else disp_en,
                "nameZh": disp_zh,
                "districtEn": dist_en,
                "addressEn": blocks[0]["addressEn"],
                "addressZh": blocks[0]["addressZh"],
                "developerEn": "",
                "developerZh": "",
                "yearMin": min(years) if years else None,
                "yearMax": max(years) if years else None,
                "cciYearMin": None,
                "cciYearMax": None,
                "blockCount": len(blocks),
                "cciBlockCount": None,
                "maxHeightMeters": round(max_h, 1),
                "lat": lat,
                "lng": lng,
                "bdBlocks": blocks,
            }
        )

    extra_candidates.sort(key=lambda e: (-e["blockCount"], -(e["maxHeightMeters"] or 0.0), e["nameEn"].lower()))

    for cand in extra_candidates:
        cand["slug"] = _unique_slug(cand["nameEn"], used_slugs, suffix=cand["districtEn"] or "")
        entries.append(cand)

    entries.sort(key=lambda e: (0 if e["isCci"] else 1, e["districtEn"] or "ZZZ", e["nameEn"].lower()))
    return entries


# ---------------------------------------------------------------------------
# Shared HTML layout & styling (light editorial theme matching hkbtl.kcth.dev)
# ---------------------------------------------------------------------------

_SHARED_CSS = """
:root{
  --bg:#f4f7fb;--surface:#ffffff;--surface-alt:#f8fafc;--border:#e2e8f0;
  --text:#0f172a;--muted:#475569;--subtle:#64748b;--accent:#0284c7;--accent-hover:#0369a1;
  --accent-soft:#e0f2fe;--badge-cci:#fef3c7;--badge-cci-text:#92400e;
  --badge-pub:#dcfce7;--badge-pub-text:#166534;--badge-tps:#ede9fe;--badge-tps-text:#5b21b6;
  --radius:12px;--shadow:0 1px 3px rgba(15,23,42,.06),0 1px 2px rgba(15,23,42,.04);
}
*{box-sizing:border-box}
html,body{margin:0;padding:0;background:var(--bg);color:var(--text);font-family:'Inter','Noto Sans TC',system-ui,-apple-system,sans-serif;line-height:1.6;-webkit-font-smoothing:antialiased}
a{color:var(--accent);text-decoration:none}
a:hover{color:var(--accent-hover);text-decoration:underline}
.topbar{position:sticky;top:0;z-index:20;background:rgba(255,255,255,.92);backdrop-filter:blur(10px);border-bottom:1px solid var(--border)}
.topbar-inner{max-width:1080px;margin:0 auto;padding:12px 20px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.brand{font-weight:700;font-size:15px;color:var(--text);display:flex;align-items:center;gap:8px;letter-spacing:-.01em}
.brand:hover{text-decoration:none;color:var(--accent)}
.brand-sub{font-weight:500;color:var(--muted);font-size:13px}
.nav-links{display:flex;align-items:center;gap:14px;font-size:13.5px;flex-wrap:wrap}
.btn-primary{display:inline-flex;align-items:center;gap:6px;background:var(--accent);color:#fff !important;padding:7px 14px;border-radius:8px;font-weight:600;font-size:13.5px;text-decoration:none !important;transition:background .15s}
.btn-primary:hover{background:var(--accent-hover)}
.btn-secondary{display:inline-flex;align-items:center;gap:6px;background:var(--surface);color:var(--text) !important;border:1px solid var(--border);padding:7px 14px;border-radius:8px;font-weight:600;font-size:13.5px;text-decoration:none !important}
.btn-secondary:hover{border-color:var(--accent);color:var(--accent) !important}
.wrap{max-width:1080px;margin:0 auto;padding:24px 20px 56px}
.breadcrumbs{font-size:13px;color:var(--subtle);margin-bottom:12px;display:flex;gap:6px;flex-wrap:wrap;align-items:center}
.hero{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);padding:24px;box-shadow:var(--shadow);margin-bottom:20px}
.hero-top{display:flex;align-items:flex-start;justify-content:space-between;gap:16px;flex-wrap:wrap}
.hero h1{margin:0 0 6px;font-size:clamp(22px,3vw,30px);line-height:1.25;letter-spacing:-.02em}
.hero .zh-title{font-size:clamp(18px,2.4vw,24px);color:var(--muted);font-weight:600;margin:0 0 10px}
.hero p.lead{margin:8px 0 0;color:var(--muted);font-size:15px;max-width:780px}
.badges{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px}
.badge{display:inline-block;font-size:12px;font-weight:600;padding:3px 9px;border-radius:999px;background:var(--accent-soft);color:#0369a1}
.badge-cci{background:var(--badge-cci);color:var(--badge-cci-text)}
.badge-pub{background:var(--badge-pub);color:var(--badge-pub-text)}
.badge-tps{background:var(--badge-tps);color:var(--badge-tps-text)}
.kpi-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin:20px 0}
.kpi{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);padding:14px 16px;box-shadow:var(--shadow)}
.kpi-label{font-size:12px;color:var(--subtle);font-weight:500}
.kpi-val{font-size:20px;font-weight:700;margin-top:4px;font-variant-numeric:tabular-nums;color:var(--text)}
.kpi-sub{font-size:12px;color:var(--muted);margin-top:2px}
.card{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);padding:20px 22px;box-shadow:var(--shadow);margin-bottom:18px}
.card h2{margin:0 0 12px;font-size:18px;letter-spacing:-.01em}
.card h3{margin:16px 0 8px;font-size:15px;color:var(--muted)}
.meta-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:10px 20px;font-size:14px}
.meta-item{display:flex;flex-direction:column;padding:6px 0;border-bottom:1px solid #f1f5f9}
.meta-k{font-size:12px;color:var(--subtle);font-weight:500}
.meta-v{color:var(--text);font-weight:500;margin-top:2px}
.table-wrap{overflow-x:auto}
table{width:100%;border-collapse:collapse;font-size:13.5px}
th,td{padding:9px 10px;text-align:left;border-bottom:1px solid var(--border);vertical-align:top}
th{font-size:12px;text-transform:uppercase;letter-spacing:.03em;color:var(--subtle);background:var(--surface-alt);font-weight:600;white-space:nowrap}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
tr:last-child td{border-bottom:none}
.bar-list{display:flex;flex-direction:column;gap:8px}
.bar-row{display:grid;grid-template-columns:72px 1fr 68px;align-items:center;gap:10px;font-size:13px}
.bar-track{background:#e2e8f0;border-radius:6px;height:14px;overflow:hidden}
.bar-fill{background:linear-gradient(90deg,#0284c7,#38bdf8);height:100%;border-radius:6px}
.chip-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:10px}
.chip-card{display:block;background:var(--surface-alt);border:1px solid var(--border);border-radius:10px;padding:11px 13px;color:var(--text);transition:border-color .15s,background .15s}
.chip-card:hover{border-color:var(--accent);background:#fff;text-decoration:none}
.chip-title{font-weight:600;font-size:14px;color:var(--text)}
.chip-sub{font-size:12.5px;color:var(--muted);margin-top:2px}
.chip-meta{font-size:11.5px;color:var(--subtle);margin-top:4px;font-variant-numeric:tabular-nums}
.block-tags{display:flex;flex-wrap:wrap;gap:6px}
.block-tag{background:var(--surface-alt);border:1px solid var(--border);border-radius:6px;padding:4px 9px;font-size:13px}
.note-box{background:#f8fafc;border-left:3px solid var(--accent);padding:12px 14px;border-radius:0 8px 8px 0;font-size:13.5px;color:var(--muted);margin-top:12px}
.filter-bar{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:16px}
.filter-input{flex:1;min-width:240px;padding:10px 14px;border:1px solid var(--border);border-radius:8px;font-size:14px;font-family:inherit;background:#fff;color:var(--text)}
.filter-input:focus{outline:none;border-color:var(--accent);box-shadow:0 0 0 3px rgba(2,132,199,.15)}
.footer{margin-top:36px;padding-top:18px;border-top:1px solid var(--border);font-size:12.5px;color:var(--subtle);display:flex;justify-content:space-between;flex-wrap:wrap;gap:10px}
@media(max-width:640px){.hero{padding:18px}.card{padding:16px}.topbar-inner{padding:10px 14px}.wrap{padding:16px 14px 40px}}
"""


def _render_page(
    *,
    title: str,
    description: str,
    canonical_path: str,
    body_html: str,
    json_ld: dict[str, Any] | None = None,
    extra_script: str = "",
) -> str:
    canonical_url = f"{SITE_ORIGIN}{canonical_path}"
    ld_tag = _json_ld_script(json_ld) if json_ld else ""
    return f"""<!doctype html>
<html lang="zh-HK">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{_esc(title)}</title>
  <meta name="description" content="{_esc(description)}" />
  <link rel="canonical" href="{_esc(canonical_url)}" />
  <meta property="og:type" content="article" />
  <meta property="og:site_name" content="Hong Kong Building Timeline · 香港樓宇時光機" />
  <meta property="og:title" content="{_esc(title)}" />
  <meta property="og:description" content="{_esc(description)}" />
  <meta property="og:url" content="{_esc(canonical_url)}" />
  <meta property="og:image" content="{SITE_ORIGIN}/og-image.png" />
  <meta name="twitter:card" content="summary_large_image" />
  <meta name="twitter:title" content="{_esc(title)}" />
  <meta name="twitter:description" content="{_esc(description)}" />
  <meta name="twitter:image" content="{SITE_ORIGIN}/og-image.png" />
  <link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Cdefs%3E%3ClinearGradient id='g' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0' stop-color='%23F05252'/%3E%3Cstop offset='0.45' stop-color='%23FDE047'/%3E%3Cstop offset='0.78' stop-color='%2322D3EE'/%3E%3Cstop offset='1' stop-color='%233B82F6'/%3E%3C/linearGradient%3E%3C/defs%3E%3Crect width='32' height='32' rx='8' fill='%23080D14'/%3E%3Crect x='6' y='15' width='5' height='12' rx='1' fill='%23F97316'/%3E%3Crect x='13' y='7' width='6' height='20' rx='1' fill='url(%23g)'/%3E%3Crect x='21' y='12' width='5' height='15' rx='1' fill='%2338BDF8'/%3E%3C/svg%3E" />
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Noto+Sans+TC:wght@400;500;600;700&display=swap" rel="stylesheet" />
  <style>{_SHARED_CSS}</style>
  {ld_tag}
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <a class="brand" href="/">香港樓宇時光機 <span class="brand-sub">· Hong Kong Building Timeline</span></a>
      <nav class="nav-links" aria-label="Primary">
        <a href="/directory.html">Directory 索引</a>
        <a href="/llms.txt">llms.txt</a>
        <a class="btn-primary" href="/">Interactive 3D Map 3D 地圖 →</a>
      </nav>
    </div>
  </header>
  <main class="wrap">
    {body_html}
    <footer class="footer">
      <div>Data: HKSAR Open Data (Buildings Dept · Lands Dept · RVD · Land Registry · Housing Authority · HKHS).</div>
      <div><a href="/">3D Map</a> · <a href="/directory.html">Full Directory</a> · <a href="/llms.txt">llms.txt</a> · <a href="/sitemap.xml">Sitemap</a></div>
    </footer>
  </main>
  {extra_script}
</body>
</html>
"""


def _render_rvd_market_card(market_stats: dict[str, Any] | None, rvd_region_key: str, region_zh: str) -> str:
    if not market_stats:
        return ""
    latest = market_stats.get("latest") or {}
    dom = (latest.get("domestic") or {}).get(rvd_region_key)
    if not dom:
        return ""
    month = latest.get("month") or market_stats.get("latestMonth") or ""
    rows_html: list[str] = []
    for cls_code, label_en, label_zh in RVD_CLASSES:
        info = dom.get(cls_code)
        if not info:
            continue
        price_psf = _fmt_hkd(info.get("pricePsf"))
        rent_psf = f"HK${info['rentPsf']:.1f}" if info.get("rentPsf") is not None else "—"
        yld = f"{info['yieldPct']:.1f}%" if info.get("yieldPct") is not None else "—"
        yoy = f"{info['yoyPct']:+.1f}%" if info.get("yoyPct") is not None else "—"
        rows_html.append(
            f"<tr><td><strong>{_esc(label_en)}</strong><br><span style='color:var(--subtle);font-size:12px'>{_esc(label_zh)}</span></td>"
            f"<td class='num'>{_esc(price_psf)}</td>"
            f"<td class='num'>{_esc(rent_psf)}</td>"
            f"<td class='num'>{_esc(yld)}</td>"
            f"<td class='num'>{_esc(yoy)}</td></tr>"
        )
    if not rows_html:
        return ""
    return f"""
    <section class="card">
      <h2>Official Regional Property Market Reference · 官方分區物業市場參考 ({_esc(rvd_region_key)} · {_esc(region_zh)})</h2>
      <p style="margin:0 0 12px;font-size:13.5px;color:var(--muted)">
        Rating &amp; Valuation Department (RVD) private domestic market averages as of <strong>{_esc(month)}</strong>.
        Regional reference only — not estate- or unit-specific transaction prices.
        （差餉物業估價署分區私人住宅平均參考，非個別屋苑或單位成交價。）
      </p>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Class / Saleable Area 面積類別</th>
              <th class="num">Avg Price / ft² 平均呎價</th>
              <th class="num">Avg Rent / ft² 平均呎租</th>
              <th class="num">Yield 回報率</th>
              <th class="num">YoY 按年</th>
            </tr>
          </thead>
          <tbody>{''.join(rows_html)}</tbody>
        </table>
      </div>
    </section>
    """


def _render_bd_blocks_table(blocks: list[dict[str, Any]], *, max_rows: int = 120) -> str:
    if not blocks:
        return ""
    shown = blocks[:max_rows]
    rows: list[str] = []
    for b in shown:
        label_en = b["nameEn"] or b["addressEn"] or f"Block {b['id']}"
        label_zh = b["nameZh"] or ""
        former_html = ""
        if b["formerNames"]:
            fn_labels = [
                f"{fn.get('nameEn') or ''} {fn.get('nameZh') or ''}".strip()
                for fn in b["formerNames"][:2]
                if fn.get("nameEn") or fn.get("nameZh")
            ]
            if fn_labels:
                former_html = f"<div style='font-size:12px;color:var(--subtle)'>Formerly 前稱: {_esc('; '.join(fn_labels))}</div>"
        year_str = str(b["permitYear"]) if b["permitYear"] is not None else "—"
        permit_date = b["permitDate"] or "—"
        permit_no = b["permitNumber"] or "—"
        height_str = f"{b['heightMeters']:.1f} m" if b["heightMeters"] is not None else "—"
        storeys_str = str(b["storeys"]) if b["storeys"] is not None else "—"
        link = _map_link(lat=b["lat"], lng=b["lng"], zoom=17.5, pitch=55, building=b["id"])
        zh_sub = f"<br><span style='color:var(--muted)'>{_esc(label_zh)}</span>" if label_zh else ""
        rows.append(
            f"<tr>"
            f"<td><strong>{_esc(label_en)}</strong>{zh_sub}{former_html}</td>"
            f"<td class='num'><strong>{_esc(year_str)}</strong><br><span style='font-size:11.5px;color:var(--subtle)'>{_esc(permit_date)}</span></td>"
            f"<td>{_esc(permit_no)}</td>"
            f"<td class='num'>{_esc(height_str)}</td>"
            f"<td class='num'>{_esc(storeys_str)}</td>"
            f"<td class='num'><a href='{_esc(link)}'>3D Map →</a></td>"
            f"</tr>"
        )
    overflow_note = (
        f"<p style='font-size:12.5px;color:var(--subtle);margin:10px 0 0'>Showing {len(shown)} of {len(blocks)} matched Buildings Department records.</p>"
        if len(blocks) > max_rows
        else ""
    )
    return f"""
    <section class="card">
      <h2>Buildings Department Occupation Permit Records · 屋宇署入伙紙及建築高度紀錄 ({len(blocks)})</h2>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Block / Tower 座別</th>
              <th class="num">Permit Year 入伙年份</th>
              <th>Permit No. 入伙紙編號</th>
              <th class="num">Height 高度</th>
              <th class="num">Storeys 層數</th>
              <th class="num">3D View</th>
            </tr>
          </thead>
          <tbody>{''.join(rows)}</tbody>
        </table>
      </div>
      {overflow_note}
    </section>
    """


def _fmt_year_span(y_min: int | None, y_max: int | None) -> str:
    if y_min and y_max and y_min != y_max:
        return f"{y_min}–{y_max}"
    if y_min:
        return str(y_min)
    return "—"


def _chip_sub_html(name_zh: str) -> str:
    return f"<div class='chip-sub'>{_esc(name_zh)}</div>" if name_zh else ""


# ---------------------------------------------------------------------------
# Page renderers: District, Private Estate, Public Housing, Directory
# ---------------------------------------------------------------------------

def _render_district_page(
    dist_en: str,
    dist_stat: dict[str, Any],
    dist_records: list[dict[str, Any]],
    private_estates: list[dict[str, Any]],
    public_estates: list[dict[str, Any]],
    market_stats: dict[str, Any] | None,
    latest_year: int,
) -> str:
    meta = DISTRICT_META[dist_en]
    dist_zh = meta["districtZh"]
    region_en = meta["regionEn"]
    region_zh = meta["regionZh"]
    slug = slugify(dist_en)
    canonical = f"/districts/{slug}.html"

    dated = [r for r in dist_records if r["permitYear"] is not None]
    years = [r["permitYear"] for r in dated]
    min_y = min(years) if years else None
    max_y = max(years) if years else None
    median_y = dist_stat.get("medianYear")
    median_age = (latest_year - median_y) if isinstance(median_y, int) else None
    center_lat = dist_stat.get("centerLat")
    center_lng = dist_stat.get("centerLng")
    map_url = _map_link(district=dist_en, lat=center_lat, lng=center_lng, zoom=14.2, pitch=45)

    # Decade breakdown
    decade_counts: Counter[int] = Counter()
    for y in years:
        decade_counts[(y // 10) * 10] += 1
    decades_sorted = sorted(decade_counts.items())
    max_dec = max((c for _, c in decades_sorted), default=1)
    decade_bars = "".join(
        f"<div class='bar-row'><span>{d}s</span>"
        f"<div class='bar-track'><div class='bar-fill' style='width:{max(2, round(c / max_dec * 100))}%'></div></div>"
        f"<span style='text-align:right;font-variant-numeric:tabular-nums'>{c:,}</span></div>"
        for d, c in decades_sorted
    )

    # Oldest 10 and tallest 10 buildings in district
    named_dated = [r for r in dated if r["nameEn"] or r["nameZh"]]
    oldest = sorted(named_dated, key=lambda r: (r["permitYear"], r["nameEn"] or r["nameZh"]))[:10]
    tallest = sorted(
        [r for r in named_dated if r["heightMeters"] is not None],
        key=lambda r: (-r["heightMeters"], r["permitYear"] or 9999),
    )[:10]

    def _landmark_rows(items: list[dict[str, Any]]) -> str:
        out = []
        for r in items:
            nm = r["nameEn"] or r["nameZh"]
            zh = r["nameZh"] if r["nameEn"] and r["nameZh"] else ""
            zh_span = f" · <span style='color:var(--muted)'>{_esc(zh)}</span>" if zh else ""
            h_s = f"{r['heightMeters']:.1f} m" if r["heightMeters"] is not None else "—"
            link = _map_link(lat=r["lat"], lng=r["lng"], zoom=17.5, pitch=55, building=r["id"])
            out.append(
                f"<tr><td><strong>{_esc(nm)}</strong>{zh_span}</td>"
                f"<td class='num'>{r['permitYear'] or '—'}</td>"
                f"<td class='num'>{h_s}</td>"
                f"<td class='num'><a href='{_esc(link)}'>3D Map →</a></td></tr>"
            )
        return "".join(out)

    priv_chip_list: list[str] = []
    for e in private_estates:
        yr_str = _fmt_year_span(e["yearMin"], e["yearMax"])
        blk_str = f" · {e['blockCount']} blocks" if e["blockCount"] else ""
        cci_str = "CCI · " if e["isCci"] else ""
        priv_chip_list.append(
            f"<a class='chip-card' href='/estates/{_esc(e['slug'])}.html'>"
            f"<div class='chip-title'>{_esc(e['nameEn'])}</div>"
            f"{_chip_sub_html(e['nameZh'])}"
            f"<div class='chip-meta'>{cci_str}{yr_str}{blk_str}</div></a>"
        )
    priv_chips = "".join(priv_chip_list)

    pub_chip_list: list[str] = []
    for e in public_estates:
        flats_str = f" · {e['flatCount']:,} flats" if e["flatCount"] else ""
        pub_chip_list.append(
            f"<a class='chip-card' href='/public-housing/{_esc(e['slug'])}.html'>"
            f"<div class='chip-title'>{_esc(e['nameEn'])}</div>"
            f"{_chip_sub_html(e['nameZh'])}"
            f"<div class='chip-meta'>{_esc(e['schemeZh'])} · {e['year'] or '—'}{flats_str}</div></a>"
        )
    pub_chips = "".join(pub_chip_list)

    other_districts = "".join(
        f"<a class='block-tag' href='/districts/{slugify(en)}.html'>{_esc(en)} {_esc(zh)}</a>"
        for en, zh, *_ in OFFICIAL_DISTRICTS
        if en != dist_en
    )

    title = f"{dist_en} ({dist_zh}) Building Ages, Estates & Public Housing | Hong Kong Building Timeline"
    desc = (
        f"Explore {dist_stat.get('total', len(dist_records)):,} Buildings Department records in {dist_en} ({dist_zh}), "
        f"{region_en} (median permit year {median_y or 'N/A'}), {len(private_estates)} featured private estates, "
        f"{len(public_estates)} public housing estates/courts, and official RVD market averages."
    )

    json_ld = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "AdministrativeArea",
                "name": f"{dist_en} ({dist_zh})",
                "alternateName": [dist_en, dist_zh],
                "url": f"{SITE_ORIGIN}{canonical}",
                "containedInPlace": {"@type": "AdministrativeArea", "name": f"{region_en}, Hong Kong"},
                **(
                    {"geo": {"@type": "GeoCoordinates", "latitude": round(center_lat, 5), "longitude": round(center_lng, 5)}}
                    if _valid_hk_coords(center_lat, center_lng)
                    else {}
                ),
            },
            {
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "Home", "item": f"{SITE_ORIGIN}/"},
                    {"@type": "ListItem", "position": 2, "name": "Directory", "item": f"{SITE_ORIGIN}/directory.html"},
                    {"@type": "ListItem", "position": 3, "name": f"{dist_en} {dist_zh}", "item": f"{SITE_ORIGIN}{canonical}"},
                ],
            },
        ],
    }

    body = f"""
    <nav class="breadcrumbs" aria-label="Breadcrumb">
      <a href="/">Home 主頁</a> / <a href="/directory.html">Directory 索引</a> / <span>{_esc(dist_en)} {_esc(dist_zh)}</span>
    </nav>
    <section class="hero">
      <div class="hero-top">
        <div>
          <div class="badges">
            <span class="badge">{_esc(region_en)} · {_esc(region_zh)}</span>
            <span class="badge">Official District · 香港十八區</span>
          </div>
          <h1>{_esc(dist_en)} Building Ages &amp; Estates</h1>
          <div class="zh-title">{_esc(dist_zh)} 樓宇樓齡、主要屋苑及公共房屋</div>
          <p class="lead">
            Official Buildings Department occupation permit records ({min_y or '—'}–{max_y or '—'}), Lands Department 3D building heights,
            featured private estates, public housing estates/courts, and RVD regional market statistics for {_esc(dist_en)} ({_esc(dist_zh)}).
          </p>
        </div>
        <a class="btn-primary" href="{_esc(map_url)}">Explore {_esc(dist_en)} in 3D Map →</a>
      </div>
    </section>

    <section class="kpi-grid" aria-label="Key District Statistics">
      <div class="kpi"><div class="kpi-label">BD Building Records 屋宇署紀錄</div><div class="kpi-val">{dist_stat.get('total', len(dist_records)):,}</div><div class="kpi-sub">{dist_stat.get('dated', len(dated)):,} dated 有年份</div></div>
      <div class="kpi"><div class="kpi-label">Median Permit Year 入伙中位年份</div><div class="kpi-val">{median_y or '—'}</div><div class="kpi-sub">{f'~{median_age} yrs median age' if median_age is not None else '—'}</div></div>
      <div class="kpi"><div class="kpi-label">Featured Private Estates 主要屋苑</div><div class="kpi-val">{len(private_estates)}</div><div class="kpi-sub">CCI &amp; multi-block estates</div></div>
      <div class="kpi"><div class="kpi-label">Public Housing 公共房屋</div><div class="kpi-val">{len(public_estates)}</div><div class="kpi-sub">HA PRH · HOS · HKHS</div></div>
    </section>

    <section class="card">
      <h2>Building Permits by Decade · 各年代落成樓宇分布</h2>
      <div class="bar-list">{decade_bars}</div>
    </section>

    {_render_rvd_market_card(market_stats, meta['rvdRegion'], region_zh)}

    {f'''<section class="card">
      <h2>Featured Private Estates in {_esc(dist_en)} · {_esc(dist_zh)}主要私人屋苑 ({len(private_estates)})</h2>
      <div class="chip-grid">{priv_chips}</div>
    </section>''' if private_estates else ''}

    {f'''<section class="card">
      <h2>Public Housing Estates &amp; Courts in {_esc(dist_en)} · {_esc(dist_zh)}公共屋邨及居屋 ({len(public_estates)})</h2>
      <div class="chip-grid">{pub_chips}</div>
    </section>''' if public_estates else ''}

    <section class="card">
      <h2>Tallest &amp; Oldest Recorded Buildings · 區內最高及最早入伙紀錄樓宇</h2>
      <h3>Tallest Buildings (LandsD 3D Height) · 最高建築</h3>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Building 樓宇名稱</th><th class="num">Permit Year 年份</th><th class="num">Height 高度</th><th class="num">3D Map</th></tr></thead>
          <tbody>{_landmark_rows(tallest)}</tbody>
        </table>
      </div>
      <h3>Earliest Surviving Occupation Permits · 最早現存入伙紙紀錄</h3>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Building 樓宇名稱</th><th class="num">Permit Year 年份</th><th class="num">Height 高度</th><th class="num">3D Map</th></tr></thead>
          <tbody>{_landmark_rows(oldest)}</tbody>
        </table>
      </div>
    </section>

    <section class="card">
      <h2>Other Hong Kong Districts · 瀏覽其他地區</h2>
      <div class="block-tags">{other_districts}</div>
    </section>
    """
    return _render_page(title=title, description=desc, canonical_path=canonical, body_html=body, json_ld=json_ld)


def _render_private_estate_page(
    estate: dict[str, Any],
    market_stats: dict[str, Any] | None,
    latest_year: int,
    nearby_estates: list[dict[str, Any]],
) -> str:
    slug = estate["slug"]
    canonical = f"/estates/{slug}.html"
    name_en = estate["nameEn"]
    name_zh = estate["nameZh"]
    dist_en = estate["districtEn"]
    dist_meta = DISTRICT_META.get(dist_en) if dist_en else None
    dist_zh = dist_meta["districtZh"] if dist_meta else ""
    region_en = dist_meta["regionEn"] if dist_meta else "Hong Kong"
    region_zh = dist_meta["regionZh"] if dist_meta else "香港"

    y_min = estate["yearMin"]
    y_max = estate["yearMax"]
    if y_min and y_max and y_min != y_max:
        year_range = f"{y_min}–{y_max}"
        age_str = f"{latest_year - y_max}–{latest_year - y_min} yrs"
    elif y_min:
        year_range = str(y_min)
        age_str = f"~{latest_year - y_min} yrs"
    else:
        year_range = "—"
        age_str = "—"

    first_bd_id = estate["bdBlocks"][0]["id"] if estate["bdBlocks"] else None
    map_url = _map_link(
        lat=estate["lat"],
        lng=estate["lng"],
        zoom=16.5,
        pitch=52,
        building=first_bd_id if len(estate["bdBlocks"]) == 1 else None,
        district=dist_en if not _valid_hk_coords(estate["lat"], estate["lng"]) else None,
    )

    title_pair = f"{name_en} ({name_zh})" if name_zh else name_en
    title = f"{title_pair} — Building Age, Blocks & 3D Map | Hong Kong Building Timeline"
    dist_zh_part = f" ({dist_zh})" if dist_zh else ""
    height_part = f", up to {estate['maxHeightMeters']:.1f} m tall" if estate["maxHeightMeters"] else ""
    desc = (
        f"{title_pair} in {dist_en or 'Hong Kong'}{dist_zh_part}: "
        f"occupation permit year {year_range}, {estate['blockCount'] or 'multiple'} blocks{height_part}. "
        f"View official Buildings Department permit records, 3D building heights, and RVD regional market averages."
    )

    json_ld = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "ApartmentComplex",
                "name": title_pair,
                "alternateName": [x for x in (name_en, name_zh) if x],
                "url": f"{SITE_ORIGIN}{canonical}",
                "address": {
                    "@type": "PostalAddress",
                    "streetAddress": estate["addressEn"] or estate["addressZh"] or (dist_en or "Hong Kong"),
                    "addressLocality": dist_en or "Hong Kong",
                    "addressRegion": region_en,
                    "addressCountry": "HK",
                },
                **(
                    {"geo": {"@type": "GeoCoordinates", "latitude": round(estate["lat"], 5), "longitude": round(estate["lng"], 5)}}
                    if _valid_hk_coords(estate["lat"], estate["lng"])
                    else {}
                ),
            },
            {
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "Home", "item": f"{SITE_ORIGIN}/"},
                    {"@type": "ListItem", "position": 2, "name": "Directory", "item": f"{SITE_ORIGIN}/directory.html"},
                    *(
                        [{"@type": "ListItem", "position": 3, "name": f"{dist_en} {dist_zh}", "item": f"{SITE_ORIGIN}/districts/{slugify(dist_en)}.html"}]
                        if dist_en
                        else []
                    ),
                    {
                        "@type": "ListItem",
                        "position": 4 if dist_en else 3,
                        "name": title_pair,
                        "item": f"{SITE_ORIGIN}{canonical}",
                    },
                ],
            },
        ],
    }

    badges = ["<span class='badge'>Private Residential Estate · 私人屋苑</span>"]
    if estate["isCci"]:
        badges.append("<span class='badge badge-cci'>Centaline CCI Constituent · 中原城市領先指數成份屋苑</span>")
    if dist_en:
        badges.append(f"<span class='badge'>{_esc(dist_en)} · {_esc(dist_zh)}</span>")

    meta_items: list[tuple[str, str]] = []
    if estate["addressEn"] or estate["addressZh"]:
        addr_disp = " / ".join(x for x in (estate["addressEn"], estate["addressZh"]) if x)
        meta_items.append(("Address 地址", addr_disp))
    if dist_en:
        meta_items.append(("District 地區", f"{dist_en} · {dist_zh} ({region_en})"))
    if estate["developerEn"] or estate["developerZh"]:
        dev_disp = " / ".join(x for x in (estate["developerEn"], estate["developerZh"]) if x)
        meta_items.append(("Developer 發展商 (DATA.GOV.HK CCI)", dev_disp))
    if estate["cciYearMin"] and estate["cciYearMax"]:
        cci_rng = _fmt_year_span(estate["cciYearMin"], estate["cciYearMax"])
        meta_items.append(("CCI OP Date Range 入伙年份參考", cci_rng))

    meta_html = "".join(
        f"<div class='meta-item'><span class='meta-k'>{_esc(k)}</span><span class='meta-v'>{_esc(v)}</span></div>"
        for k, v in meta_items
    )

    nearby_html = ""
    if nearby_estates:
        chips = "".join(
            f"<a class='chip-card' href='/estates/{_esc(n['slug'])}.html'>"
            f"<div class='chip-title'>{_esc(n['nameEn'])}</div>"
            f"{_chip_sub_html(n['nameZh'])}"
            f"<div class='chip-meta'>{_fmt_year_span(n['yearMin'], n['yearMax'])}</div></a>"
            for n in nearby_estates[:8]
        )
        nearby_html = f"""
        <section class="card">
          <h2>More Private Estates in {_esc(dist_en or 'Hong Kong')} · 同區其他主要屋苑</h2>
          <div class="chip-grid">{chips}</div>
        </section>
        """

    dist_crumb = (
        f" / <a href='/districts/{slugify(dist_en)}.html'>{_esc(dist_en)} {_esc(dist_zh)}</a>"
        if dist_en
        else ""
    )

    body = f"""
    <nav class="breadcrumbs" aria-label="Breadcrumb">
      <a href="/">Home 主頁</a> / <a href="/directory.html">Directory 索引</a>{dist_crumb} / <span>{_esc(name_en)}</span>
    </nav>
    <section class="hero">
      <div class="hero-top">
        <div>
          <div class="badges">{''.join(badges)}</div>
          <h1>{_esc(name_en)}</h1>
          {f'<div class="zh-title">{_esc(name_zh)}</div>' if name_zh else ''}
          <p class="lead">
            Official building age, occupation permit timeline ({_esc(year_range)}), 3D building heights, and regional
            property market reference for {_esc(title_pair)}.
          </p>
        </div>
        <a class="btn-primary" href="{_esc(map_url)}">Open in 3D Map 於 3D 地圖查看 →</a>
      </div>
    </section>

    <section class="kpi-grid" aria-label="Estate Summary">
      <div class="kpi"><div class="kpi-label">Permit Year 入伙年份</div><div class="kpi-val">{_esc(year_range)}</div><div class="kpi-sub">Age 樓齡: {_esc(age_str)}</div></div>
      <div class="kpi"><div class="kpi-label">Blocks / Towers 座數</div><div class="kpi-val">{_fmt_int(estate['blockCount'])}</div><div class="kpi-sub">{len(estate['bdBlocks'])} matched BD records</div></div>
      <div class="kpi"><div class="kpi-label">Max 3D Height 最高建築高度</div><div class="kpi-val">{f"{estate['maxHeightMeters']:.1f} m" if estate['maxHeightMeters'] else '—'}</div><div class="kpi-sub">Lands Dept 3D footprint</div></div>
      <div class="kpi"><div class="kpi-label">District 地區</div><div class="kpi-val" style="font-size:16px">{_esc(dist_en or '—')}</div><div class="kpi-sub">{_esc(dist_zh or region_zh)}</div></div>
    </section>

    {f'<section class="card"><h2>Estate Profile · 屋苑基本資料</h2><div class="meta-grid">{meta_html}</div></section>' if meta_html else ''}

    {_render_bd_blocks_table(estate['bdBlocks'])}

    {_render_rvd_market_card(market_stats, dist_meta['rvdRegion'], region_zh) if dist_meta else ''}

    {nearby_html}
    """
    return _render_page(title=title, description=desc, canonical_path=canonical, body_html=body, json_ld=json_ld)


def _render_public_housing_page(
    estate: dict[str, Any],
    latest_year: int,
    nearby_public: list[dict[str, Any]],
) -> str:
    slug = estate["slug"]
    canonical = f"/public-housing/{slug}.html"
    name_en = estate["nameEn"]
    name_zh = estate["nameZh"]
    dist_en = estate["districtEn"]
    dist_meta = DISTRICT_META.get(dist_en) if dist_en else None
    dist_zh = dist_meta["districtZh"] if dist_meta else ""
    region_en = dist_meta["regionEn"] if dist_meta else "Hong Kong"
    region_zh = dist_meta["regionZh"] if dist_meta else "香港"

    year_val = estate["year"]
    age_str = f"~{latest_year - year_val} yrs" if isinstance(year_val, int) and 1900 <= year_val <= latest_year else "—"
    map_url = _map_link(
        lat=estate["lat"],
        lng=estate["lng"],
        zoom=16.5,
        pitch=52,
        district=dist_en if not _valid_hk_coords(estate["lat"], estate["lng"]) else None,
    )

    title_pair = f"{name_en} ({name_zh})" if name_zh else name_en
    title = f"{title_pair} — {estate['schemeEn']} Profile & 3D Map | Hong Kong Building Timeline"
    dist_zh_part = f" ({dist_zh})" if dist_zh else ""
    flats_desc = f"{estate['flatCount']:,} flats" if estate["flatCount"] else "official public housing records"
    desc = (
        f"{title_pair} ({estate['schemeEn']} / {estate['schemeZh']}) in {dist_en or 'Hong Kong'}"
        f"{dist_zh_part}: {estate['yearLabelEn'].lower()} {year_val or 'N/A'}, "
        f"{estate['blockCount'] or 'N/A'} blocks, {flats_desc}. "
        f"Explore 3D building footprints and official HKSAR housing open data."
    )

    json_ld = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "Residence",
                "name": title_pair,
                "alternateName": [x for x in (name_en, name_zh) if x],
                "url": f"{SITE_ORIGIN}{canonical}",
                "address": {
                    "@type": "PostalAddress",
                    "streetAddress": estate["addressEn"] or estate["addressZh"] or (dist_en or "Hong Kong"),
                    "addressLocality": dist_en or "Hong Kong",
                    "addressRegion": region_en,
                    "addressCountry": "HK",
                },
                **(
                    {"geo": {"@type": "GeoCoordinates", "latitude": round(estate["lat"], 5), "longitude": round(estate["lng"], 5)}}
                    if _valid_hk_coords(estate["lat"], estate["lng"])
                    else {}
                ),
            },
            {
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "Home", "item": f"{SITE_ORIGIN}/"},
                    {"@type": "ListItem", "position": 2, "name": "Directory", "item": f"{SITE_ORIGIN}/directory.html"},
                    *(
                        [{"@type": "ListItem", "position": 3, "name": f"{dist_en} {dist_zh}", "item": f"{SITE_ORIGIN}/districts/{slugify(dist_en)}.html"}]
                        if dist_en
                        else []
                    ),
                    {
                        "@type": "ListItem",
                        "position": 4 if dist_en else 3,
                        "name": title_pair,
                        "item": f"{SITE_ORIGIN}{canonical}",
                    },
                ],
            },
        ],
    }

    badges = [
        f"<span class='badge badge-pub'>{_esc(estate['schemeEn'])} · {_esc(estate['schemeZh'])}</span>",
        f"<span class='badge'>{_esc(estate['agencyEn'])}</span>",
    ]
    if estate["tps"] and "tenants purchase" not in estate["schemeEn"].lower():
        badges.append("<span class='badge badge-tps'>Tenants Purchase Scheme · 租者置其屋計劃</span>")
    if dist_en:
        badges.append(f"<span class='badge'>{_esc(dist_en)} · {_esc(dist_zh)}</span>")

    meta_items: list[tuple[str, str]] = [
        ("Housing Agency 機構", f"{estate['agencyEn']} · {estate['agencyZh']}"),
        ("Scheme / Category 類別", f"{estate['schemeEn']} · {estate['schemeZh']}"),
    ]
    if dist_en:
        meta_items.append(("District 地區", f"{dist_en} · {dist_zh} ({region_en})"))
    if estate["addressEn"] or estate["addressZh"]:
        meta_items.append(("Address 地址", " / ".join(x for x in (estate["addressEn"], estate["addressZh"]) if x)))
    if estate["blockTypesEn"] or estate["blockTypesZh"]:
        meta_items.append(
            ("Block Type(s) 大廈類型", " / ".join(x for x in (estate["blockTypesEn"], estate["blockTypesZh"]) if x))
        )
    if estate["flatSizeM2"]:
        meta_items.append(("Flat Size / GFA (m²) 單位面積", estate["flatSizeM2"]))
    if estate["saleableAreaM2"]:
        meta_items.append(("Saleable Area (m²) 實用面積", estate["saleableAreaM2"]))
    if estate["initialSalePrice"]:
        meta_items.append(("Initial Sale Price 首次推出售價 (HK$)", estate["initialSalePrice"]))
    if estate["facilitiesEn"] or estate["facilitiesZh"]:
        meta_items.append(
            ("Facilities 屋苑設施", " / ".join(x for x in (estate["facilitiesEn"], estate["facilitiesZh"]) if x))
        )
    meta_items.append(("Official Data Source 官方資料來源", f"{estate['sourceEn']}"))

    meta_html = "".join(
        f"<div class='meta-item'><span class='meta-k'>{_esc(k)}</span><span class='meta-v'>{_esc(v)}</span></div>"
        for k, v in meta_items
    )

    # Bilingual blocks list
    blocks_html = ""
    if estate["blocksEn"] or estate["blocksZh"]:
        paired: list[str] = []
        n_blocks = max(len(estate["blocksEn"]), len(estate["blocksZh"]))
        for i in range(n_blocks):
            be = estate["blocksEn"][i] if i < len(estate["blocksEn"]) else ""
            bz = estate["blocksZh"][i] if i < len(estate["blocksZh"]) else ""
            label = f"{be} · {bz}" if (be and bz) else (be or bz)
            paired.append(f"<span class='block-tag'>{_esc(label)}</span>")
        blocks_html = f"""
        <section class="card">
          <h2>Residential Blocks · 座別列表 ({n_blocks})</h2>
          <div class="block-tags">{''.join(paired)}</div>
        </section>
        """

    # TPS transaction reference card (when PRH estate is in HA Tenants Purchase Scheme)
    tps_html = ""
    tps = estate.get("tps")
    if tps:
        tps_disc = f"{tps['avgDiscountPct']:.1f}%" if tps.get("avgDiscountPct") is not None else "—"
        tps_html = f"""
        <section class="card">
          <h2>HA Tenants Purchase Scheme (Unpaid Premium) · 房委會租者置其屋計劃成交參考</h2>
          <p style="margin:0 0 12px;font-size:13.5px;color:var(--muted)">
            Official Hong Kong Housing Authority open data for unpaid-premium TPS assignments (latest recorded assignment: <strong>{_esc(tps.get('latestDate') or '—')}</strong>).
          </p>
          <div class="kpi-grid" style="margin:0">
            <div class="kpi"><div class="kpi-label">Recent Median / ft² 近期中位呎價</div><div class="kpi-val">{_fmt_hkd(tps.get('medianPsfRecent'))}</div></div>
            <div class="kpi"><div class="kpi-label">Recent Median Price 近期中位成交價</div><div class="kpi-val">{_fmt_price_million(tps.get('medianPriceRecent'))}</div></div>
            <div class="kpi"><div class="kpi-label">Deals (12m / Total) 成交宗數</div><div class="kpi-val">{_fmt_int(tps.get('recentDeals12m'))} / {_fmt_int(tps.get('totalDeals'))}</div></div>
            <div class="kpi"><div class="kpi-label">Avg Discount 平均折扣率</div><div class="kpi-val">{tps_disc}</div></div>
          </div>
        </section>
        """

    op_note = ""
    if estate["opExemptNote"]:
        op_note = """
        <div class="note-box">
          <strong>Buildings Ordinance Note · 《建築物條例》資料備註：</strong>
          Public housing estates managed by the Hong Kong Housing Authority are exempt from Buildings Department private occupation permits (OPs) under the Buildings Ordinance (Cap. 123).
          On the interactive 3D map, their Lands Department 3D building models appear in neutral grey, while official intake/completion year, block count, and flat details are sourced directly from Housing Authority open data.
          （房屋委員會轄下公共房屋獲豁免領取屋宇署私人樓宇入伙紙，於 3D 地圖中以中性灰色顯示地政總署三維建築輪廓；本頁入伙／落成年份、座數及單位資料均取自房委會官方開放資料。）
        </div>
        """

    nearby_html = ""
    if nearby_public:
        chips = "".join(
            f"<a class='chip-card' href='/public-housing/{_esc(n['slug'])}.html'>"
            f"<div class='chip-title'>{_esc(n['nameEn'])}</div>"
            f"{_chip_sub_html(n['nameZh'])}"
            f"<div class='chip-meta'>{_esc(n['schemeZh'])} · {n['year'] or '—'}</div></a>"
            for n in nearby_public[:8]
        )
        nearby_html = f"""
        <section class="card">
          <h2>More Public Housing in {_esc(dist_en or 'Hong Kong')} · 同區其他公共房屋</h2>
          <div class="chip-grid">{chips}</div>
        </section>
        """

    dist_crumb = (
        f" / <a href='/districts/{slugify(dist_en)}.html'>{_esc(dist_en)} {_esc(dist_zh)}</a>"
        if dist_en
        else ""
    )

    body = f"""
    <nav class="breadcrumbs" aria-label="Breadcrumb">
      <a href="/">Home 主頁</a> / <a href="/directory.html">Directory 索引</a>{dist_crumb} / <span>{_esc(name_en)}</span>
    </nav>
    <section class="hero">
      <div class="hero-top">
        <div>
          <div class="badges">{''.join(badges)}</div>
          <h1>{_esc(name_en)}</h1>
          {f'<div class="zh-title">{_esc(name_zh)}</div>' if name_zh else ''}
          <p class="lead">
            Official {_esc(estate['agencyEn'])} open-data profile for {_esc(title_pair)} ({_esc(estate['schemeEn'])} · {_esc(estate['schemeZh'])}).
          </p>
        </div>
        <a class="btn-primary" href="{_esc(map_url)}">Open in 3D Map 於 3D 地圖查看 →</a>
      </div>
    </section>

    <section class="kpi-grid" aria-label="Public Housing Summary">
      <div class="kpi"><div class="kpi-label">{_esc(estate['yearLabelEn'])} {_esc(estate['yearLabelZh'])}</div><div class="kpi-val">{year_val or '—'}</div><div class="kpi-sub">Age 樓齡: {_esc(age_str)}</div></div>
      <div class="kpi"><div class="kpi-label">Blocks 座數</div><div class="kpi-val">{_fmt_int(estate['blockCount'])}</div><div class="kpi-sub">{_esc(estate['schemeZh'])}</div></div>
      <div class="kpi"><div class="kpi-label">Total Flats 單位數目</div><div class="kpi-val">{_fmt_int(estate['flatCount'])}</div><div class="kpi-sub">{_esc(estate['flatSizeM2'] or 'Official catalog')}</div></div>
      <div class="kpi"><div class="kpi-label">District 地區</div><div class="kpi-val" style="font-size:16px">{_esc(dist_en or '—')}</div><div class="kpi-sub">{_esc(dist_zh or region_zh)}</div></div>
    </section>

    <section class="card">
      <h2>Estate Profile · 屋邨／屋苑基本資料</h2>
      <div class="meta-grid">{meta_html}</div>
      {op_note}
    </section>

    {tps_html}
    {blocks_html}
    {_render_bd_blocks_table(estate['bdBlocks'])}
    {nearby_html}
    """
    return _render_page(title=title, description=desc, canonical_path=canonical, body_html=body, json_ld=json_ld)


def _render_directory_page(
    stats: dict[str, Any],
    district_stats_map: dict[str, dict[str, Any]],
    private_estates: list[dict[str, Any]],
    public_estates: list[dict[str, Any]],
) -> str:
    # 1. Districts grouped by region
    region_groups: list[tuple[str, str, list[tuple[str, str]]]] = [
        ("Hong Kong Island", "香港島", [(en, zh) for en, zh, r, *_ in OFFICIAL_DISTRICTS if r == "Hong Kong Island"]),
        ("Kowloon", "九龍", [(en, zh) for en, zh, r, *_ in OFFICIAL_DISTRICTS if r == "Kowloon"]),
        ("New Territories", "新界", [(en, zh) for en, zh, r, *_ in OFFICIAL_DISTRICTS if r == "New Territories"]),
    ]
    dist_sections: list[str] = []
    for reg_en, reg_zh, dlist in region_groups:
        cards = []
        for en, zh in dlist:
            ds = district_stats_map.get(en, {})
            cards.append(
                f"<a class='chip-card' data-filter='{_esc(en.lower())} {_esc(zh)}' href='/districts/{slugify(en)}.html'>"
                f"<div class='chip-title'>{_esc(en)} · {_esc(zh)}</div>"
                f"<div class='chip-meta'>{ds.get('total', 0):,} BD records · median {ds.get('medianYear') or '—'}</div>"
                f"</a>"
            )
        dist_sections.append(f"<h3>{_esc(reg_en)} · {_esc(reg_zh)}</h3><div class='chip-grid'>{''.join(cards)}</div>")

    # 2. Private estates
    cci_count = sum(1 for e in private_estates if e["isCci"])
    priv_card_list: list[str] = []
    for e in private_estates:
        yr = _fmt_year_span(e["yearMin"], e["yearMax"])
        yr_part = f" · {yr}" if yr != "—" else ""
        cci_part = "CCI · " if e["isCci"] else ""
        filt = f"{e['nameEn'].lower()} {e['nameZh']} {(e['districtEn'] or '').lower()}"
        priv_card_list.append(
            f"<a class='chip-card' data-filter='{_esc(filt)}' href='/estates/{_esc(e['slug'])}.html'>"
            f"<div class='chip-title'>{_esc(e['nameEn'])}</div>"
            f"{_chip_sub_html(e['nameZh'])}"
            f"<div class='chip-meta'>{cci_part}{_esc(e['districtEn'] or 'Hong Kong')}{yr_part}</div></a>"
        )
    priv_cards = "".join(priv_card_list)

    # 3. Public housing
    prh_count = sum(1 for e in public_estates if e["category"] == "prh")
    hos_count = sum(1 for e in public_estates if e["category"] == "hos")
    hkhs_count = sum(1 for e in public_estates if e["category"].startswith("hkhs"))
    pub_card_list: list[str] = []
    for e in public_estates:
        filt = f"{e['nameEn'].lower()} {e['nameZh']} {(e['districtEn'] or '').lower()} {e['schemeEn'].lower()} {e['schemeZh']}"
        pub_card_list.append(
            f"<a class='chip-card' data-filter='{_esc(filt)}' href='/public-housing/{_esc(e['slug'])}.html'>"
            f"<div class='chip-title'>{_esc(e['nameEn'])}</div>"
            f"{_chip_sub_html(e['nameZh'])}"
            f"<div class='chip-meta'>{_esc(e['schemeZh'])} · {_esc(e['districtEn'] or 'Hong Kong')} · {e['year'] or '—'}</div></a>"
        )
    pub_cards = "".join(pub_card_list)

    title = "Hong Kong Buildings, Estates & Public Housing Directory · 香港十八區、私人屋苑及公共房屋索引"
    desc = (
        f"Browse all 18 Hong Kong districts, {len(private_estates)} featured private residential estates "
        f"(including all {cci_count} Centaline CCI constituent estates), and {len(public_estates)} public housing estates "
        f"and courts (HA PRH, HOS/PSPS/GSH, and HKHS) powered by official HKSAR open data."
    )

    json_ld = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": title,
        "description": desc,
        "url": f"{SITE_ORIGIN}/directory.html",
        "inLanguage": ["zh-HK", "en"],
    }

    body = f"""
    <nav class="breadcrumbs" aria-label="Breadcrumb">
      <a href="/">Home 主頁</a> / <span>Directory 索引</span>
    </nav>
    <section class="hero">
      <div class="hero-top">
        <div>
          <div class="badges">
            <span class="badge">Official HKSAR Open Data · 香港政府開放資料</span>
            <span class="badge">Bilingual EN / 繁體中文</span>
          </div>
          <h1>Hong Kong Buildings, Estates &amp; Public Housing Directory</h1>
          <div class="zh-title">香港十八區、主要私人屋苑及全港公共房屋索引</div>
          <p class="lead">
            Static reference directory covering all 18 Hong Kong districts, {len(private_estates):,} popular private residential estates,
            and {len(public_estates):,} public housing estates &amp; subsidised sale courts (HA PRH, HOS/PSPS/GSH &amp; HKHS) — each linked directly to the 3D Building Timeline map.
          </p>
        </div>
        <a class="btn-primary" href="/">Open 3D Building Map →</a>
      </div>
    </section>

    <section class="kpi-grid">
      <div class="kpi"><div class="kpi-label">BD Permit Records 屋宇署紀錄</div><div class="kpi-val">{stats.get('totalRecords', 0):,}</div><div class="kpi-sub">{stats.get('minYear')}–{stats.get('maxYear')}</div></div>
      <div class="kpi"><div class="kpi-label">3D Footprints 三維建築輪廓</div><div class="kpi-val">{(stats.get('coverage3D') or {}).get('polygonCount', 0):,}</div><div class="kpi-sub">Lands Department</div></div>
      <div class="kpi"><div class="kpi-label">Private Estates 主要私人屋苑</div><div class="kpi-val">{len(private_estates):,}</div><div class="kpi-sub">{cci_count} CCI + major multi-block</div></div>
      <div class="kpi"><div class="kpi-label">Public Housing 全港公共房屋</div><div class="kpi-val">{len(public_estates):,}</div><div class="kpi-sub">{prh_count} PRH · {hos_count} HOS · {hkhs_count} HKHS</div></div>
    </section>

    <div class="filter-bar">
      <input id="dirFilter" class="filter-input" type="search" placeholder="Filter estates, districts or public housing (e.g. Taikoo Shing, 太古城, Kwun Tong, 德朗邨)…" aria-label="Filter directory" />
      <a class="btn-secondary" href="#districts">18 Districts 十八區</a>
      <a class="btn-secondary" href="#private-estates">Private Estates 私人屋苑 ({len(private_estates)})</a>
      <a class="btn-secondary" href="#public-housing">Public Housing 公共房屋 ({len(public_estates)})</a>
    </div>

    <section class="card" id="districts">
      <h2>All 18 Hong Kong Districts · 全港十八區</h2>
      {''.join(dist_sections)}
    </section>

    <section class="card" id="private-estates">
      <h2>Popular Private Residential Estates · 主要私人屋苑 ({len(private_estates)})</h2>
      <p style="margin:0 0 12px;font-size:13.5px;color:var(--muted)">
        Includes all {cci_count} Centaline CCI constituent estates (DATA.GOV.HK) plus additional high-rise multi-block private residential estates from Buildings Department records.
      </p>
      <div class="chip-grid">{priv_cards}</div>
    </section>

    <section class="card" id="public-housing">
      <h2>All Hong Kong Public Housing Estates &amp; Courts · 全港公共屋邨、居屋及房協屋苑 ({len(public_estates)})</h2>
      <p style="margin:0 0 12px;font-size:13.5px;color:var(--muted)">
        Includes {prh_count} Housing Authority Public Rental Housing (PRH) estates, {hos_count} HOS / PSPS / GSH courts, and {hkhs_count} Hong Kong Housing Society (HKHS) estates &amp; projects.
      </p>
      <div class="chip-grid">{pub_cards}</div>
    </section>
    """

    filter_script = """
    <script>
      (function(){
        var inp = document.getElementById('dirFilter');
        if (!inp) return;
        var cards = Array.prototype.slice.call(document.querySelectorAll('.chip-card[data-filter]'));
        var grids = Array.prototype.slice.call(document.querySelectorAll('.chip-grid'));
        var sections = ['districts', 'private-estates', 'public-housing'].map(function(id){ return document.getElementById(id); }).filter(Boolean);
        inp.addEventListener('input', function(){
          var q = inp.value.trim().toLowerCase();
          for (var i = 0; i < cards.length; i++) {
            var hay = cards[i].getAttribute('data-filter') || '';
            cards[i].style.display = (!q || hay.indexOf(q) !== -1) ? '' : 'none';
          }
          for (var g = 0; g < grids.length; g++) {
            var visibleInGrid = grids[g].querySelector('.chip-card[data-filter]:not([style*="display: none"])') !== null;
            grids[g].style.display = (!q || visibleInGrid) ? '' : 'none';
            var prev = grids[g].previousElementSibling;
            if (prev && prev.tagName === 'H3') prev.style.display = (!q || visibleInGrid) ? '' : 'none';
          }
          for (var s = 0; s < sections.length; s++) {
            var visibleInSec = sections[s].querySelector('.chip-card[data-filter]:not([style*="display: none"])') !== null;
            sections[s].style.display = (!q || visibleInSec) ? '' : 'none';
          }
        });
      })();
    </script>
    """
    return _render_page(
        title=title,
        description=desc,
        canonical_path="/directory.html",
        body_html=body,
        json_ld=json_ld,
        extra_script=filter_script,
    )


# ---------------------------------------------------------------------------
# /llms.txt and /sitemap.xml generators
# ---------------------------------------------------------------------------

def _render_llms_txt(
    stats: dict[str, Any],
    market_stats: dict[str, Any] | None,
    private_estates: list[dict[str, Any]],
    public_estates: list[dict[str, Any]],
) -> str:
    poly_count = (stats.get("coverage3D") or {}).get("polygonCount", 0)
    match_pct = (stats.get("matchingSummary") or {}).get("matchRateInBboxPct", 0)
    latest_mkt = (market_stats or {}).get("latestMonth", "N/A")
    tps_count = len((market_stats or {}).get("tpsEstates") or [])
    cci_estates = [e for e in private_estates if e["isCci"]]
    prh_count = sum(1 for e in public_estates if e["category"] == "prh")
    hos_count = sum(1 for e in public_estates if e["category"] == "hos")
    hkhs_count = sum(1 for e in public_estates if e["category"].startswith("hkhs"))

    lines: list[str] = [
        "# Hong Kong Building Timeline · 香港樓宇時光機",
        "",
        "> Interactive bilingual (English & Traditional Chinese) 2D & 3D map and open-data reference of Hong Kong building ages (1947–2025), occupation permit dates, 3D building heights, 18-district breakdowns, major private estates, all public housing estates, and official RVD & Land Registry property market statistics.",
        "",
        f"Website: {SITE_ORIGIN}/",
        f"Full Static Directory: {SITE_ORIGIN}/directory.html",
        f"XML Sitemap: {SITE_ORIGIN}/sitemap.xml",
        "",
        "## Dataset Coverage & Facts",
        f"- Buildings Department (BD) occupation permit records: {stats.get('totalRecords', 0):,} total ({stats.get('datedRecords', 0):,} dated from {stats.get('minYear')} to {stats.get('maxYear')}; median permit year {stats.get('medianYearAtLatest')}).",
        f"- Lands Department territory-wide 3D building footprints: {poly_count:,} polygons ({match_pct}% BD-to-3D match rate).",
        f"- Official property market statistics: Rating & Valuation Department (RVD) monthly price/rent indices from 1979 to {latest_mkt}, Land Registry transaction counts, and Housing Authority Tenants Purchase Scheme (TPS) records ({tps_count} estates).",
        f"- Static estate reference pages: 18 official Hong Kong districts, {len(private_estates):,} popular private residential estates ({len(cci_estates)} Centaline CCI constituents + major multi-block private estates), and {len(public_estates):,} public housing estates & courts ({prh_count} HA PRH, {hos_count} HA HOS/PSPS/GSH, {hkhs_count} HKHS).",
        "- Accuracy & Limitations: BD occupation permits cover existing private buildings only (excluding demolished buildings). Under Cap. 123 (Buildings Ordinance) and Cap. 121 (Buildings Ordinance (Application to the New Territories)), government buildings, public hospitals, HA public rental estates, and New Territories village houses are exempt from BD occupation permits and are rendered as neutral grey 3D footprints without fabricated ages; official public housing intake/completion years are sourced separately from Housing Authority and HKHS open data.",
        "",
        "## Official HKSAR Open-Data Sources",
        "- Buildings Department (BD): Building Information (Occupation Permit records via CSDI / DATA.GOV.HK)",
        "- Lands Department (LandsD): Territory-wide 3D Building Footprints & Roof/Base Elevations (CSDI)",
        "- Rating & Valuation Department (RVD): Names of Buildings (including historical archive) & Property Market Statistics",
        "- Land Registry: Monthly Sale & Purchase Agreement Statistics",
        "- Hong Kong Housing Authority (HA): PRH Estates, HOS/PSPS/GSH Courts, and TPS Transaction Records",
        "- Hong Kong Housing Society (HKHS): Rental, Flat-for-Sale, Sandwich Class & Subsidised Sale Housing Catalogs",
        "- Centaline CCI Constituent Estates List (DATA.GOV.HK)",
        "",
        "## Interactive 3D Map Deep-Link Parameters",
        f"- Base URL: `{SITE_ORIGIN}/`",
        "- `?building=<bd_record_id>` — Focus and open detail panel for a specific Buildings Department record",
        "- `?district=<DistrictEn>` — Filter/jump to one of the 18 districts (e.g. `?district=Central+%26+Western`)",
        "- `?year=<YYYY>&mode=timeline|single-year|age-map` — Jump to a historical year or same-year cohort",
        "- `?lat=<lat>&lng=<lng>&zoom=<zoom>&pitch=<0..80>&bearing=<deg>` — Set 3D camera viewport",
        "- `?lang=en|zh-HK&theme=light|dark&basemap=map|satellite` — Set language, theme, or satellite view",
        "",
        "## 18 Hong Kong Districts",
    ]
    for en, zh, reg_en, *_ in OFFICIAL_DISTRICTS:
        lines.append(f"- [{en} ({zh})]({SITE_ORIGIN}/districts/{slugify(en)}.html) — {reg_en}")

    lines.extend(["", "## Featured Private Residential Estates (Centaline CCI Sample)"])
    for e in cci_estates[:60]:
        zh_part = f" ({e['nameZh']})" if e["nameZh"] else ""
        yr = f", {e['yearMin']}–{e['yearMax']}" if e["yearMin"] and e["yearMax"] and e["yearMin"] != e["yearMax"] else (f", {e['yearMin']}" if e["yearMin"] else "")
        lines.append(
            f"- [{e['nameEn']}{zh_part}]({SITE_ORIGIN}/estates/{e['slug']}.html) — {e['districtEn'] or 'Hong Kong'}{yr}"
        )
    if len(private_estates) > 60:
        lines.append(f"- [View all {len(private_estates):,} private estates in Directory]({SITE_ORIGIN}/directory.html#private-estates)")

    lines.extend(["", "## Public Housing Estates & Courts (Sample)"])
    # Show top estates by flat count for concise, high-signal llms.txt listing
    top_pub = sorted(public_estates, key=lambda e: -(e["flatCount"] or 0))[:60]
    for e in top_pub:
        zh_part = f" ({e['nameZh']})" if e["nameZh"] else ""
        lines.append(
            f"- [{e['nameEn']}{zh_part}]({SITE_ORIGIN}/public-housing/{e['slug']}.html) — {e['schemeEn']}, {e['districtEn'] or 'Hong Kong'}, {e['year'] or 'N/A'}"
        )
    if len(public_estates) > 60:
        lines.append(f"- [View all {len(public_estates):,} public housing estates & courts in Directory]({SITE_ORIGIN}/directory.html#public-housing)")

    lines.append("")
    return "\n".join(lines)


def _render_sitemap_xml(urls: list[tuple[str, str, str, str]]) -> str:
    """Render valid Sitemap 0.9 XML from (loc, lastmod, changefreq, priority) tuples."""
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for loc, lastmod, changefreq, priority in urls:
        parts.append(
            "  <url>"
            f"<loc>{_esc(loc)}</loc>"
            f"<lastmod>{_esc(lastmod)}</lastmod>"
            f"<changefreq>{_esc(changefreq)}</changefreq>"
            f"<priority>{_esc(priority)}</priority>"
            "</url>"
        )
    parts.append("</urlset>\n")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Main orchestrator
# ---------------------------------------------------------------------------

def _clean_html_dir(target_dir: Path) -> None:
    target_dir.mkdir(parents=True, exist_ok=True)
    for old in target_dir.glob("*.html"):
        old.unlink()


def generate_seo_pages(
    *,
    records_df: pd.DataFrame | None = None,
    stats: dict[str, Any] | None = None,
    market_stats: dict[str, Any] | None = None,
    catalogs: dict[str, Any] | None = None,
    output_dir: Path = WEB_PUBLIC_DIR,
    data_dir: Path = WEB_PUBLIC_DATA_DIR,
    raw_estates_dir: Path = RAW_ESTATES_DIR,
    force: bool = False,
) -> dict[str, int]:
    """Generate all Tier 1 + Tier 2 static HTML pages, /llms.txt, and /sitemap.xml."""
    if records_df is None:
        matched_p = PROCESSED_DIR / "matched-buildings.parquet"
        norm_p = PROCESSED_DIR / "building-records.parquet"
        src_p = matched_p if matched_p.is_file() else norm_p
        records_df = pd.read_parquet(src_p)

    if stats is None:
        stats_p = data_dir / "statistics.json"
        stats = json.loads(stats_p.read_text(encoding="utf-8")) if stats_p.is_file() else {}

    if market_stats is None:
        mkt_p = data_dir / "market-stats.json"
        market_stats = json.loads(mkt_p.read_text(encoding="utf-8")) if mkt_p.is_file() else None

    if catalogs is None:
        catalogs = fetch_estate_catalogs(raw_dir=raw_estates_dir, force=force)

    latest_year = int(stats.get("maxYear") or datetime.now(timezone.utc).year)
    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    bd_index = _BdIndex(records_df)

    # Map TPS estates by normalized EN/ZH names
    tps_by_key: dict[str, dict[str, Any]] = {}
    for tps in (market_stats or {}).get("tpsEstates") or []:
        if tps.get("nameEn"):
            tps_by_key[normalize_name_key(tps["nameEn"])] = tps
        if tps.get("nameZh"):
            tps_by_key[normalize_zh_key(tps["nameZh"])] = tps

    # Build entity lists
    public_estates = _build_public_housing_entries(catalogs, bd_index, tps_by_key)
    private_estates = _build_private_estate_entries(catalogs, bd_index, public_estates)

    # Group by district
    records_by_district: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in bd_index.rows:
        if r["districtEn"]:
            records_by_district[r["districtEn"]].append(r)

    priv_by_district: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in private_estates:
        if e["districtEn"]:
            priv_by_district[e["districtEn"]].append(e)

    pub_by_district: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in public_estates:
        if e["districtEn"]:
            pub_by_district[e["districtEn"]].append(e)

    district_stats_map: dict[str, dict[str, Any]] = {}
    for item in stats.get("byDistrict") or []:
        d = normalize_district_en(item.get("districtEn"))
        if d:
            district_stats_map[d] = item

    # Prepare output directories (clearing stale files)
    output_dir.mkdir(parents=True, exist_ok=True)
    districts_dir = output_dir / "districts"
    estates_dir = output_dir / "estates"
    public_dir = output_dir / "public-housing"
    _clean_html_dir(districts_dir)
    _clean_html_dir(estates_dir)
    _clean_html_dir(public_dir)

    sitemap_urls: list[tuple[str, str, str, str]] = [
        (f"{SITE_ORIGIN}/", today_iso, "weekly", "1.0"),
        (f"{SITE_ORIGIN}/directory.html", today_iso, "weekly", "0.9"),
    ]

    # 1. Write 18 District pages
    for dist_en, *_ in OFFICIAL_DISTRICTS:
        slug = slugify(dist_en)
        html_str = _render_district_page(
            dist_en=dist_en,
            dist_stat=district_stats_map.get(dist_en, {}),
            dist_records=records_by_district.get(dist_en, []),
            private_estates=priv_by_district.get(dist_en, []),
            public_estates=pub_by_district.get(dist_en, []),
            market_stats=market_stats,
            latest_year=latest_year,
        )
        (districts_dir / f"{slug}.html").write_text(html_str, encoding="utf-8")
        sitemap_urls.append((f"{SITE_ORIGIN}/districts/{slug}.html", today_iso, "monthly", "0.8"))

    # 2. Write Popular Private Estate pages
    for e in private_estates:
        nearby = [x for x in priv_by_district.get(e["districtEn"] or "", []) if x["slug"] != e["slug"]]
        html_str = _render_private_estate_page(
            estate=e,
            market_stats=market_stats,
            latest_year=latest_year,
            nearby_estates=nearby,
        )
        (estates_dir / f"{e['slug']}.html").write_text(html_str, encoding="utf-8")
        sitemap_urls.append((f"{SITE_ORIGIN}/estates/{e['slug']}.html", today_iso, "monthly", "0.7"))

    # 3. Write All Public Housing pages
    for e in public_estates:
        nearby = [x for x in pub_by_district.get(e["districtEn"] or "", []) if x["slug"] != e["slug"]]
        html_str = _render_public_housing_page(
            estate=e,
            latest_year=latest_year,
            nearby_public=nearby,
        )
        (public_dir / f"{e['slug']}.html").write_text(html_str, encoding="utf-8")
        sitemap_urls.append((f"{SITE_ORIGIN}/public-housing/{e['slug']}.html", today_iso, "monthly", "0.7"))

    # 4. Write Directory hub
    dir_html = _render_directory_page(
        stats=stats,
        district_stats_map=district_stats_map,
        private_estates=private_estates,
        public_estates=public_estates,
    )
    (output_dir / "directory.html").write_text(dir_html, encoding="utf-8")

    # 5. Write /llms.txt
    llms_txt = _render_llms_txt(stats, market_stats, private_estates, public_estates)
    (output_dir / "llms.txt").write_text(llms_txt, encoding="utf-8")

    # 6. Write /sitemap.xml
    sitemap_xml = _render_sitemap_xml(sitemap_urls)
    (output_dir / "sitemap.xml").write_text(sitemap_xml, encoding="utf-8")

    summary = {
        "districts": len(OFFICIAL_DISTRICTS),
        "privateEstates": len(private_estates),
        "cciEstates": sum(1 for e in private_estates if e["isCci"]),
        "publicHousing": len(public_estates),
        "sitemapUrls": len(sitemap_urls),
    }
    print(
        f"[seo] Generated static SEO assets → {output_dir}: "
        f"{summary['districts']} districts, {summary['privateEstates']} private estates "
        f"({summary['cciEstates']} CCI), {summary['publicHousing']} public housing, "
        f"{summary['sitemapUrls']} sitemap URLs."
    )
    return summary


if __name__ == "__main__":
    generate_seo_pages()
