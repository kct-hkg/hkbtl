# Implementation Plan

## Phase 0 — Data Feasibility & Profiling
1. Download Buildings Department (`BDBIAR`) CSV ZIP from CSDI and cache with SHA-256 manifest.
2. Profile exact CSV schema, encoding (`utf-8-sig`), date format (`YYYY-MM-DD`), nulls, duplicates, coordinate bounds, districts, building types, and usages.
3. Probe Lands Department `Building` WFS 2.0.0 (`landsd_rcd_1637211194312_35158`) schema, CRS, pagination, height fields, and ID compatibility.
4. Record findings in `docs/DATA_SOURCES.md`, `docs/DATA_DICTIONARY.md`, `docs/DATA_QUALITY.md`, and `docs/3D_FEASIBILITY.md`.

## Phase 1 — Real-Data 2D Time Machine
1. Normalize all 51,354 BD records into Parquet with strict date parsing and coordinate validation.
2. Export compact WGS84 GeoJSON points (`buildings-points.geojson`), details lookup (`building-details.json`), search index (`search-index.json`), precomputed statistics (`statistics.json`), and metadata (`metadata.json`).
3. Build MapLibre GL JS dark map with WebGL circle layers, timeline slider, Play/Pause/Reset/Step, `1×`/`2×`/`5×`/`10×` playback, SVG histogram scrubbing, bilingual UI (`zh-HK` default / `en`), building panel, legend, and About modal.

## Phase 2 — Real-Data 3D Buildings (Victoria Harbour Core)
1. Paginate LandsD WFS 2.0.0 for the Victoria Harbour core preset (`harbour`: Sheung Wan, Central, Admiralty, Wan Chai, Causeway Bay, TST, West Kowloon, Jordan, Yau Ma Tei, Hung Hom).
2. Validate/repair polygon geometry, derive physical height strictly as `TopHeight - BaseHeight` (HKPD m).
3. Project to EPSG:2326 (HK 1980 Grid) and match BD points to LandsD polygons with Tower/Podium disambiguation, conflict detection (never guess conflicting permit years), and 5 m proximity fallback.
4. Export `buildings-3d.geojson` and `data/reports/matching-report.json`.
5. Render MapLibre `fill-extrusion` for verified heights, flat `fill` for null heights, `buildings-points` fallback everywhere else, 2D/3D toggle, and newly revealed year highlighting.

## Phase 3 — Product Polish & AWS Ubuntu Deployment
1. Local bilingual search with full-width normalization and ranking.
2. 18-district selector, usage filters, decade legend filter, color-blind palette toggle.
3. Shareable URL synchronization and PNG screenshot export.
4. Birth-year explorer modal (`你出世嗰年，香港係點？`) with downloadable portrait PNG card.
5. AWS EC2 Ubuntu hosting files: `deploy/nginx.conf`, `deploy/setup-ubuntu.sh`, `Dockerfile`, `docker-compose.yml`, `docs/DEPLOYMENT.md`.
6. Full verification: pytest, vitest, tsc, vite build, headless browser screenshots.
