# Hong Kong Building Timeline — 香港樓宇時光機 — Project Specification

> **Watch Hong Kong grow, one building at a time.**
> 一幢一幢，見證香港的變遷。

An interactive, open-source, bilingual 3D visualization of Hong Kong's existing private building stock using official Hong Kong government open data (DATA.GOV.HK / CSDI).

## 1. Project Identity

| Item | Specification |
| --- | --- |
| Project name | Hong Kong Building Timeline |
| Chinese name | 香港樓宇時光機 |
| Repository name | `kct-hkg/hkbtl` |
| Application type | Static-first interactive web application |
| Languages | Traditional Chinese (`zh-HK`, default) and English (`en`) |
| Data sources | Buildings Department (`BDBIAR`), Lands Department (`Building` 3D), RVD (`Names of Buildings` & `Property Market Statistics`), Land Registry, Housing Authority (`TPS`) |
| Backend / DB | None required (offline Python pipeline generates static assets) |
| Authentication | None (public at `https://hkbtl.kcth.dev`) |
| Hosting target | Amazon S3 (`ap-east-1`) + CloudFront (`OAC`) |
| Code licence | MIT (separately from HK government open data terms) |
| Rendering engine | WebGL via MapLibre GL JS |

## 2. Visual Design

Dark architectural visualization on a full-screen map:
- Background `#080D14`, Water `#0A1624`, Land `#151D28`, Roads `#263444`
- Panel `#101923E6` with subtle glass blur and `#FFFFFF15` border
- Primary text `#F1F5F9`, Secondary text `#94A3B8`, Active accent `#38BDF8`, Selected `#FFFFFF`
- Typography: `Inter` (EN), `Noto Sans TC` (zh-HK), `JetBrains Mono` (years & stats)

### Building Age Colour Palette

| Occupation Permit Year | Colour | Hex |
| --- | --- | --- |
| Before 1950 | Coral red | `#F05252` |
| 1950–1959 | Orange | `#F97316` |
| 1960–1969 | Amber | `#FBBF24` |
| 1970–1979 | Yellow | `#FDE047` |
| 1980–1989 | Lime | `#A3E635` |
| 1990–1999 | Emerald | `#34D399` |
| 2000–2009 | Cyan | `#22D3EE` |
| 2010–2019 | Blue | `#3B82F6` |
| 2020 onwards | Violet | `#A78BFA` |
| Unknown | Slate grey | `#374151` |

A colour-blind-safe sequential palette (Viridis/Cividis-inspired) is also provided as a toggle.

## 3. Official Government Datasets

### Dataset A — Buildings Department (`BDBIAR`, P0)
- Page: `https://data.gov.hk/en-data/dataset/hk-bd-opendata-building-information`
- Direct download: `https://static.csdi.gov.hk/csdi-webpage/download/0e55c533715b5da3ae0ca6e6024e90b4/csv`
- Schema: `https://static.csdi.gov.hk/csdi-webpage/view/0e55c533715b5da3ae0ca6e6024e90b4/sds_view`
- Provides bilingual address, district, region, Block ID (`NSEARCH1_E`), occupation permit number (`NSEARCH2_E`), occupation permit date (`NSEARCH3_E`), building type (`NSEARCH4_E`: Tower/Podium), usage (`NSEARCH5_E`), WGS84 `LATITUDE`/`LONGITUDE`.

### Dataset B — Lands Department `Building` Polygons & Heights (P1)
- Page: `https://data.gov.hk/en-data/dataset/hk-landsd-openmap-landsd-building`
- CSDI Portal: `https://portal.csdi.gov.hk/geoportal/?datasetId=landsd_rcd_1637211194312_35158&lang=en`
- WFS 2.0.0 endpoint: `https://portal.csdi.gov.hk/server/services/common/landsd_rcd_1637211194312_35158/MapServer/WFSServer`
- Physical height MUST be derived as `TopHeight - BaseHeight` (HKPD m) only when both exist and `TopHeight > BaseHeight`. Never invent heights.

## 4. Architecture

Static-first pipeline:
1. Python geospatial pipeline (`pipeline/`) downloads, profiles, normalizes, matches points to polygons in EPSG:2326 (HK 1980 Grid), computes statistics, and exports optimized static assets.
2. Frontend (`web/`) loads static JSON/GeoJSON assets into MapLibre GL JS WebGL layers (`circle`, `fill`, `fill-extrusion`). Zero GeoJSON rebuilds during timeline playback — updates use `map.setFilter()`.

## 5. Modes & Key Features

1. **Building Age Map (`age-map` / 樓齡地圖)**: All dated records coloured by occupation permit decade.
2. **Time Machine (`timeline` / 時光機)**: Cumulative playback (`permitYear <= selectedYear`) with Play/Pause/Reset/Step, `1×`/`2×`/`5×`/`10×`, SVG histogram scrubbing, and newly revealed year highlighting.
3. **Single-Year Exploration (`single-year` / 同年落成)**: Show only records with `permitYear === selectedYear`.
4. **Bilingual Search**: Local normalized Chinese/English search across building names, addresses, districts, block IDs, and permit numbers.
5. **District Selector & Usage Filters**: Fly to any of HK's 18 districts and filter by usage or decade.
6. **Birth-Year Explorer (你出世嗰年，香港係點？)**: Explore the city at a chosen birth year and download a shareable portrait PNG summary card.
7. **Shareable URLs**: Sync `year`, `lat`, `lng`, `zoom`, `pitch`, `bearing`, `building`, `district`, `mode`, `lang`.
8. **2D/3D Toggle & PNG Screenshot Export**: Smoothly switch between 3D extruded footprints and 2D flat map, or export the current view as PNG.

## 6. Historical Accuracy & Limitations

- **English**: This visualization shows available building records according to their occupation permit dates. It does not reconstruct every building that existed in each historical year. Demolished buildings, missing records, historical coastlines and changes in building geometry may not be represented.
- **Traditional Chinese**: 本地圖根據現有樓宇資料及佔用許可證（入伙紙）日期，展示香港樓宇的年代分布及發展變化。地圖並非完整的歷史重建，部分已拆卸樓宇、缺失紀錄、歷史海岸線及樓宇外形變化可能未有反映。

## 7. AWS Ubuntu Hosting Target

Designed to run with zero backend overhead on an AWS EC2 Ubuntu 22.04/24.04 instance (`t3.micro` or `t4g.micro`) via either:
- Bare-metal Nginx (`deploy/setup-ubuntu.sh` + `deploy/nginx.conf`), or
- Docker Compose (`Dockerfile` + `docker-compose.yml`).

See `docs/DEPLOYMENT.md` for full setup, security groups, HTTPS via Certbot, and annual refresh instructions.
