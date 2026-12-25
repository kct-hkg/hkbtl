# 3D Building Data Feasibility Report

## Summary

The Lands Department **Building** dataset (`landsd_rcd_1637211194312_35158`) is publicly accessible without authentication or API keys via an OGC **WFS 2.0.0** endpoint that returns GeoJSON polygons with HKPD elevations and bilingual building names.

## Verified Endpoint

```text
https://portal.csdi.gov.hk/server/services/common/landsd_rcd_1637211194312_35158/MapServer/WFSServer
```

Sample query:

```text
?service=WFS&version=2.0.0&request=GetFeature&typeNames=Building&outputFormat=geojson&count=2000&startIndex=0&bbox=22.273,114.148,22.288,114.172,urn:ogc:def:crs:EPSG::4326
```

- **Axis order for WFS 2.0.0 `bbox` with `urn:ogc:def:crs:EPSG::4326`**: `minLat,minLng,maxLat,maxLng`
- **Returned GeoJSON CRS**: `EPSG:4326` in standard `[longitude, latitude]` order (`MultiPolygon`)
- **Pagination**: `count=2000` with `startIndex` works reliably
- **Total territory-wide count**: `342,063` features (`resultType=hits`)
- **Central / Admiralty pilot (`22.273,114.148,22.288,114.172`)**: `3,612` features
- **Sample quality** (first 2,000 in pilot): `1,877 / 2,000` (93.9%) have both `BaseHeight` and `TopHeight`; `1,164 / 2,000` (58.2%) have bilingual names.

## Height Derivation Requirement

`TopHeight` and `BaseHeight` are elevations in metres relative to the **Hong Kong Principal Datum (HKPD)**, NOT height above local ground. Physical building height is strictly:

```text
heightMeters = TopHeight - BaseHeight  (when both exist and TopHeight > BaseHeight)
```

Example verified records from Central:
- **Chater House (遮打大廈)**: `BaseHeight = 3.7 m`, `TopHeight = 127.5 m` → `123.8 m` (`25 storeys`)
- **Jardine House (怡和大廈)**: `BaseHeight = 3.7 m`, `TopHeight = 182.0 m` → `178.3 m` (`48 storeys`)
- **City Hall (大會堂)**: `BaseHeight = 3.7 m`, `TopHeight = 21.9 m` → `18.2 m`

## Join Key Compatibility

- Buildings Department `NSEARCH1_E` is a **7-digit Block ID** (e.g. `5216949`).
- Lands Department `BuildingID` is a **10-digit ID** (e.g. `1103125246`).
- They are **not** the same identifier namespace. Spatial matching in **Hong Kong 1980 Grid (`EPSG:2326`)** using point-in-polygon containment, Tower/Podium type disambiguation, conflict detection, and conservative proximity fallback (`≤ 5 m`) is required.

## Territory-Wide Volume & PMTiles Path

- Default browser preset (`harbour`: `22.270,114.140,22.312,114.192`) captures the Victoria Harbour skyline in compact GeoJSON for fast WebGL rendering.
- Expanding all `342,063` polygons across Hong Kong as raw GeoJSON would be ~100–200 MB uncompressed; territory-wide 3D expansion should generate vector tiles (Tippecanoe → `buildings.pmtiles`) served with HTTP `Accept-Ranges: bytes` (already configured in `deploy/nginx.conf`).

## Alternative 3D Dataset (`3D-BIT00`)

`hk-landsd-openmap-development-hkms-digital-3d-bit00` distributes MAX/3DS/FBX/VRML meshes via HK Map Service — useful for architectural rendering, but unnecessarily heavy for thematic age-colouring compared with clean extruded WFS footprints.
