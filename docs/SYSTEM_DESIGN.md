# Hong Kong Building Timeline (香港樓宇時光機) — System Design & Architecture

> **Live Production Site:** [https://hkbtl.kcth.dev](https://hkbtl.kcth.dev)  
> **Repository:** `kct-hkg/hkbtl`  
> **Last Updated:** December 28, 2026

---

## 1. Project Overview & Core Philosophy

**Hong Kong Building Timeline (香港樓宇時光機)** is a bilingual (Traditional Chinese / English) interactive 2D and 3D geospatial web application that visualizes Hong Kong's urban evolution from **1947 to 2025** using official Hong Kong SAR government open data. Users can scrub through nearly eight decades of private building occupation permits, explore over **341,000 territory-wide 3D building footprints**, inspect historical building renames, overlay official property market indices since 1979, and share deep-linked building or birth-year views.

The system is built around four core engineering principles:

1. **Static-First, Zero-Backend Serving:** All heavy geospatial processing (coordinate reprojection, spatial joins, name reconciliation, vector tile compilation, and shard generation) happens offline in a deterministic Python pipeline. Production serves 100% static files from Amazon S3 + CloudFront with **no database, no API server, and no third-party map API keys**.
2. **Strict Data Integrity (Zero Fabrication):** The system never invents building ages, heights, storeys, or property prices. Missing occupation permit years stay `null` (rendered in neutral grey); conflicting multi-phase permit years are flagged `ambiguous` rather than guessed; building heights are derived strictly as `TopHeight - BaseHeight` above Hong Kong Principal Datum (HKPD); and every spatial match carries an explicit confidence and method label.
3. **Bilingual Hong Kong Domain Fidelity:** Full Traditional Chinese (`zh-HK`, default) and English (`en`) UI and search, full-width CJK normalization, 18-district navigation, and domain-specific handling of Hong Kong architectural patterns (podium-plus-tower complexes, Cap. 121 New Territories exempted village houses, public housing estates, and commercial building renamings).
4. **Ultra-Low Cost & High Concurrency:** Pre-compressed static assets, on-demand FNV-1a detail sharding, HTTP `206` byte-Range PMTiles streaming, and CloudFront edge caching deliver sub-second interactive performance in Hong Kong for **~$0–$1/month** while scaling seamlessly to 100,000+ concurrent visitors.

---

## 2. High-Level System Architecture

```mermaid
flowchart TB
    subgraph Upstream["Official HKSAR Open Data Sources"]
        BD["Buildings Dept (BDBIAR)<br/>51,354 Private OP Records"]
        LD["Lands Dept (CSDI MapServer REST)<br/>341,716 3D Building Footprints"]
        RVDN["RVD Names of Buildings<br/>Current XML + 2020–2026 Archive"]
        RVDM["RVD Property Market Stats<br/>16 CSVs (1979–2026)"]
        LR["Land Registry<br/>Monthly S&P Stats (2005–2026)"]
        HA["Housing Authority<br/>TPS Transactions (157,999 deals)"]
    end

    subgraph Automation["GitHub Actions (Daily 04:00 HKT)"]
        CHK["pipeline/check_updates.py<br/>Pure-stdlib ~15s Freshness Gate"]
        MKT_JOB["update-market (~45s)<br/>RVD + LR + HA TPS only"]
        FULL_JOB["update-full (~15–20m)<br/>Full Python + Tippecanoe + Vite"]
        CHK -->|"Market changed only"| MKT_JOB
        CHK -->|"BD / LandsD / RVD Names changed"| FULL_JOB
    end

    subgraph Pipeline["Offline Geospatial Pipeline (Python 3.12 + Tippecanoe)"]
        NORM["Normalize & Profile<br/>EPSG:4326 + ISO Dates"]
        GEOM["Repair Polygons & Heights<br/>TopHeight - BaseHeight"]
        MATCH["Spatial Matching (EPSG:2326)<br/>3-Priority + 3 Tower/Podium Passes"]
        ENRICH["Name & Rename Enrichment<br/>RVD + Archive + Legacy BD"]
        EXPORT["Static Asset Exporter<br/>PMTiles v3 + 256 Shards + GeoJSON"]
        VAL["Integrity Validator<br/>Bounds, Counts, Headers, Stats"]
        NORM --> MATCH
        GEOM --> MATCH
        MATCH --> ENRICH --> EXPORT --> VAL
    end

    subgraph Hosting["Serverless Production Hosting (AWS + Cloudflare)"]
        S3["Amazon S3 (ap-east-1, Private)<br/>Gzip-9 Text/JSON + Raw PMTiles"]
        CF["Amazon CloudFront (OAC + Edge Cache)<br/>SecurityHeadersPolicy + Viewer Function"]
        DNS["Cloudflare DNS (kcth.dev)<br/>CNAME hkbtl → CloudFront (Grey Cloud)"]
        S3 --> CF --> DNS
    end

    subgraph Client["Browser SPA (React 18 + MapLibre GL JS 5 + Zustand)"]
        COLD["Cold Load (~1.05 MB gzip)<br/>App Bundle + Points + Stats + Market"]
        LAZY_TILES["On-Demand 3D Tiles<br/>HTTP 206 Byte-Range PMTiles"]
        LAZY_SHARD["On-Demand Details (~25 KB gzip)<br/>FNV-1a Shard on Click"]
        LAZY_SEARCH["Lazy Search Index (~2.0 MB gzip)<br/>Fetched on Search Focus"]
    end

    Upstream --> CHK
    Upstream --> Pipeline
    MKT_JOB --> S3
    FULL_JOB --> Pipeline
    VAL --> S3
    DNS --> Client
```

---

## 3. Architectural Decisions & Rationale

Every major technical choice in the system evolved from real bottlenecks, cost trade-offs, and Hong Kong data edge cases encountered during development.

### 3.1 Why Static-First Instead of a Backend Database (PostGIS / FastAPI / Node API)?
- **Workload profile:** Building occupation permits, 3D footprints, and monthly market statistics are **read-heavy and append-rarely** (daily to yearly). Serving them through a live database would add query latency, connection-pool bottlenecks, server patching, and fixed monthly compute cost for data that does not change per request.
- **Result:** Pre-computing all spatial joins, statistics, search records, and vector tiles offline turns every user interaction (timeline scrubbing across 79 years, decade/usage/district filtering, 3D orbit/tilt) into **local GPU WebGL filter updates** with zero server round-trips.

### 3.2 Why PMTiles v3 Instead of GeoJSON or a Vector Tile Server?
- **Problem:** Territory-wide Hong Kong contains **341,639** active building footprints. Shipping that as GeoJSON would exceed 150 MB and crash mobile browsers; running a dynamic tile server (Martin / Tegola / pg_tileserv) requires a persistent VM and database.
- **Solution:** Compile all 341,639 polygons into a single **`39.30 MB` PMTiles v3 archive** (`buildings-3d.pmtiles`, zoom levels `Z12–Z15`) using `tippecanoe`. MapLibre GL JS reads tiles directly from S3/CloudFront using standard **HTTP `206` byte-Range requests**, fetching only the few kilobytes visible in the current viewport.
- **Critical operational rule:** `buildings-3d.pmtiles` must be stored **uncompressed** in S3 (no `Content-Encoding: gzip`), because gzip breaks byte-offset Range requests and MapLibre/PMTiles internal tile payloads are already compressed.

### 3.3 Why 256 FNV-1a Detail Shards + Lazy Search Index?
- **Problem:** Initially, `building-details.json` (`36.1 MB` raw / `~4.4 MB` gzip) and `search-index.json` (`12.3 MB` raw / `~2.0 MB` gzip) were fetched eagerly on page load, creating a `~6.9 MB` gzip cold payload and high JSON parse pause on mobile devices.
- **Solution:**
  1. Partition all 51,354 building detail objects across **256 static JSON files (`00.json`–`ff.json`)** using a deterministic **32-bit FNV-1a hash** implemented identically in Python ([`detail_shard_key`](file:///home/antigravity/hk-chronobuild/pipeline/export_geojson.py#L90-L96)) and TypeScript ([`detailShardKey`](file:///home/antigravity/hk-chronobuild/web/src/utils/detailsLoader.ts#L10-L18)). Clicking any building fetches only its `~25 KB` gzipped shard once and caches it in memory (with concurrent request deduplication).
  2. Defer `search-index.json` until the user focuses or clicks the search input (`onEnsureSearchIndex` in [`App.tsx`](file:///home/antigravity/hk-chronobuild/web/src/App.tsx#L48-L63)).
- **Impact:** Cold-load transfer dropped by **~85%** (from `~6.9 MB` to **`~1.05 MB` gzip**).

### 3.4 Why Amazon S3 + CloudFront Instead of EC2 + Nginx?
- The initial prototype ran on an AWS EC2 Ubuntu instance with Docker Compose, Nginx, and Let's Encrypt. Migrating to **Private S3 (`ap-east-1`, Hong Kong) + CloudFront (OAC) + ACM SSL + Cloudflare DNS-only**:
  - Eliminated EC2 compute & EBS cost (running cost dropped to effectively **\$0–\$1/month** within CloudFront's Always-Free 1 TB/month egress tier).
  - Placed edge caching directly in **CloudFront's Hong Kong PoP** (~5–10 ms TTFB for local users).
  - Removed manual Let's Encrypt renewal and Cloudflare proxy conflicts (keeping Cloudflare set to **DNS-only / Grey Cloud** avoids double-proxying TLS/caching on top of CloudFront).
  - Retained clean SPA fallback routing (and an optional toggleable Basic Auth gate for private previews) inside a lightweight **`cloudfront-js-2.0` Viewer Request Function** ([`deploy/cloudfront-basic-auth.js`](file:///home/antigravity/hk-chronobuild/deploy/cloudfront-basic-auth.js)).

### 3.5 Why MapLibre GL JS + Free Basemaps (CARTO + Esri) Instead of Google Maps / Mapbox?
- **Zero lock-in & zero metered billing:** MapLibre GL JS v5 is open-source (BSD) and supports smooth WebGL `fill-extrusion` 3D buildings, custom PMTiles protocols, and runtime style switching without per-map-load fees or API keys.
- **Basemaps:** Uses CARTO Positron (Light default) and Dark Matter (Dark mode) vector styles for street maps, plus **Esri World Imagery** + reference road/place label overlays for free Satellite view ([`web/src/map/camera.ts`](file:///home/antigravity/hk-chronobuild/web/src/map/camera.ts#L19-L95)). Basemap's own generic building footprints are hidden (`hideBasemapBuildings`) so only verified LandsD 3D geometry renders.

### 3.6 Why Single-Pass WebGL Color Expressions for Selection & Highlighting?
- **Problem:** Rendering a separate overlay `fill-extrusion` layer for the selected 3D building caused WebGL **z-fighting** (partial flickering/striped colors on building faces).
- **Solution:** Embed both selected-building coloring (`fid` prioritized over `id`) and timeline-year highlighting directly inside the primary `fill-extrusion-color` expression ([`buildBuildingColorExpression`](file:///home/antigravity/hk-chronobuild/web/src/map/expressions.ts#L11-L57)). Each 3D building is drawn in a single pass with crisp, artifact-free highlighting.

### 3.7 Why a Pure-Stdlib Daily Freshness Gate on GitHub Actions?
- The user wanted **daily checks** so visitors always see the freshest government data, without wasting CI compute or AWS invalidation quota when nothing has changed upstream.
- [`pipeline/check_updates.py`](file:///home/antigravity/hk-chronobuild/pipeline/check_updates.py) uses **zero third-party Python packages** (`urllib`, `hashlib`, `zipfile`, `json`), finishing in **~15 seconds** with no `pip install` or `npm ci`. Heavy jobs only run when live upstream headers, REST `DATESTAMP`, or CSV SHA-256 hashes actually change.

---

## 4. Data Acquisition & Upstream Sources

All data comes exclusively from official **Hong Kong SAR Government Open Data** portals (`DATA.GOV.HK` and `CSDI`).

| # | Dataset | Government Provider | Endpoint / Acquisition Method | Official Cadence | Live Snapshot Coverage | Freshness Probe Used |
|---|---|---|---|---|---|---|
| 1 | **Building information and age records (BDBIAR)** | Buildings Department (屋宇署) | ZIP/CSV download from CSDI (`static.csdi.gov.hk`) via [`download.py`](file:///home/antigravity/hk-chronobuild/pipeline/download.py) | Yearly (plus patches) | **51,354** private records (`50,575` dated, `1947–2025`, `779` undated) | Download `2.4 MB` ZIP & SHA-256 hash **inner CSV** (`csvSha256`) |
| 2 | **Building (3D Footprints & Heights)** | Lands Department (地政總署) | Paginated CSDI ArcGIS MapServer REST queries (`OBJECTID` chunks of `3,000`, `6` concurrent workers, WGS84 GeoJSON → NDJSON) via [`download_footprints.py`](file:///home/antigravity/hk-chronobuild/pipeline/download_footprints.py) | Monthly | **341,716** raw → **341,639** Active polygons (`235,827` with verified height) | REST `returnCountOnly=true` + `max(DATESTAMP)` |
| 3 | **Names of Buildings (Current + 2020–2026 Archive)** | Rating and Valuation Department (差餉物業估價署) | Current Urban (`bnb-u.xml`) + NT (`bnb-nt.xml`) XML + `api.data.gov.hk/v1/historical-archive` annual snapshots (2020–2026) via [`enrich_names.py`](file:///home/antigravity/hk-chronobuild/pipeline/enrich_names.py) | Quarterly (end of Jan/Apr/Jul/Oct) | **20,104** current building entries + **7** archive years | HTTP `HEAD` (`Last-Modified`, `Content-Length`) |
| 4 | **Property Market Statistics** | Rating and Valuation Department (差餉物業估價署) | **16** official CSVs (`1.1M.csv`–`5.2M.csv`, domestic Classes A–E, offices, retail, flatted factories, indices, rents, prices, yields) via [`fetch_market_data.py`](file:///home/antigravity/hk-chronobuild/pipeline/fetch_market_data.py) | Monthly (~26th–30th) | **1979–2026** (latest monthly: `2026-10`) | HTTP `HEAD` on `1.1M.csv` & `1.2M.csv` |
| 5 | **Monthly Statistics (Consideration)** | Land Registry (土地註冊處) | Annual JSON files `consideration_YYYY.json` (`2005`–current year) via [`fetch_market_data.py`](file:///home/antigravity/hk-chronobuild/pipeline/fetch_market_data.py) | Monthly (~10th) | **2005–2026** (latest: `2026-11`) | HTTP `HEAD` on `consideration_{yr-1,yr}.json` |
| 6 | **TPS Sale Transactions** | Hong Kong Housing Authority (香港房屋委員會) | Bilingual JSON (`tps_sale_transactions_en.json` & `_tc.json`) via [`fetch_market_data.py`](file:///home/antigravity/hk-chronobuild/pipeline/fetch_market_data.py) | Rolling / Weekly | **157,999** transactions across **39** TPS estates (latest: `2026-12-22`) | HTTP `HEAD` (`Last-Modified`, `ETag`, `Content-Length`) |

### Real-World Quirks Discovered in Raw Government Data
1. **Zero shared official IDs between BD and LandsD:** BD's `NSEARCH1_E` (`blockId`) and LandsD's `BuildingID` have **`0` overlapping IDs** across all 51,354 records — requiring rigorous metric spatial matching rather than a key join.
2. **Elevations vs. physical height:** LandsD reports `BaseHeight` and `TopHeight` as metres **above sea level (HKPD)**, not above ground. A hillside building in Mid-Levels may have `BaseHeight = 120 m` and `TopHeight = 200 m` — its physical extrusion height is `80 m`, not `200 m`.
3. **Swapped `Tower` / `Podium` labels in BD CSV:** For example, at `8 Finance Street`, BD's own CSV tags **Two International Finance Centre (`5241877`)** as `Podium` and **IFC Mall (`5241876`)** as `Tower`.
4. **Offset BD coordinates & donut-cutout podiums:** Many BD `Tower` points sit a few metres outside their tower polygon on the surrounding podium (e.g., Montara, Grand Central Tower 1), or sit on a podium polygon with an interior hole cut out around the tower (e.g., Harbour Grand Hong Kong, where tower/podium area overlap is `0.0`).
5. **Stale building names in BD & LandsD podiums:** BD preserves the original occupation-permit-era building name inside `ADDRESS_E`/`ADDRESS_C` (e.g., `58 Tsun Yip Street` still reads `Wider Industrial Building` in BD after renaming to `TY Wider` and then `Telecom Digital Tower`), and many LandsD podium polygons retain legacy ALL-CAPS names even after their tower polygon was updated.
6. **Non-deterministic CSDI ZIP wrapper:** `static.csdi.gov.hk` omits `Last-Modified`/`ETag` headers on the BD CSV ZIP and occasionally varies outer ZIP bytes while the inner CSV remains byte-identical (`67f2608c…`). Our freshness checker therefore extracts and hashes the **inner CSV bytes** directly.
7. **Unmatched building categories:** BD only covers **private buildings with occupation permits**. New Territories Exempted Houses (Cap. 121 village houses), public rental housing (PRH/HOS), and government/institutional buildings appear in LandsD 3D footprints (`293,676` polygons without BD age) and are honestly rendered in neutral grey.

---

## 5. Offline Geospatial Processing Pipeline (`pipeline/`)

Orchestrated via [`pipeline/run.py`](file:///home/antigravity/hk-chronobuild/pipeline/run.py) (`--stage download|profile|normalize|footprints|match|enrich|market|export|validate|all`), the pipeline processes raw downloads into typed GeoParquet intermediates (`data/processed/`) and compact static browser assets (`web/public/data/`).

```mermaid
flowchart LR
    S1["1. download.py<br/>BD ZIP/CSV + SHA-256"] --> S2["2. normalize.py<br/>ISO Dates + HK Bounds"]
    S3["3. download_footprints.py<br/>LandsD REST 341k"] --> S4["4. process_geometry.py<br/>Active + make_valid + Heights"]
    S2 --> S5["5. match_buildings.py<br/>EPSG:2326 Spatial + 3 Post-Passes"]
    S4 --> S5
    S5 --> S6["6. enrich_names.py<br/>RVD Names + 2020–26 Archive"]
    S7["7. fetch_market_data.py<br/>RVD + LR + HA TPS"] --> S8["8. export_geojson.py<br/>+ generate_statistics.py"]
    S6 --> S8
    S8 --> S9["9. validate.py<br/>Automated QA Gate"]
```

### 5.1 Normalization & Geometry Preparation
- **[`normalize.py`](file:///home/antigravity/hk-chronobuild/pipeline/normalize.py):** Strictly parses `YYYY-MM-DD` permit dates without JavaScript/UTC timezone drift (valid range `1840` to `current_year + 1`), rejects missing dates cleanly as `None` (never `0` or `1970`), validates WGS84 coordinates inside Hong Kong bounds (`lat 22.14–22.58`, `lng 113.80–114.46`), and normalizes bilingual usage and district fields (including `Out Of District` → `分區以外`).
- **[`process_geometry.py`](file:///home/antigravity/hk-chronobuild/pipeline/process_geometry.py):** Filters `Status == 'Active'` (`341,639` footprints), repairs invalid polygons with `shapely.validation.make_valid`, deduplicates by `OBJECTID`, computes metric footprint area in **EPSG:2326 (Hong Kong 1980 Grid)**, and computes `heightMeters = round(TopHeight - BaseHeight, 1)` (`None` if missing or `<= 0`).

### 5.2 Conservative Spatial Matching ([`match_buildings.py`](file:///home/antigravity/hk-chronobuild/pipeline/match_buildings.py))
All spatial operations run in **EPSG:2326** (metres) for accurate distances and overlap fractions.

1. **Priority 1 — Shared Official ID Check:** Explicitly verifies `blockId ∩ landsdBuildingId` (`0` overlap).
2. **Priority 2 — Point-in-Polygon Containment:** Joins BD points to LandsD polygons using `predicate="within"`. When a point lands inside overlapping Tower + Podium polygons, prefers `COMPATIBLE_BLOCK_TYPES` (`Tower ↔ Tower`, `Podium ↔ Podium`) for `high` confidence, or picks the clearly smaller footprint (`>15%` area gap) for `medium` confidence; otherwise marks `ambiguous`.
3. **Priority 3 — Verified Proximity Fallback:** Remaining BD points within `<= 2.0 m` (`medium`) or `<= 5.0 m` (`low`) of a type-compatible footprint (marking `ambiguous` if two candidates tie within `0.5 m`).
4. **Multi-Record Conflict Guard:** If multiple BD records hit the same polygon and disagree on `permitYear`, the polygon is marked **`ambiguous`** (`408` footprints, e.g., multi-phase complexes like Nina Tower or Three Pacific Place) rather than guessing a year.
5. **Conservative Tower/Podium Post-Passes (A → D):**
   - **Pass A (`podium-tower-reroute`, `421` towers):** Reroutes BD `Tower` records that fell onto a LandsD `Podium` to matching unmatched `Tower` footprints on the same podium (using name/designator matching first, then proximity; supports donut-cutout podiums with `0` area overlap; excludes podium-only mall/carpark records).
   - **Pass B (`swapped-type-containment`, `20` towers):** Reassigns BD `Podium` records physically inside a still-unmatched `Tower` when their names strongly match (e.g., IFC 2 Tower `239374` ← BD `5241877`, while IFC 2 Podium `251270` cleanly receives BD `5241876` IFC Mall). Resets `storeys` to the target tower's own value so podium storey counts never leak onto towers.
   - **Pass C (`name-verified-proximity`, `144` records / `140` footprints):** Matches shifted BD coordinates (`5–25 m` outside footprint, e.g., K11 ARTUS, Regent Hong Kong) only when normalized bilingual building names agree.
   - **Pass D (`podium-inherited` `548` towers + `tower-linked-podium` `2,355` podiums):** Conservatively links unmatched wing towers (`>= 15 m`, named, non-utility, `>= 50%` overlap on a matched single-year podium) and unnamed shared podiums **only** when all sibling matched towers agree unanimously on one permit year (zero ambiguous siblings).

> For the full catalog of raw-data discrepancies, missing-data mitigations, and 3D vertical geometry adjustments (`eb`, `et`, `sp`, skybridges, and `nr`/`ay` UI notes), see [`docs/DATA_ADJUSTMENTS.md`](./DATA_ADJUSTMENTS.md).

**Verified Territory-Wide Match Results ([`matching-report.json`](file:///home/antigravity/hk-chronobuild/data/reports/matching-report.json)):**
- **BD records matched to 3D footprints:** `49,594 / 51,354` (**`96.6%`**).
- **3D footprints matched with permit age:** `50,195 / 341,639` (`401` ambiguous; `291,043` unmatched private-exempt/public/government structures).

### 5.3 Name & Rename History Enrichment ([`enrich_names.py`](file:///home/antigravity/hk-chronobuild/pipeline/enrich_names.py))
- Downloads current RVD *Names of Buildings* XML (`20,104` entries) plus annual snapshots from `2020–2026` via DATA.GOV.HK's Historical Archive API.
- Normalizes bilingual street addresses + permit year to match **`22,214` BD records** to current RVD canonical names.
- Detects and tags historical former names across three provenance sources (`17,373` records with former names total):
  - `rvd-archive` (`303` dated rename events from 2020–2026 snapshots, e.g., `TY Wider · 2020–2023`)
  - `landsd-podium` (`3,852` stale/blank LandsD podium names fixed from overlying towers, `181` former podium names recorded)
  - `bd-record` (`10,579` legacy building names extracted from BD address strings, e.g., `Wider Industrial Building`)
- Propagates updated canonical names back onto **primary matched footprints only** (`(recordId, primaryFootprintId)`), ensuring `podium-inherited` towers never have their tower-specific LandsD names overwritten by the podium's name.

### 5.4 Static Asset Inventory & Payload Budget ([`export_geojson.py`](file:///home/antigravity/hk-chronobuild/pipeline/export_geojson.py))

| Asset | Load Timing | Raw Size | Gzip-9 Size | Cache-Control | Purpose & Schema |
|---|---|---:|---:|---|---|
| `index.html` | Cold load | `3.6 KB` | `1.3 KB` | `no-cache, no-store` | SPA shell + OG/Twitter metadata |
| `assets/*.js`, `*.css` | Cold load | `1.41 MB` | `~385 KB` | `1 year, immutable` | React 18, MapLibre GL JS 5, PMTiles, Zustand, CSS |
| `data/buildings-points.geojson` | Cold load | `7.89 MB` | `655 KB` | `1 day` | All `51,354` BD points with compact keys (`id`, `y`, `t`, `u`, `d`, `m`) |
| `data/statistics.json` | Cold load | `12.2 KB` | `3.2 KB` | `1 day` | Annual/cumulative counts (`1947–2025`), decades, 18 districts, oldest 10, 3D stats |
| `data/market-stats.json` | Cold load | `21.3 KB` | `4.6 KB` | `1 day` | RVD indices (`1979–2026`), regional psf/rent/yield, LR volumes, 39 TPS estates |
| `data/metadata.json` | Cold load | `2.4 KB` | `1.0 KB` | `1 day` | Source URLs, snapshot timestamps, SHA-256, record counts |
| `data/buildings-3d.pmtiles` | Viewport Range (`Z12–Z15`) | `~39.7 MB` | *raw binary* | `1 day` | `341,639` 3D polygons (`fid`, `id`, `y`, `h`, `eb`, `et`, `sp`, `be`, `re`, `st`, `ne`, `nt`, `bt`, `u`, `d`, `mc`, sparse `mm`/`nr`/`ay`) |
| `data/details/00.json`–`ff.json` | On building click | `36.12 MB` total | `~25 KB` / shard | `7 days` | Full bilingual metadata, elevations, former names, match details |
| `data/search-index.json` | On search focus | `12.27 MB` | `1.95 MB` | `1 day` | Compact bilingual search index (`i`, `ne`, `nt`, `ae`, `ac`, `de`, `dc`, `p`, `y`, `la`, `ln`, `fn`) |

> **Total cold-load transfer:** **`~1.05 MB` gzip** (plus only the few PMTiles byte ranges intersecting the initial Victoria Harbour viewport).

---

## 6. Frontend Architecture & Data Presentation (`web/`)

Built with **React 18**, **TypeScript**, **Vite 6**, **Zustand 5** ([`appStore.ts`](file:///home/antigravity/hk-chronobuild/web/src/stores/appStore.ts)), and **MapLibre GL JS 5** ([`MapView.tsx`](file:///home/antigravity/hk-chronobuild/web/src/components/MapView.tsx)).

### 6.1 Map Rendering Layers & Visual Encoding
The map renders five coordinated WebGL layers (in order):
1. `buildings-3d-flat` (`fill`, `minzoom: 12`): LandsD footprints lacking verified height data, rendered flat without inventing height.
2. `buildings-3d-extrusion` (`fill-extrusion`, `minzoom: 12`): Extruded 3D buildings using official LandsD elevations — `fill-extrusion-base = eb`, and `fill-extrusion-height = 0` for sloped hillside podiums (`sp == 1`), `et` (`tower.TopHeight − podium.BaseHeight`) for multi-tier podium towers anchored flush over omitted intermediate decks, and `eb + h` for all other buildings (flattened smoothly to `0` in 2D mode; see [`docs/DATA_ADJUSTMENTS.md`](./DATA_ADJUSTMENTS.md)).
3. `buildings-points` (`circle`): Territory-wide BD points visible at all zoom levels (`Z9.5–Z19.5`); matched points dim to `0.1` opacity above `Z13.2` so 3D extrusions take visual focus while unmatched BD points remain visible.
4. `buildings-highlight-pts` (`circle`): Highlights newly permitted buildings for the active playback year in Timeline mode.
5. `buildings-selected-pts` (`circle`): Pinpoint ring at the selected BD record's coordinates.

**Chronological Color Scale ([`web/src/map/palette.ts`](file:///home/antigravity/hk-chronobuild/web/src/map/palette.ts)):**
- **Standard palette:** Warm-to-cool historical gradient across 9 decades — Pre-1950 Crimson (`#F05252`) → 1950s Orange (`#F97316`) → 1960s Amber (`#FBBF24`) → 1970s Yellow (`#FDE047`) → 1980s Lime (`#A3E635`) → 1990s Emerald (`#34D399`) → 2000s Cyan (`#22D3EE`) → 2010s Blue (`#3B82F6`) → 2020+ Violet (`#A78BFA`).
- **Color-blind-safe toggle:** Switches all layers, legends, and cards to a perceptually uniform **Viridis** scale.
- **Unknown / Unmatched structures:** Neutral slate (`#94A3B8` Light / `#374151` Dark), toggleable via *"Show unknown / village houses"*.

### 6.2 User Interface & Interactive Features
- **Top Bar ([`TopBar.tsx`](file:///home/antigravity/hk-chronobuild/web/src/components/TopBar.tsx)):**
  - Bilingual brand lockup (`香港樓宇時光機` in ZH; 3-row stacked `Hong Kong / Building / Timeline` in EN).
  - **Lazy bilingual search** ([`search.ts`](file:///home/antigravity/hk-chronobuild/web/src/utils/search.ts)): Normalizes full-width characters/punctuation and ranks matches across current Chinese/English building names, **former names** (tagged with a "Formerly" badge), addresses, and occupation permit numbers.
  - **18-District selector** (flies smoothly to district bounds), **View Mode switcher** (`Age Map` / `Timeline` / `Single Year`), **Birth-Year Explorer** button, **Light/Dark theme toggle** (Light default), **ZH/EN toggle**, and **About / Controls (`i`) modal**.
- **Year & Market HUD ([`YearDisplay.tsx`](file:///home/antigravity/hk-chronobuild/web/src/components/YearDisplay.tsx)):**
  - Live cumulative & annual building counts and median building age for the selected year.
  - **Market Pulse (RVD):** Latest Private Domestic Price Index (with YoY %), Rent Index, Mass Residential average HK\$/ft², and Land Registry YTD residential S&P contract volume.
  - Quick **Usage filters** (`All` / `Residential` / `Commercial` / `Industrial` / `Others`) and **Show Unknown / Village Houses** toggle.
- **Interactive Timeline ([`Timeline.tsx`](file:///home/antigravity/hk-chronobuild/web/src/components/Timeline.tsx)):**
  - Play / Pause (`Space`), year steppers (`←` / `→`), playback speeds (`1×`, `2×`, `5×`, `10×`), **`Current` (`最新`)** one-click return button, and interactive **SVG permit histogram (`1947–2025`)** with a toggleable **RVD Price Index trendline overlay (`1979–2026`)**.
- **Building Detail Panel ([`BuildingPanel.tsx`](file:///home/antigravity/hk-chronobuild/web/src/components/BuildingPanel.tsx)):**
  - Shows permit year, approximate age, **Former Names** with source badges (`RVD archive`, `LandsD podium`, `BD record`), bilingual address, district, usage, block type, physical height, HKPD base–roof elevation, storeys, permit date & number, BD Block ID, and transparent **Match Quality** (`High (point-in-polygon)`, `Medium (tower/podium aligned)`, `Medium (linked via podium)`, `Low (within 5 m)`, etc.).
  - **Multi-footprint awareness:** When clicking a secondary polygon (e.g., a `podium-inherited` tower wing or a `tower-linked-podium`), renders that specific clicked polygon's LandsD name, block type, height, elevation, storeys, and match method while keeping the linked BD permit record.
  - **Property Market Context:** Matches **Housing Authority TPS** transaction medians (`HK$/ft²`, median price, 12-month deals, discount %) for TPS estates; displays **RVD Regional Market Reference** (HK Island / Kowloon / NT average price psf, rent psf, yield %, YoY % by domestic class A–E, office sub-district grade, retail, or industrial); and provides one-click external deep links to **Centadata**, **Midland Realty**, and **RVD Property Info Online (PIO)**.
  - Actions: **View same-year buildings** (`同年落成`) and **Copy shareable deep link**.
- **Birth-Year Explorer ([`BirthYearModal.tsx`](file:///home/antigravity/hk-chronobuild/web/src/components/BirthYearModal.tsx)):**
  - *"What did Hong Kong look like when you were born?"* — calculates how many surviving buildings existed in the user's birth year, lets them jump to that year on the map, and renders a downloadable **portrait PNG share card** locally on an HTML5 `<canvas>`.
- **Map Controls & URL State ([`MapControls.tsx`](file:///home/antigravity/hk-chronobuild/web/src/components/MapControls.tsx), [`urlState.ts`](file:///home/antigravity/hk-chronobuild/web/src/utils/urlState.ts)):**
  - Zoom, compass/reset north, 2D/3D toggle, **Street / Satellite basemap toggle**, copy link, and PNG map snapshot export.
  - Bi-directional URL query sync (`year`, `mode`, `lang`, `theme`, `basemap`, `district`, `building`, `lat`, `lng`, `zoom`, `pitch`, `bearing`) so any view or building can be bookmarked and shared verbatim (with Open Graph `og-image.png` preview card).

---

## 7. Cloud Infrastructure & Automated Daily Operations

### 7.1 Production Hosting Stack (`https://hkbtl.kcth.dev`)
- **Amazon S3 (`hkbtl-kcth-dev`, `ap-east-1` Hong Kong):** Private bucket (`Block all public access = ON`), accessed exclusively by CloudFront via **Origin Access Control (OAC)**.
- **Amazon CloudFront (`E3BFG7O273ATM0`):**
  - Price class: All Edge Locations (includes Hong Kong PoP).
  - TLS certificate: AWS ACM (`us-east-1`) for `hkbtl.kcth.dev`, `Redirect HTTP to HTTPS`.
  - Cache policy: `CachingOptimized` (respects S3 `Cache-Control` and caches HTTP `206` byte-Range requests).
  - Security headers: AWS managed `SecurityHeadersPolicy` (HSTS, `X-Frame-Options: SAMEORIGIN`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`).
  - Viewer Request Function: `hkbtl-viewer-request` (`cloudfront-js-2.0`, `AUTH_ENABLED = false` in production) for clean SPA fallback routing.
- **Cloudflare DNS (`kcth.dev`):** `CNAME hkbtl → dn4z25k7uswl5.cloudfront.net` set to **DNS-only (Grey Cloud)**.
- **Deploy Script ([`deploy/deploy-s3-cloudfront.sh`](file:///home/antigravity/hk-chronobuild/deploy/deploy-s3-cloudfront.sh)):** Pre-compresses all `.js`, `.css`, `.json`, `.geojson`, `.svg`, and `.html` assets with `gzip -9` and uploads with `Content-Encoding: gzip`, uploads `buildings-3d.pmtiles` **raw** (`application/octet-stream`), uploads `index.html` last with `no-cache`, and creates a CloudFront invalidation (`--invalidate-all` whenever PMTiles or detail shards change).

### 7.2 Automated Daily Update Pipeline ([`.github/workflows/data-update.yml`](file:///home/antigravity/hk-chronobuild/.github/workflows/data-update.yml))
Runs daily at **04:00 HKT (`0 20 * * *` UTC)** plus manual `workflow_dispatch` (`mode: auto | market-only | full`, `force: true/false`):

1. **`check` (~15s/day, zero installs):** Runs `python3 -m pipeline.check_updates` against all 6 upstream HKSAR sources and compares live fingerprints with [`data/reports/source-fingerprints.json`](file:///home/antigravity/hk-chronobuild/data/reports/source-fingerprints.json). If nothing changed, the workflow exits immediately.
2. **`update-market` (~45s, zero installs):** Runs only when RVD Market, Land Registry, or HA TPS changed. Executes `python3 -m pipeline.fetch_market_data --force --validate`, gzips and uploads `/data/market-stats.json` to S3, invalidates `/data/market-stats.json` on CloudFront, updates the `market` block of `source-fingerprints.json`, and commits back to `main` with `[skip ci]`.
3. **`update-full` (~15–20 min, ~1×/month when LandsD/BD/RVD Names change):** Installs `tippecanoe`, Python 3.12 deps, and Node 22 deps; runs `python -m pipeline.run --stage all --force`; runs `pytest` and `vitest` safety gates; builds and deploys via `./deploy/deploy-s3-cloudfront.sh --invalidate-all`; updates all fingerprints in `source-fingerprints.json`; and commits updated tracked manifests back to `main` with `[skip ci]` (which also prevents GitHub from auto-pausing scheduled workflows).

---

## 8. Testing, Quality Gates & Known Limitations

### 8.1 Automated Verification
- **Python unit tests ([`pipeline/tests/test_pipeline.py`](file:///home/antigravity/hk-chronobuild/pipeline/tests/test_pipeline.py)):** **19 tests** covering strict date parsing, HK coordinate bounds, HKPD height derivation, CSV BOM normalization, Tower/Podium disambiguation, conflict ambiguity, IFC 2 swapped-label matching, offset & donut-cutout rerouting, storey-leak prevention, podium inheritance + multi-phase guards, RVD archive rename diffing, market unit conversions, FNV-1a sharding, and freshness fingerprint comparison/merging.
- **Frontend tests ([`web/src/__tests__/app.test.ts`](file:///home/antigravity/hk-chronobuild/web/src/__tests__/app.test.ts)):** **18 Vitest tests** + strict TypeScript (`tsc --noEmit`) covering bilingual locale key parity (`en.json` ↔ `zh-HK.json`), age formatting, MapLibre filter & single-pass color expressions (`fid` priority over `id`), bilingual & former-name search, URL round-trip parsing, store actions (`jumpToCurrent`, theme/basemap toggles), and market/TPS helpers.
- **Asset QA gate ([`pipeline/validate.py`](file:///home/antigravity/hk-chronobuild/pipeline/validate.py)):** Verifies point counts, 256 shard completeness and FNV-1a placement, `[lng, lat]` WGS84 ordering, non-zero permit years, annual sum consistency, PMTiles v3 magic header (`PMTiles\x03`), and market-stats integrity before every deploy.

### 8.2 Known Historical & Data Limitations
- **Surviving private buildings only:** The timeline displays *surviving* private buildings with BD occupation permits as of the latest snapshot. It is **not** a complete historical reconstruction of demolished buildings, past reclamation coastlines, or pre-redevelopment building footprints.
- **Excluded building classes:** Cap. 121 New Territories exempted village houses, Housing Authority public rental housing / HOS blocks without BD private OPs, and government facilities appear as accurate neutral-grey 3D footprints without fabricated ages.
- **Multi-phase complexes:** Where multiple BD occupation permits with different years fall ambiguously on the same polygon (e.g., Nina Tower, Three Pacific Place), the system intentionally keeps them unassigned (`ambiguous`) rather than guessing.
- **Property price scope (Phase 1):** Uses official aggregate market benchmarks (RVD district/class averages and indices, Land Registry volume, HA TPS transaction summaries) plus external agency/RVD PIO lookup links rather than proprietary building-by-building transaction feeds.
