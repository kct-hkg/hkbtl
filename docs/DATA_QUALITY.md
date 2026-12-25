# Data Quality Report — Buildings Department (`BDBIAR`)

Generated automatically by `pipeline/inspect_data.py` on `2026-12-23T02:15:25.262561+00:00`.

## Summary Metrics

| Metric | Value |
| --- | ---: |
| Source CSV | `BDBIAR_gdb_BDBIAR_converted.csv` |
| Detected encoding | `utf-8-sig` |
| Downloaded at | `2026-12-21T18:59:12.259053+00:00` |
| Total records | 51,354 |
| Valid HK WGS84 coordinates | 51,354 |
| Missing coordinates | 0 |
| Out-of-bounds coordinates | 0 |
| Valid `YYYY-MM-DD` permit dates | 50,575 |
| Missing permit dates | 779 |
| Malformed permit dates | 0 |
| Future / invalid years | 0 |
| Earliest permit year | 1947 |
| Latest permit year | 2025 |
| Unique Block IDs (`NSEARCH1_E`) | 51,354 |
| Duplicate Block IDs | 0 |
| Unique permit numbers (`NSEARCH2_E`) | 22,111 |
| Co-located coordinate groups (rounded 1e-6°) | 1,529 (3,245 records) |

## Coordinate Bounds (WGS84)

- Latitude: `22.19246337` to `22.5467`
- Longitude: `113.8536418` to `114.4307611`

## Building Types (`NSEARCH4_E`)

| Category | Records |
| --- | ---: |
| Tower | 45,028 |
| Podium | 6,326 |

## Building Usages (`NSEARCH5_E`)

| Category | Records |
| --- | ---: |
| Residential/Composite | 40,722 |
| Others | 4,269 |
| Office/Commercial | 4,072 |
| Industrial | 2,291 |

## Regions (`SEARCH2_E`)

| Category | Records |
| --- | ---: |
| New Territories | 24,394 |
| Hong Kong | 13,909 |
| Kowloon | 13,051 |

## Districts (`SEARCH1_E`)

| Category | Records |
| --- | ---: |
| Yuen Long | 6,313 |
| Central & Western | 4,639 |
| Yau Tsim Mong | 4,223 |
| Kowloon City | 4,049 |
| Tai Po | 3,809 |
| Southern | 3,606 |
| Wan Chai | 3,537 |
| Sai Kung | 3,253 |
| Sham Shui Po | 2,793 |
| Sha Tin | 2,503 |
| Eastern | 2,128 |
| North | 2,117 |
| Tuen Mun | 2,083 |
| Islands | 1,922 |
| Tsuen Wan | 1,373 |
| Kwun Tong | 1,302 |
| Kwai Tsing | 1,017 |
| Wong Tai Sin | 683 |
| Out Of District | 4 |

## Observed Caveats

- Missing permit dates (`779` records, `1.52%`) are preserved as `null` and excluded from timeline playback unless the user enables the "Show unknown age" toggle.
- `NSEARCH1_E` is a 7-digit unique Block ID per row; it is NOT directly interchangeable with Lands Department's 10-digit `BuildingID`.
- Co-located records often occur where a tower and podium share a parcel centroid or multiple wings share a permit. Spatial matching handles these explicitly.
