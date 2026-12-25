# HK ChronoBuild · 香港樓齡時光機

> **Watch Hong Kong grow, one building at a time.**
> 一幢一幢，見證香港的變遷。

An open-source, bilingual (Traditional Chinese / English) interactive 2D & 3D web map exploring Hong Kong's private building stock by occupation permit year using official DATA.GOV.HK / CSDI government open data.

## Highlights

- **Real Government Data**: 51,354 Buildings Department (`BDBIAR`) records across Hong Kong (occupation permit years 1947–2025) paired with Lands Department (`Building` WFS 2.0.0) 3D footprints and HKPD-derived heights across the Victoria Harbour core.
- **Static-First Architecture**: Offline Python geospatial pipeline generates compact browser-ready JSON/GeoJSON assets. No database, no backend, no API keys required.
- **Interactive Time Machine**: Playable timeline with `1×`, `2×`, `5×`, `10×` speeds, SVG annual permit histogram scrubbing, single-year exploration (`同年落成`), and newly revealed building highlights.
- **Bilingual Search & Filters**: Fast local Traditional Chinese & English search (handles full-width characters), 18-district selector, usage/decade filters, and color-blind-safe palette toggle.
- **Birth-Year Explorer**: 「你出世嗰年，香港係點？」 with downloadable portrait PNG summary card.
- **AWS Ubuntu Ready**: Includes production Nginx config, automated Ubuntu setup script, and Docker Compose setup.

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
- `--footprints-region pilot|harbour|full` (default: `harbour`)
- `--local-file /path/to/BDBIAR.zip` (offline import)
- `--force` (re-download cached raw data)

### 2. Run the Web App

```bash
cd web
npm install
npm run dev
```

### 3. Tests & Production Build

```bash
# Python tests
pipeline/.venv/bin/pytest pipeline/tests -v

# Frontend tests, typecheck, and build
cd web
npm test
npm run typecheck
npm run build
```

## Deploy on AWS EC2 Ubuntu

See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for step-by-step instructions using either:
- **Nginx + setup script**: `sudo bash deploy/setup-ubuntu.sh`
- **Docker Compose**: `docker compose up -d --build`

## Data Sources & Attribution

- **Buildings Department (`屋宇署`)**: [Building information and age records](https://data.gov.hk/en-data/dataset/hk-bd-opendata-building-information)
- **Lands Department (`地政總署`)**: [Building (CSDI WFS)](https://data.gov.hk/en-data/dataset/hk-landsd-openmap-landsd-building)
- **Basemap**: OpenStreetMap contributors & CARTO Dark Matter

## Historical Accuracy Note

This visualization shows available existing private building records according to their occupation permit dates. It does not reconstruct demolished buildings, missing records, public housing not in BD private records, or historical coastlines.

## License

Code is licensed under the [MIT License](LICENSE), separately from Hong Kong government open data terms.
