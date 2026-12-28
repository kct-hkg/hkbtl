# Hong Kong Building Timeline — Agent Instructions

## Project

Hong Kong Building Timeline (香港樓宇時光機) is an open-source interactive
visualization of Hong Kong building ages using official
Hong Kong government open data.

Read PROJECT_SPEC.md before making architectural decisions.

## Primary objective

Build a beautiful, accurate, performant, bilingual interactive
map that allows users to explore Hong Kong's available building
records by occupation permit year.

The defining feature is an animated historical timeline.

## Working principles

- Prioritize real government data over visual mock-ups.
- Inspect the actual downloaded files before assuming schemas.
- Do not fabricate API endpoints, fields or dataset statistics.
- Do not invent building ages, heights, names or coordinates.
- Preserve original source records.
- Never silently discard invalid or ambiguous data.
- Document assumptions and unresolved issues.
- Prefer simple, maintainable implementations.
- Avoid unnecessary dependencies.
- Keep the application static-first.
- Do not introduce a backend unless there is a documented need.
- Do not require paid services or API keys for the MVP.
- Do not publicly deploy or purchase services without approval.

## Frontend

- React.
- TypeScript with strict type checking.
- Vite.
- MapLibre GL JS.
- Zustand where shared state is required.
- Responsive desktop and mobile layouts.
- Traditional Chinese and English localization.
- Default locale zh-HK, with English toggle.
- Use WebGL map layers instead of DOM building markers.
- Avoid unnecessary React rendering on map interaction.
- Maintain accessible controls and keyboard navigation.

## Data pipeline

- Python.
- Pandas.
- GeoPandas.
- Shapely.
- PyProj.
- Reproducible generation of static data assets.
- Cache source downloads.
- Support local file imports.
- Generate machine-readable and human-readable quality reports.
- Verify input CRS and use appropriate projected coordinates
  for distance calculations.
- Export GeoJSON in WGS84 longitude/latitude order.
- Keep source metadata and attribution information.

## Primary data resource

Buildings Department building information and age records:

https://data.gov.hk/en-data/dataset/hk-bd-opendata-building-information

Download:

https://static.csdi.gov.hk/csdi-webpage/download/0e55c533715b5da3ae0ca6e6024e90b4/csv

Schema:

https://static.csdi.gov.hk/csdi-webpage/view/0e55c533715b5da3ae0ca6e6024e90b4/sds_view

## Building footprint resource

https://data.gov.hk/en-data/dataset/hk-landsd-openmap-landsd-building

https://portal.csdi.gov.hk/geoportal/?datasetId=landsd_rcd_1637211194312_35158&lang=en

Inspect documented public download and API options.
Do not guess that internal identifiers are interchangeable.

## Data integrity

- Occupation permit date is not necessarily construction date.
- Current records are not a complete historical reconstruction.
- Do not claim coverage of all Hong Kong buildings.
- Do not display unsupported building heights.
- Distinguish unmatched, ambiguous and verified records.
- Missing dates must remain null.
- Unknown years must not appear during timeline playback
  unless explicitly enabled and visually distinguished.
- Report source record counts separately from unique buildings.

## Design direction

Create a sophisticated dark interactive geographical
visualization rather than a conventional SaaS dashboard.

- Full-screen map.
- Minimal floating controls.
- Dark navy background.
- Age-based building colours.
- Large numerical year display.
- Bottom timeline with histogram.
- Restrained animation.
- No unnecessary landing page.
- No decorative marketing sections.
- No generic dashboard card grid.
- The map is always the main product.

## Documentation

Maintain the following files:

- docs/IMPLEMENTATION_PLAN.md
- docs/PROGRESS.md
- docs/DATA_SOURCES.md
- docs/DATA_DICTIONARY.md
- docs/DATA_QUALITY.md
- docs/ARCHITECTURE.md
- docs/DECISIONS.md

At the end of each significant task, update PROGRESS.md
with what was completed, what was tested, outstanding
issues and the recommended next action.

## Testing

- Add unit tests for data processing and date parsing.
- Test null, invalid and malformed records.
- Test timeline filtering and year selection.
- Test coordinate ordering.
- Test spatial matching using known fixtures.
- Test building selection and bilingual interface.
- Run type checking and production builds.
- Use browser-based verification when available.
- Capture screenshots of meaningful UI milestones.

## Completion criteria

Do not mark a feature complete unless it has been implemented
and verified.

Do not claim tests passed unless they were actually run.

If real data cannot be downloaded, document the precise issue.
Small synthetic datasets may be used for isolated automated
tests, but they must never be presented as real government data.

## Scope management

Prioritize Phase 0 and Phase 1 before attempting Phase 2.

A functioning real-data 2D time machine is more important
than an unfinished 3D application.

Once Phase 1 is working, preserve it as a fallback while
developing 3D functionality.
