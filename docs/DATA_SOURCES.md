# Official Data Sources

## 1. Building Information and Age Records (Primary — P0)

- **Provider**: Buildings Department, HKSAR (`屋宇署`)
- **Dataset ID**: `hk-bd-opendata-building-information` (layer: `BDBIAR`)
- **Portal Page**: https://data.gov.hk/en-data/dataset/hk-bd-opendata-building-information
- **Direct Download**: https://static.csdi.gov.hk/csdi-webpage/download/0e55c533715b5da3ae0ca6e6024e90b4/csv
- **Schema View**: https://static.csdi.gov.hk/csdi-webpage/view/0e55c533715b5da3ae0ca6e6024e90b4/sds_view
- **Format**: ZIP archive (`Building_information_and_age_records_CSV.zip`) containing UTF-8-BOM CSV (`BDBIAR_gdb_BDBIAR_converted.csv`)
- **Update Frequency**: Yearly
- **Coverage**: Private building records with occupation permit metadata; does not include all public housing estates or demolished buildings.

## 2. Building Footprints & Heights (3D — P1)

- **Provider**: Lands Department, HKSAR (`地政總署`)
- **Dataset ID**: `hk-landsd-openmap-landsd-building` / `landsd_rcd_1637211194312_35158`
- **Portal Page**: https://data.gov.hk/en-data/dataset/hk-landsd-openmap-landsd-building
- **CSDI Portal**: https://portal.csdi.gov.hk/geoportal/?datasetId=landsd_rcd_1637211194312_35158&lang=en
- **WFS 2.0.0 Endpoint**: `https://portal.csdi.gov.hk/server/services/common/landsd_rcd_1637211194312_35158/MapServer/WFSServer`
- **Format**: GeoJSON (`outputFormat=geojson`, EPSG:4326 `MultiPolygon`), paginated (`count=2000`, `startIndex=<offset>`)
- **Update Frequency**: Monthly
- **Vertical Datum**: Hong Kong Principal Datum (HKPD) metres for `BaseHeight` and `TopHeight`.

## 3. Names of Buildings — Current & 2020–2026 Archive (Name Enrichment — P1)

- **Provider**: Rating and Valuation Department, HKSAR (`差餉物業估價署`)
- **Dataset ID**: `hk-rvd-tsinfo_rvd-names-of-buildings`
- **Portal Page**: https://data.gov.hk/en-data/dataset/hk-rvd-tsinfo_rvd-names-of-buildings
- **Current XML Feeds**:
  - Urban (HK Island & Kowloon): `https://www.rvd.gov.hk/datagovhk/bnb-u.xml`
  - New Territories: `https://www.rvd.gov.hk/datagovhk/bnb-nt.xml`
- **Historical Archive API**: `https://api.data.gov.hk/v1/historical-archive/` (queried with `http://` archive keys, one earliest snapshot per year from `2020` to `2026`)
- **Purpose**: Keeps territory-wide bilingual building names up to date where `BDBIAR` or LandsD podium polygons lag behind official renames, and surfaces verified `2020–2026` rename history.

## 4. Basemap Tiles

- **Provider**: CARTO Dark Matter GL style (`https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json`)
- **Data Attribution**: © OpenStreetMap contributors, © CARTO
- **API Key**: Not required.

## Terms of Use & Attribution

Data from DATA.GOV.HK and CSDI Portal is used subject to the HKSAR Government Terms and Conditions of Use for Open Data. Software source code is licensed separately under MIT.
