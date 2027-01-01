# Data Discrepancies, Missing Data & Rendering Adjustments

This document catalogs every discrepancy, omission, and structural quirk identified in Hong Kong's raw government datasets, along with the exact deterministic adjustments applied in the offline pipeline (`pipeline/`) and WebGL renderer (`web/`) to present an accurate, realistic 3D map.

> **Core Policy — Zero Invented Assumptions:**
> We **never** fabricate occupation permit years, storey counts, or assumed building heights (such as guessed floor heights or fixed podium thicknesses). Every rendered height is computed strictly from official Lands Department (`BaseHeight`, `TopHeight`) values or flattened to `0 m` where official geometry cannot be extrudably represented on a flat map plane. Raw official fields (`h`, `be`, `re`, `st`, `permitDate`) are always preserved verbatim in the building detail panel.

---

## Summary Matrix

| # | Raw Data Discrepancy / Missing Data | Source | Pipeline / Renderer Adjustment | Affected Scope | Code Reference |
|---|---|---|---|---:|---|
| 1 | Elevations are sea-level (mPD), not height above ground | LandsD | Compute physical height `h = TopHeight − BaseHeight`; render missing/`<= 0` heights flat | `341,639` footprints (`105,812` flat) | [`process_geometry.py`](../pipeline/process_geometry.py) |
| 2 | `Tower` heights exclude underlying `Podium` height | LandsD | Stack upper blocks on genuine podiums by `eb = tower.BaseHeight − podium.BaseHeight` | `12,794` upper footprints | [`export_geojson.py`](../pipeline/export_geojson.py) |
| 3 | Omitted intermediate upper-podium / transfer decks (`0.5–35 m` vertical gap) | LandsD | Anchor `eb` flush to visible lower podium roof (`podium.TopHeight − podium.BaseHeight`) and extrude to exact official roof height `et = tower.TopHeight − podium.BaseHeight` | `405` footprints (`41` complexes) | [`export_geojson.py`](../pipeline/export_geojson.py), [`MapView.tsx`](../web/src/components/MapView.tsx) |
| 4 | High-altitude linking skybridges (`gap > 35 m`) | LandsD | Preserve true elevated base `eb = tower.BaseHeight − podium.BaseHeight` without downward fill | `2` skybridges | [`export_geojson.py`](../pipeline/export_geojson.py) |
| 5 | Sloped hillside `Podium` polygons span downhill toe to uphill terrace | LandsD | Flag `sp: 1` → render flat (`0 m`), skip `eb` stacking for houses on them, show `noteSlopedPodium` note | `576` podiums | [`export_geojson.py`](../pipeline/export_geojson.py), [`MapView.tsx`](../web/src/components/MapView.tsx), [`BuildingPanel.tsx`](../web/src/components/BuildingPanel.tsx) |
| 6 | Zero shared IDs between BD (`blockId`) and LandsD (`BuildingID`) | BD + LandsD | Metric EPSG:2326 spatial matching (`point-in-polygon` + `<= 5 m` `verified-proximity`) | `49,009` BD records | [`match_buildings.py`](../pipeline/match_buildings.py) |
| 7 | Offset BD `Tower` points falling onto podiums & donut-cutout podiums | BD + LandsD | Pass A (`podium-tower-reroute`): reroute to matching unmatched tower on same podium | `421` towers | [`match_buildings.py`](../pipeline/match_buildings.py) |
| 8 | Swapped `Tower` / `Podium` labels in BD CSV (e.g. IFC 2) | BD | Pass B (`swapped-type-containment`): name-verified reassignment + reset `storeys` to target footprint | `20` towers | [`match_buildings.py`](../pipeline/match_buildings.py) |
| 9 | Shifted BD coordinates `5–25 m` outside footprint (e.g. K11 ARTUS, Regent) | BD + LandsD | Pass C (`name-verified-proximity`): proximity match only when normalized building names agree | `144` records (`140` footprints) | [`match_buildings.py`](../pipeline/match_buildings.py) |
| 10 | Unmatched sibling wings & unnamed shared podiums | BD + LandsD | Pass D (`podium-inherited` `548` towers + `tower-linked-podium` `2,355` podiums) under strict single-year unanimity | `2,903` footprints | [`match_buildings.py`](../pipeline/match_buildings.py) |
| 11 | Multi-phase complexes with conflicting permit years on one polygon | BD + LandsD | Conflict guard: mark `ambiguous` (never guess a year), render grey, display overlapping years (`ay`) | `401` footprints | [`match_buildings.py`](../pipeline/match_buildings.py), [`BuildingPanel.tsx`](../web/src/components/BuildingPanel.tsx) |
| 12 | Stale permit-era names in BD & legacy ALL-CAPS names on LandsD podiums | BD + LandsD | Enrich via RVD *Names of Buildings* XML + 2020–2026 Historical Archive; track provenance-tagged former names | `22,214` RVD-enriched records; `3,852` podiums fixed | [`enrich_names.py`](../pipeline/enrich_names.py) |
| 13 | Missing BD permit dates & non-private buildings absent from BD | BD | Keep missing dates `None` (never `0`/`1970`); classify unmatched footprints (`gov`, `hosp`, `amb`, `struct`, `named`) for bilingual drawer notes | `779` undated BD; `291,043` unmatched footprints | [`normalize.py`](../pipeline/normalize.py), [`export_geojson.py`](../pipeline/export_geojson.py), [`BuildingPanel.tsx`](../web/src/components/BuildingPanel.tsx) |

---

## 1. 3D Extrusion & Vertical Geometry Adjustments

### 1.1 Sea-Level Elevations (mPD) vs. Physical Building Height
- **Raw data quirk:** LandsD stores `BaseHeight` and `TopHeight` in **metres above Hong Kong Principal Datum (mPD / sea level)**, not height above local street level. For example, a Mid-Levels residential tower at `BaseHeight = 132.9 mPD`, `TopHeight = 267.7 mPD` is `134.8 m` tall, not `267.7 m`.
- **Missing data:** `105,812` of `341,639` Active LandsD polygons (mostly temporary structures, open-sided structures, and minor sheds) lack valid `BaseHeight`/`TopHeight` or have `TopHeight <= BaseHeight`.
- **Adjustment:**
  - [`process_geometry.py`](../pipeline/process_geometry.py) computes `heightMeters = round(TopHeight - BaseHeight, 1)` when `TopHeight > BaseHeight`, else `None`.
  - Footprints with `heightMeters = None` are drawn in the flat 2D layer `buildings-3d-flat` (`fill`) with **zero invented fallback height**, and matched BD records missing height display a `noteHeightMissing` notice in the detail drawer.

### 1.2 Podium + Tower Vertical Stacking (`eb`)
- **Raw data quirk:** LandsD splits podium-and-tower developments into separate `Podium` and `Tower` polygons. A `Tower`'s `BaseHeight` begins where the tower meets the podium roof — **so a tower's `heightMeters` excludes the podium below it** (e.g., Regent Hong Kong tower is `35.6 – 59.3 mPD`, `h = 23.7 m`, sitting on top of a `4.0 – 35.6 mPD`, `31.6 m` podium). Without vertical offsetting, towers sink inside their own podiums and appear far too short.
- **Adjustment:**
  - [`compute_extrusion_geometry`](../pipeline/export_geojson.py) spatially joins non-podium footprints to non-sloped `Podium` polygons in EPSG:2326 (`>= 35%` area overlap of the upper block, `u_be > l_be + 0.5 m`, and `u_re >= l_re - 1.0 m`).
  - For normal flush/stepped podiums (`u_be - l_re <= 0.5 m`), it computes `eb = round(u_be - l_be_min, 1)` and MapLibre renders from `fill-extrusion-base = eb` to `fill-extrusion-height = eb + h` (`= u_re - l_be_min`).
  - **Examples:** Regent Hong Kong (`eb = 31.6 m`, roof `55.3 m`), IFC 2 (`eb = 23.9 m`, roof `402.4 m`), Robinson Place (`eb = 32.8 m`, roof `167.6 m`).

### 1.3 Multi-Tier Podiums with Omitted Intermediate Decks (`et`)
- **Raw data quirk:** In **41** large multi-tier developments (especially MTR station/depot mega-podiums), LandsD draws the lower railway/mall podium polygon and the upper residential/hotel tower polygons, but **omits the intermediate upper-podium / clubhouse / transfer deck polygon**. This leaves a `0.5–35.0 m` vertical gap between the lower podium's `TopHeight` and the tower's `BaseHeight`:
  - **Fortune Metropolis (`235411`, `3.8 – 21.7 mPD`)**:
    - *Harbour Plaza Metropolis* (`253472`): `37.1 – 65.0 mPD` (`h = 27.9 m`, gap `15.4 m`)
    - *The Metropolis Residence Towers 1 & 2* (`253662`, `251424`): `38.0/38.1 – 93.8 mPD` (`h = 55.7–55.8 m`, gap `16.3–16.4 m`)
    - *The Metropolis Tower* (`251422`): `23.2 – 94.6 mPD` (`h = 71.4 m`, gap `1.5 m`)
  - **Elements (`271296`, `4.7 – 23.5 mPD`)**: *ICC* (`29.4 – 490.0 mPD`, gap `5.9 m`), *The Cullinan I & II* (`57.0 – 275.9 mPD`, gap `33.5 m`), *The Harbourside* (gap `15.0 m`), *The Arch* (gap `14.5 m`), *Sorrento* (gap `5.4 m`).
  - **Tseung Kwan O Depot / LOHAS Park (`324589`, `5.2 – 17.1 mPD`)**: 45 residential towers (*MALIBU*, *Marini*, *Seasons Place*, *Villa Grada*, gaps `6.4–23.7 m`).
  - Also *Grand YOHO* (`Yoho Mall I`), *The YOHO Hub*, *The Southside / La Montagne*, *Discovery Park*, *The Capitol*, *In One Above*, *Onmantin*.
- **Why naive rules fail:**
  - Dropping towers with `gap > 5 m` sinks them into the ground plane (making *Harbour Plaza Metropolis* look only `27.9 m` tall — barely `10 m` above the `17.9 m` podium — and *Metropolis Residence* `34 m` shorter than *The Metropolis Tower*).
  - Lifting them to `eb = u_be - l_be` leaves a `15–33 m` empty air gap so entire skyscrapers appear to levitate in mid-air.
- **Adjustment (100% official elevations, zero assumptions):**
  - Whenever `0.5 < (u_be - l_re_max) <= 35.0 m` over a genuine non-sloped podium (`405` footprints):
    - `eb = round(max(0.0, l_re_max - l_be_min), 1)` — anchors the tower base flush onto the visible lower podium roof (zero floating air gap).
    - `et = round(u_re - l_be_min, 1)` — extrudes the top to the tower's **exact official roof height above street level** (`61.2 m` for Harbour Plaza Metropolis, `90.0 m` for Metropolis Residence T1/T2, `90.8 m` for The Metropolis Tower, `271.2 m` for The Cullinan, `485.3 m` for ICC).
  - [`MapView.tsx`](../web/src/components/MapView.tsx) uses `['case', ['==', ['get', 'sp'], 1], 0, ['has', 'et'], ['to-number', ['get', 'et'], 0], ['+', ['to-number', ['get', 'eb'], 0], ['to-number', ['get', 'h'], 0]]]`.
  - The detail drawer continues to show LandsD's exact raw `h`, `be`, and `re` values untouched.

### 1.4 High-Altitude Skybridges (`gap > 35.0 m`)
- **Raw data quirk:** Two footprints sit high above a podium because they are genuine elevated skybridges connecting twin towers rather than towers missing an intermediate podium:
  - **Chatham Gate (`14287`)**: `113.3 – 147.2 mPD` over podium `9.1 – 26.7 mPD` (`gap = 86.6 m`).
  - **Manulife Financial Centre (`80570`)**: `77.7 – 100.0 mPD` over podium `3.9 – 19.3 mPD` (`gap = 58.4 m`).
- **Adjustment:**
  - When `gap > 35.0 m`, we keep `eb = round(u_be - l_be_min, 1)` (`104.2 m` and `73.8 m`) and omit `et` so the feature renders as a true floating 3D skybridge connecting its twin towers (`104.2–138.1 m` and `73.8–96.1 m`) instead of forming a solid curtain wall down to the podium.

### 1.5 Sloped / Stepped Hillside Podiums (`sp: 1` → Flat `0 m`)
- **Raw data quirk:** On steep terrain (e.g., *21 Black's Link* `227390`: `196.0 – 238.1 mPD`, `h = 42.1 m`, `storeys = NA`; *7 Black's Link* `288321`: `200.0 – 218.5 mPD`, `h = 18.5 m`; *The Peak*; *Mid-Levels*; *The Beverly Hills*), LandsD models stepped retaining walls and hillside terraces as a single `Podium` polygon with one `BaseHeight` (lowest downhill toe) and one `TopHeight` (highest uphill terrace).
  - On a flat map without 3D terrain, extruding `TopHeight − BaseHeight` turns mountain slope into a giant vertical cliff (`18–42 m`), buries downhill houses whose roofs are below `podium.TopHeight` (e.g., `207.9–230.4 mPD < 238.1 mPD`), and lifts uphill houses onto artificial platforms.
  - Even with LandsD's 5 m DTM terrain in MapLibre GL JS 5, `fill-extrusion` evaluates elevation at a single polygon centroid with a flat roof plane (still burying downhill villas on stepped terraces) and includes ±5 m vertical / canopy noise.
- **Adjustment (zero assumed heights):**
  - [`compute_extrusion_geometry`](../pipeline/export_geojson.py) detects **`576`** sloped hillside podiums using three conservative geometric rules:
    1. **Rule A (Elevated hillside terrace):** `storeys` missing, `p_be >= 35.0 m`, `p_h >= 8.0 m`, and (`max_tower_h < 35.0 m` OR any overlying block buried below `p_re - 1.0 m` OR tower base spread `>= 6.0 m` OR `p_re - min_tower_be >= 4.0 m`).
    2. **Rule B (Foothill / coastal multi-villa slope deck):** `storeys` missing, `p_h >= 12.0 m`, `>= 2` overlying low-rise houses (`max_tower_h < 25.0 m`), and (buried OR tower base spread `>= 8.0 m`).
    3. **Rule C (Physically impossible metres-per-storey):** `storeys` present, `p_h > storeys × 7.5 + 8.0 m`, and (`p_be >= 30.0 m` OR buried OR spread `>= 10.0 m`).
  - Flagged podiums receive `"sp": 1` in `buildings-3d.pmtiles`:
    - Rendered **flat (`0 m`)** on the 3D map (no invented `1.5 m` / `2.0 m` / `storeys × 4 m` guesses).
    - Skipped during `eb` stacking so houses on them render cleanly at their own official LandsD heights on the map plane.
    - Clicking a flagged podium displays the bilingual **`noteSlopedPodium`** explanation in [`BuildingPanel.tsx`](../web/src/components/BuildingPanel.tsx) alongside the raw official LandsD `BaseHeight`, `TopHeight`, and height span.

---

## 2. Spatial Matching & Attribute Discrepancy Fixes ([`match_buildings.py`](../pipeline/match_buildings.py))

All spatial joins run in metric **EPSG:2326 (Hong Kong 1980 Grid)** rather than degrees.

| Pass | Raw Discrepancy Fixed | Rule / Safeguard | Matched Count |
|---|---|---|---:|
| **Primary: Point-in-Polygon** | BD (`blockId`) and LandsD (`BuildingID`) share **`0`** common IDs | Prefer `COMPATIBLE_BLOCK_TYPES` (`Tower↔Tower`, `Podium↔Podium`); if overlapping polygons have same type, require `> 15%` area gap else mark `ambiguous` | `47,877` BD records (`45,713` footprints) |
| **Fallback: Verified Proximity** | BD point slightly outside footprint edge | Within `<= 2.0 m` (`medium`) or `<= 5.0 m` (`low`) of type-compatible footprint; marks `ambiguous` if two candidates tie within `0.5 m` | `1,132` BD records (`998` footprints) |
| **Pass A: `podium-tower-reroute`** | BD `Tower` point lands on surrounding `Podium` (including donut-cutout podiums with `0` polygon overlap, e.g. *Harbour Grand Hong Kong*, *Montara*, *Grand Central T1*) | Reroute to matching unmatched `Tower` on the same podium (name/designator match first, then proximity); excludes podium-only mall/carpark records | `421` towers |
| **Pass B: `swapped-type-containment`** | BD CSV swaps `Tower` and `Podium` tags (e.g. *IFC 2* `5241877` tagged `Podium`, *IFC Mall* `5241876` tagged `Tower`) | Reassign BD `Podium` record physically inside an unmatched `Tower` only when names strongly match; reset `storeys` to the target tower's own LandsD value | `20` towers |
| **Pass C: `name-verified-proximity`** | BD point shifted `5–25 m` outside footprint (e.g. *K11 ARTUS*, *Regent Hong Kong*) | Match to nearby unmatched footprint within `25 m` **only** when normalized English or Chinese building names agree | `144` records (`140` footprints) |
| **Pass D-1: `podium-inherited`** | Multi-wing tower footprints missing individual BD points (e.g. *Grand Waterfront*, *The Latitude*) | Named, non-utility `Tower` (`>= 15 m`) with `>= 50%` overlap on a matched single-year `Podium` inherits year **only** when all sibling matched towers agree on one year (zero ambiguous siblings) and estate names match | `548` towers |
| **Pass D-2: `tower-linked-podium`** | Shared estate podium without its own BD record | Unmatched `Podium` inherits permit year **only** when all matched overlying towers agree unanimously on a single permit year | `2,355` podiums |
| **Conflict Guard: `ambiguous`** | Multiple BD records on one polygon with conflicting permit years (e.g. *Fortune Metropolis* `1998, 2001, 2002`, *Nina Tower*, *Three Pacific Place*) | Never guess a year; leave polygon uncolored (grey), tag `nr: "amb"`, and export sorted `ay` years for the detail drawer | `401` footprints |

---

## 3. Building Names & Rename History Adjustments ([`enrich_names.py`](../pipeline/enrich_names.py))

- **Raw data quirks:**
  1. BD stores the original occupation-permit-era name inside `ADDRESS_E`/`ADDRESS_C` and rarely updates it after rebranding (e.g., *58 Tsun Yip Street* still reads *Wider Industrial Building* after becoming *TY Wider* and then *Telecom Digital Tower*).
  2. Many LandsD `Podium` polygons retain outdated ALL-CAPS legacy names even after the overlying `Tower` polygon has been renamed.
- **Adjustments:**
  - Cross-matches **`22,214`** BD records against RVD's current *Names of Buildings* XML (`20,104` entries) plus annual snapshots from `2020–2026` via DATA.GOV.HK's Historical Archive API using normalized bilingual address + permit year keys.
  - Fixes **`3,852`** stale/blank LandsD podium names from overlying towers.
  - Records every detected former name with explicit provenance (`rvd-archive` dated rename periods, `landsd-podium`, `bd-record`) for search and the detail drawer's *"Former name"* badge.
  - Propagates canonical names strictly to **primary matched footprints** `(recordId, primaryFootprintId)` so `podium-inherited` towers never have their individual tower names overwritten by a shared podium name.

---

## 4. Missing Data Normalization, Polygon Cleanup & UI Contextual Notes

### 4.1 Date, Coordinate & Geometry Sanitization ([`normalize.py`](../pipeline/normalize.py), [`process_geometry.py`](../pipeline/process_geometry.py))
- **Missing permit dates (`779` BD records):** Kept strictly as `None` (never coerced to `0` or `1970`); excluded from timeline year filtering; shown with `noteMissingPermitDate` when inspected.
- **Timezone-safe date parsing:** Parsed as pure calendar `YYYY-MM-DD` strings (`1840` to `current_year + 1`) to avoid UTC/HKT off-by-one-day/year drift.
- **District normalization:** Standardizes bilingual district labels (including `Out Of District` → `分區以外`) and validates WGS84 coordinates inside Hong Kong bounds (`lat 22.14–22.58`, `lng 113.80–114.46`).
- **Topology & tile hygiene:** Filters `Status == 'Active'` (`341,639` footprints), repairs invalid polygons with `shapely.validation.make_valid`, deduplicates by `OBJECTID`, applies topology-preserving simplification (`0.000002°`, ~0.2 m), and rounds coordinates to 6 decimal places (~0.11 m).

### 4.2 Unmatched Footprint Classification & Transparent UI Notes ([`export_geojson.py`](../pipeline/export_geojson.py), [`BuildingPanel.tsx`](../web/src/components/BuildingPanel.tsx))
Because BD's dataset covers **private buildings with occupation permits only**, `291,043` Active LandsD footprints have no BD permit record and are rendered honestly in neutral grey. To avoid confusing users when they click major landmarks, [`classify_unmatched_footprint`](../pipeline/export_geojson.py) tags unmatched footprints with a compact `nr` code (verified against false-positive exclusions for university halls, private museums, and Discovery Bay Fire Station):

| `nr` Code | Category | Count | Detail Drawer Explanation |
|---|---|---:|---|
| `gov` | Government / cultural / civic facility (e.g. Space Museum, Museum of Art) | `2,706` | Exempt from private BD occupation permits under the Buildings Ordinance (Cap. 123) |
| `hosp` | Public hospital / clinic (Hospital Authority / Department of Health) | `437` | Public institutional buildings managed outside private BD occupation permits |
| `amb` | Multi-phase / shared polygon with conflicting BD permit years | `401` | Lists exact overlapping permit years (`ay`, e.g. `1998, 2001, 2002`) without guessing a single year |
| `struct` | Minor / open-sided / temporary structure | `118,769` | Non-building or temporary structure not issued a private occupation permit |
| `named` | Other named structure without BD permit match (PRH/HOS, university, exempt, or newly built) | `26,127` | Explains why public housing, exempt, or unmatched buildings have no BD permit date |

In addition, matched records and podiums display targeted bilingual notes whenever applicable: `noteSlopedPodium` (sloped hillside podium rendered flat), `noteMissingPermitDate`, `noteHeightMissing`, `notePointAmbiguous`, and `noteMatchMethod` (for rerouted/swapped/inherited matches).
