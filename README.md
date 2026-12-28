# Hong Kong Building Timeline · 香港樓宇時光機

> **Live Site:** [https://hkbtl.kcth.dev](https://hkbtl.kcth.dev)  
> **Watch Hong Kong grow, one building at a time.**  
> 一幢一幢，見證香港的變遷。

An open-source, bilingual (Traditional Chinese / English) interactive 2D & 3D web map exploring Hong Kong's urban evolution by occupation permit year (`1947–2025`), built from official HKSAR government open data (`DATA.GOV.HK` / `CSDI`).

## Highlights

- **Territory-Wide Official Open Data**: **51,354** Buildings Department (`BDBIAR`) private building records (`50,575` dated, `1947–2025`) spatially matched (`96.3%`) in `EPSG:2326` to **341,639** Lands Department 3D building footprints (`235,827` with HKPD-derived physical height) — including conservative tower/podium alignment passes for swapped labels, offset points, donut podiums, and single-year podium wings.
- **Current Names & Rename History**: Enriched with Rating and Valuation Department (*Names of Buildings*, current XML + `2020–2026` archive snapshots) to display current building names alongside historical former names (`rvd-archive`, `landsd-podium`, `bd-record`).
- **Property Market Open Data Overlay**: Integrates RVD Property Market Statistics (`1979–2026`), Land Registry monthly residential S&P counts (`2005–2026`), Housing Authority TPS transaction medians (`157,999` deals across `39` estates), and external links to Centadata, Midland Realty, and RVD PIO.
- **Static-First & High Performance**: Offline Python pipeline compiles all 3D footprints into a single `39.30 MB` PMTiles v3 archive (`HTTP 206` byte-Range streaming), shards building details into `256` FNV-1a JSON files (`~25 KB` gzip on click), and lazy-loads the bilingual search index (`~1.05 MB` gzip cold load). No database, no backend server, and no API keys required.
- **Interactive Time Machine**: Playable timeline (`1×`, `2×`, `5×`, `10×`) with SVG permit histogram, RVD Price Index overlay, `Current` (`最新`) reset button, single-year mode (`同年落成`), and single-pass WebGL 3D selection/highlighting.
- **Bilingual UI, Themes & Basemaps**: Traditional Chinese (default) and English, Light (default) and Dark themes, street map (CARTO) and free Satellite view (Esri World Imagery), 18-district navigation, color-blind-safe Viridis palette, URL deep-link sync, and **Birth-Year Explorer** with downloadable PNG share card.
- **Serverless Hosting & Daily Checks**: Deployed on private Amazon S3 (`ap-east-1`) + CloudFront (`OAC`, `SecurityHeadersPolicy`) with a daily pure-stdlib GitHub Actions freshness check ([`.github/workflows/data-update.yml`](.github/workflows/data-update.yml)).

## Documentation

- [System Design & Data Architecture](docs/SYSTEM_DESIGN.md) — architecture rationale, data acquisition, matching algorithms, frontend layers, and payload budget.
- [AWS S3 + CloudFront Deployment Guide](deploy/AWS_S3_CLOUDFRONT.md) — serverless hosting, Cloudflare DNS-only setup, and automated daily GitHub Actions updates.
- [Legacy EC2 Deployment Guide](docs/DEPLOYMENT.md) — optional Docker Compose / Nginx setup.

## Quick Start

### 1. Run the Python Data Pipeline

```bash
cd pipeline
uv venv .venv
uv pip install --python .venv/bin/python -e ".[dev]"
cd ..
pipeline/.venv/bin/python -m pipeline.run --stage all
```

Optional flags:
- `--footprints-region pilot|harbour|full` (default: `full`)
- `--local-file /path/to/BDBIAR.zip` (offline import)
- `--force` (re-download cached raw data)

*(Requires `tippecanoe` on `PATH` to compile `buildings-3d.pmtiles`.)*

### 2. Run the Web App

```bash
cd web
npm install
npm run dev
```

### 3. Tests & Production Build

```bash
# Python tests (19 tests)
pipeline/.venv/bin/pytest pipeline/tests -v

# Frontend tests (18 tests), typecheck, and build
cd web
npm test
npm run typecheck
npm run build
```

## Deploy

See [deploy/AWS_S3_CLOUDFRONT.md](deploy/AWS_S3_CLOUDFRONT.md) for the recommended **Amazon S3 + CloudFront** deployment (`./deploy/deploy-s3-cloudfront.sh --invalidate-all`), or [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for self-hosted EC2 Ubuntu / Docker Compose.

## Data Sources & Attribution

- **Buildings Department (`屋宇署`)**: [Building information and age records](https://data.gov.hk/en-data/dataset/hk-bd-opendata-building-information)
- **Lands Department (`地政總署`)**: [Building (3D Footprints & Heights)](https://data.gov.hk/en-data/dataset/hk-landsd-openmap-landsd-building)
- **Rating and Valuation Department (`差餉物業估價署`)**: [Names of Buildings](https://data.gov.hk/en-data/dataset/hk-rvd-tsinfo_rvd-names-of-buildings) & [Property Market Statistics](https://data.gov.hk/en-data/dataset/hk-rvd-tsinfo_rvd-property-market-statistics)
- **Land Registry (`土地註冊處`)**: [Monthly Statistics](https://data.gov.hk/en-data/dataset/hk-lr-data5-landreg)
- **Hong Kong Housing Authority (`香港房屋委員會`)**: [TPS Sale Transactions](https://data.gov.hk/en-data/dataset/hk-housing-tpssale-tpssale)
- **Basemaps**: © OpenStreetMap contributors, © CARTO (street map), and Esri / Maxar / Earthstar Geographics (satellite imagery)

## Historical Accuracy Note

This visualization shows available existing private building records according to their occupation permit dates. It does not reconstruct demolished buildings, missing records, historical coastlines, or pre-redevelopment geometry. New Territories exempted village houses (Cap. 121), public housing estates without private occupation permits, and government facilities appear as neutral grey Lands Department 3D footprints without invented ages or heights.

## License

Code is licensed under the [MIT License](LICENSE), separately from Hong Kong SAR government open data terms.
