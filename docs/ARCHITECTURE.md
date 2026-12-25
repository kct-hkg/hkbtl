# Architecture

## Static-First Design

```text
DATA.GOV.HK / CSDI
  ├── Buildings Department CSV ZIP (51,354 records, WGS84)
  └── Lands Department Building WFS 2.0.0 (EPSG:4326 MultiPolygons + HKPD heights)
          │
          ▼
Python Pipeline (pipeline/)
  download → profile → normalize → download_footprints → process_geometry
  → match_buildings (EPSG:2326) → generate_statistics → export_geojson → validate
          │
          ▼
Static Assets (web/public/data/)
  ├── buildings-points.geojson    (All 51,354 BD points)
  ├── buildings-3d.geojson        (Victoria Harbour core footprints & heights)
  ├── building-details.json       (Full bilingual metadata keyed by Block ID)
  ├── search-index.json           (Compact local bilingual search array)
  ├── statistics.json             (Precomputed annual/decade/district/usage stats)
  └── metadata.json               (Provenance, timestamps, checksums, coverage)
          │
          ▼
Browser Application (React + TypeScript + Vite + MapLibre GL JS + Zustand)
  Zero backend · Zero database · Zero API keys · WebGL GPU rendering
```

## Key Performance Choices

1. **No GeoJSON Rebuilds During Playback**: MapLibre layers are loaded once; changing years, modes, usages, districts, or decades only calls `map.setFilter()` and lightweight paint updates.
2. **Split Geometry vs. Details**: Map features carry tiny single-letter properties (`id`, `y`, `t`, `u`, `d`, `m`, `h`, `ne`, `nt`, `bt`, `mc`) while full bilingual addresses, permit dates, and elevation fields live in `building-details.json` fetched once.
3. **Graceful 2D/3D Blending**: Outside the 3D coverage bbox or for unmatched records, all 51,354 official BD points remain crisp and interactive. Inside the 3D zone at `zoom >= 13`, matched point dots fade softly behind their extruded polygons.
4. **Honest Missing Data**: Footprints with missing `TopHeight` or `BaseHeight` render as flat polygons (`fill` layer), never extruded with invented heights. Unmatched footprints stay slate grey (`#374151`).
5. **AWS Ubuntu Static Hosting**: Nginx compresses JSON/GeoJSON with gzip level 6, serves `.pmtiles` with `Accept-Ranges: bytes`, caches `/assets/` immutably, and supports SPA routing.
