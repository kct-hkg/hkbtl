# Architecture & Engineering Decisions

## ADR-001: Static-First Architecture (No Backend / DB)
- **Decision**: Pre-process government open data offline in Python and serve static JSON/GeoJSON from Nginx.
- **Why**: BD data updates yearly and LandsD updates monthly. Eliminates PostgreSQL/PostGIS hosting cost, latency, and operational risk on a `t3.micro`/`t4g.micro` AWS Ubuntu instance.

## ADR-002: Vanilla CSS + CSS Modules (No Tailwind)
- **Decision**: Use Vanilla CSS design tokens in `web/src/index.css` and component CSS Modules.
- **Why**: Fine-grained control over glassmorphic floating map overlays, typography, RTL/CJK spacing, and reduced-motion rules with zero utility bloat.

## ADR-003: Victoria Harbour Core for Initial 3D Layer
- **Decision**: Default LandsD WFS extraction to `harbour` (`22.270, 114.140, 22.312, 114.192`), covering Central, Admiralty, Sheung Wan, Mid-Levels, Wan Chai, Causeway Bay, TST, West Kowloon, Jordan, Yau Ma Tei, and Hung Hom.
- **Why**: Territory-wide WFS has 342,063 polygons (too large for raw GeoJSON in browsers). The harbour core gives the signature dense 3D skyline in a manageable browser download while all 51,354 territory-wide BD points remain visible and searchable. Pipeline also supports `pilot` and `full` presets for future PMTiles builds.

## ADR-004: Strict Physical Height Derivation
- **Decision**: Compute `heightMeters = TopHeight - BaseHeight` strictly when both HKPD elevations exist and `TopHeight > BaseHeight`.
- **Why**: Hong Kong terrain varies steeply from sea level to Mid-Levels/Peak. Using `TopHeight` directly would falsely make hillside low-rises appear as skyscrapers. Missing heights remain `null` and render flat.

## ADR-005: Conservative Spatial Matching in EPSG:2326
- **Decision**: Never assume BD 7-digit `NSEARCH1_E` equals LandsD 10-digit `BuildingID`. Match by point-in-polygon (`within`) in HK 1980 Grid (`EPSG:2326`) with Tower/Podium type preference, flagging conflicting permit years on the same polygon as ambiguous instead of guessing.
- **Why**: Data accuracy matters more than artificially inflating match rate.

## ADR-006: CARTO Dark Matter Basemap with Built-in Building Layer Hidden
- **Decision**: Use free, CORS-enabled CARTO Dark Matter GL style with proper OSM/CARTO attribution; hide any basemap generic building footprint/extrusion layers on style load.
- **Why**: Zero API keys required, crisp dark maritime aesthetic for Victoria Harbour, and zero z-fighting with official LandsD 3D buildings.
