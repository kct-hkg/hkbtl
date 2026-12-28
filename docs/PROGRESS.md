# Hong Kong Building Timeline (香港樓宇時光機) — Progress Log

## Milestone Summary (2026-12-21)

### Completed
- **Phase 0 — Real Open-Data Feasibility & Profiling**
  - Verified and downloaded official Buildings Department (`BDBIAR`) CSV ZIP (`17,088,026` bytes UTF-8-BOM CSV).
  - Profiled exact dataset metrics in `data/reports/data-profile.json` and `docs/DATA_QUALITY.md`:
    - **51,354** total records, all **51,354** with valid WGS84 coordinates in Hong Kong (`lat` `22.192463–22.546700`, `lng` `113.853642–114.430761`).
    - **50,575** valid `YYYY-MM-DD` occupation permit dates (`1947–2025`, 0 malformed dates), **779** missing dates preserved as `null`.
    - All **51,354** `NSEARCH1_E` Block IDs unique.
    - Types: `Tower` (`45,028`), `Podium` (`6,326`). Usages: `Residential/Composite` (`40,722`), `Others` (`4,269`), `Office/Commercial` (`4,072`), `Industrial` (`2,291`).
  - Verified Lands Department `Building` WFS 2.0.0 (`landsd_rcd_1637211194312_35158`) and documented schema, HKPD height derivation, and ID mismatch in `docs/3D_FEASIBILITY.md`.

- **Phase 1 & Phase 2 — Python Pipeline & Real 2D/3D Victoria Harbour Assets**
  - Built reproducible Python geospatial pipeline in `pipeline/` (`download.py`, `inspect_data.py`, `normalize.py`, `download_footprints.py`, `process_geometry.py`, `match_buildings.py`, `generate_statistics.py`, `export_geojson.py`, `validate.py`, `run.py`).
  - Fetched **12,074** active Victoria Harbour core LandsD building footprints (`22.270, 114.140, 22.312, 114.192`):
    - **11,371** with verified physical height (`TopHeight - BaseHeight` > 0 m HKPD).
    - **7,246** with bilingual building names; **1** invalid polygon repaired.
  - Spatial matching in `EPSG:2326` (Hong Kong 1980 Grid):
    - **7,703 / 8,047** in-bbox BD records matched (**95.7%**), **6,984** high-confidence (**86.8%**).
    - **7,057 / 12,074** footprints assigned age records; **78** ambiguous polygons (`206` conflicting-year records) conservatively held unassigned.
    - `validate.py`: **PASS** (exact counts, `[lng, lat]` WGS84 ordering, zero fabricated years/heights).
  - Exported gzip-friendly static assets in `web/public/data/`:
    - `buildings-points.geojson`: 7.9 MB raw / **0.69 MB gzip**
    - `buildings-3d.geojson`: 5.7 MB raw / **1.10 MB gzip**
    - `building-details.json`: 33 MB raw / **2.74 MB gzip**
    - `search-index.json`: 11 MB raw / **1.61 MB gzip**
    - `statistics.json`: **13 KB**
    - `metadata.json`: **1.8 KB**

- **Phase 3 — React + TypeScript + MapLibre GL JS Frontend & AWS Ubuntu Deployment**
  - Built dark architectural full-screen web app (`web/`) with Vanilla CSS tokens & glassmorphic panels.
  - WebGL `fill-extrusion` (3D verified heights), flat `fill` (missing heights), and `circle` (territory-wide 51,354 points + unmatched fallback).
  - Modes: `樓齡地圖` (Age Map), `時光機` (Time Machine with Play/Pause/Reset/Step, `1×`/`2×`/`5×`/`10×`, SVG histogram scrubbing), `同年落成` (Same Year).
  - Features: Bilingual `zh-HK` (default) / `en` UI, local full-width-normalized search, 18-district selector, usage/decade filters, colorblind-safe palette toggle, 2D/3D toggle, PNG screenshot export, URL state sync, Birth-Year Explorer (`你出世嗰年，香港係點？`) with downloadable PNG share card, and About/Limitations modal.
  - AWS EC2 Ubuntu hosting assets: `deploy/nginx.conf`, `deploy/setup-ubuntu.sh`, `Dockerfile`, `docker-compose.yml`, `docs/DEPLOYMENT.md`.

### Verification Results
- **Python tests (`pytest`)**: `9 passed` (`pipeline/tests/test_pipeline.py`).
- **Frontend tests (`vitest`)**: `9 passed` (`web/src/__tests__/app.test.ts`).
- **TypeScript (`tsc --noEmit`)**: `0 errors`.
- **Production build (`vite build`)**: `0 errors` (`index.js` 20.53 kB gzip, `index.css` 13.73 kB gzip, `react.js` 45.44 kB gzip, `maplibre.js` 285.74 kB gzip).
- **Browser verification (`http://127.0.0.1:4173`)**:
  - Real 3D Victoria Harbour map rendered cleanly with CARTO Dark Matter basemap.
  - Verified live data: `2025` (`50,575` dated, `+299`), `1970` (`7,714` dated, `+480`), `1997` (`35,662` dated, `+739`).
  - Verified `Jardine House` (`怡和大廈`): `1974-05-21`, permit `H89/74`, height `178.3 m` (`3.7 – 182.0 m HKPD`), `48` storeys.
  - Verified Birth-Year modal (`1992`: `30,271` cumulative, `+895` same year), About modal, English/Traditional Chinese toggle.
  - Fixed two minor polish items spotted during verification: added inline SVG favicon (removes `favicon.ico` 404) and fixed `390x844` mobile top-bar search overflow + attribution bar placement.

### Live AWS EC2 Deployment (2026-12-22)
- Deployed **HK ChronoBuild** to `https://hb1.arthropok.com` (`54.250.150.203`, Ubuntu 24.04.4 LTS) via **Docker Compose** on the system `default` Docker daemon (`unix:///var/run/docker.sock`), keeping rootless `hummingbot-*` and `condor-bot` containers untouched.
- **Let's Encrypt TLS**: Issued certificate for `hb1.arthropok.com` (issuer `Let's Encrypt YE1`, expires `2027-03-22`) via `certbot certonly --webroot -w /var/www/certbot`. Enabled `certbot.timer` with reload hook `/etc/letsencrypt/renewal-hooks/deploy/reload-hk-chronobuild.sh`; `sudo certbot renew --dry-run --no-random-sleep-on-renew` succeeded.
- **Pre-release HTTP Basic Auth**: Enabled `docker-compose.auth.yml` (`COMPOSE_FILE=docker-compose.yml:docker-compose.ssl.yml:docker-compose.auth.yml` in `/home/ubuntu/hk-chronobuild/.env`) with user `herbert` in `.htpasswd`.
- **Verified externally**: `http://hb1.arthropok.com/` → `301` to HTTPS; `https://hb1.arthropok.com/` → `HTTP/2 401` (`Basic realm="HK ChronoBuild Preview"`, `SSL certificate verify ok.`, HSTS header present); `/data/buildings-3d.geojson` → `HTTP/2 401`; `http://hb1.arthropok.com/.well-known/acme-challenge/healthcheck` → `HTTP/1.1 404` (open for renewals).

### RVD Name Enrichment & Rename History (2026-12-23)
- Added `pipeline/enrich_names.py` pulling current RVD *Names of Buildings* (`bnb-u.xml` + `bnb-nt.xml`: **20,104** records) and **7 yearly DATA.GOV.HK Historical Archive snapshots** (`2020–2026`), plus stale ALL-CAPS LandsD `Podium` override from intersecting mixed-case `Tower` footprints.
- Verified exact metrics (`data/reports/name-enrichment-report.json`):
  - **22,214 / 51,354** BD records enriched with unambiguous current RVD names (exact normalized street address + `YearBuild == permitYear`).
  - **986** stale/blank LandsD podium names updated (**129** renamed from their Tower polygon).
  - **6,567** records carry deduplicated former names (**303** `rvd-archive` dated renames, **697** `landsd-podium`, **5,795** `bd-record` after abbreviation/block-suffix noise filtering).
- Verified real examples in exported static assets:
  - `58 Tsun Yip St` (`id=1003909`): current **`Telecom Digital Tower` / `電訊數碼大樓`**, former names **`TY Wider` / `宏開中心`** (`rvd-archive · 2020–2023`) and **`WIDER INDUSTRIAL BUILDING` / `宏開工業大廈`** (`bd-record`).
  - `33 Lockhart Rd` Podium (`fid=298929`) & Tower (`fid=337813`): both **`YF Life Tower` / `萬通保險大廈`**, former **`MassMutual Tower` / `美國萬通大廈`** (`rvd-archive · 2020`).
  - `108 Gloucester Rd` Podium (`fid=231993`): updated to **`Everbright Centre` / `光大中心`**, former **`DAH SING FINANCIAL CENTRE` / `大新金融中心`** (`landsd-podium`).
- Frontend updates: `BuildingPanel` now displays **曾用名稱 / Former names** with provenance badges + RVD attribution; `TopBar` search indexes old & new names and shows `前稱 / Formerly:` subtitles on alias matches; `AboutModal` shows RVD archive coverage.
- Tests: `pytest` **11/11 passed**, `vitest` **10/10 passed**, `tsc --noEmit` + `vite build` **0 errors**, `validate.py` **PASS**.
- Gzipped asset sizes: `building-details.json` **2.85 MB**, `search-index.json` **1.70 MB**, `buildings-3d.geojson` **1.09 MB**, `buildings-points.geojson` **0.64 MB**.

### Outstanding Items / Next Recommended Milestones
- Expand 3D footprints territory-wide (`342,063` polygons) by generating PMTiles vector tiles via Tippecanoe (`deploy/nginx.conf` already sets `Accept-Ranges: bytes` and `.pmtiles` MIME type).
- Add side-by-side year comparison slider (Mode D) and guided camera tours (Central, Kowloon, Wan Chai, TST).
- Optimize `building-details.json` payload size further (omit null properties / shard by district or prefix) if hosting on tight bandwidth.
- Add historical coastline reference layer (clearly labelled) for reclamation storytelling.
