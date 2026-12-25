# Data Dictionary

## Raw Buildings Department CSV (`BDBIAR_gdb_BDBIAR_converted.csv`)

| Column | Type | Meaning | Normalized Field |
| --- | --- | --- | --- |
| `OBJECTID` | int/str | Source row object ID | `sourceId` |
| `DATASET_E` / `DATASET_C` | str | Dataset name (EN/TC) | — |
| `ADDRESS_E` | str | English street address / lot | `addressEn` |
| `ADDRESS_C` | str | Traditional Chinese address | `addressZh` |
| `SEARCH1_E` | str | English district (18 HK districts) | `districtEn` |
| `SEARCH1_C` | str | Chinese district | `districtZh` |
| `SEARCH2_E` | str | English region (Hong Kong / Kowloon / New Territories) | `regionEn` |
| `SEARCH2_C` | str | Chinese region | `regionZh` |
| `NSEARCH1_E` / `NSEARCH1_C` | str | 7-digit BD Block ID (unique per row) | `blockId` (`id`) |
| `NSEARCH2_E` / `NSEARCH2_C` | str | Occupation permit number (e.g. `NT47/84`) | `permitNumber` |
| `NSEARCH3_E` / `NSEARCH3_C` | str | Occupation permit date (`YYYY-MM-DD`) | `permitDate`, `permitYear` |
| `NSEARCH4_E` / `NSEARCH4_C` | str | Building type (`Tower` / `Podium`) | `buildingType`, `buildingTypeZh` |
| `NSEARCH5_E` / `NSEARCH5_C` | str | Usage (`Residential/Composite`, `Office/Commercial`, `Industrial`, `Others`) | `usageEn`, `usageZh` |
| `LATITUDE` | float | WGS84 latitude | `latitude` |
| `LONGITUDE` | float | WGS84 longitude | `longitude` |
| `GeometryLongitude` / `GeometryLatitude` | float | Rounded geometry coordinates | Cross-check only |

## Raw Lands Department WFS (`Building`)

| Property | Type | Meaning | Exported Field |
| --- | --- | --- | --- |
| `OBJECTID` | int | Feature object ID (used for pagination dedup) | `fid` |
| `BuildingID` | int | 10-digit LandsD building ID (NOT equal to BD `NSEARCH1_E`) | — |
| `BuildingCSUID` | str | Composite spatial unique ID | — |
| `GeoRefNo` | str | Geo-reference number | — |
| `BuildingBlockType` | str | Block type (`Tower`, `Podium`, etc.) | `bt` |
| `Status` | str | Status (`Active`, etc.) | filtered to `Active` |
| `BuildingNameEN` | str | Verified English building name | `ne` / `nameEn` |
| `BuildingNameTC` | str | Verified Traditional Chinese building name | `nt` / `nameZh` |
| `BaseHeight` | float | Base elevation above HKPD (metres) | `baseElevation` |
| `TopHeight` | float | Roof elevation above HKPD (metres) | `roofElevation` |
| `Storeys` | int | Number of storeys (nullable) | `storeys` |

Derived physical height:
`heightMeters = round(TopHeight - BaseHeight, 1)` only when both are finite and `TopHeight > BaseHeight`; otherwise `null`.

## Compact Web Export Codes

- Usage code (`u`): `"R"` = Residential/Composite, `"O"` = Office/Commercial, `"I"` = Industrial, `"X"` = Others
- Type code (`t`): `"T"` = Tower, `"P"` = Podium
- Match flag (`m`): `1` = matched to LandsD 3D footprint, `0` = unmatched / outside 3D zone
- Match confidence (`mc`): `"high"`, `"medium"`, `"low"`, `"ambiguous"`, `"unmatched"`, `"unknown"`
