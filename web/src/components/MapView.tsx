import { useCallback, useEffect, useRef, useState } from 'react';
import maplibregl, {
  type FilterSpecification,
  type GeoJSONSource,
  type Map as MapLibreMap,
  type MapLayerMouseEvent,
} from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import { Protocol } from 'pmtiles';
import { DATA_BASE_URL, getMapStyle, HK_MAX_BOUNDS, INITIAL_CAMERA } from '../map/camera';
import {
  buildBaseFilter,
  buildBuildingColorExpression,
  buildExtrusionFilter,
  buildFlatPolygonFilter,
  buildHighlightYearFilter,
} from '../map/expressions';
import { getHighlightColor, getSelectedColor, getSelectedStrokeColor, getYearColor } from '../map/palette';
import { useAppStore } from '../stores/appStore';
import type { BasemapMode, BuildingDetail, FootprintNoteReason, MatchConfidence, Theme } from '../types/building';
import { buildUrlSearch, parseUrlState } from '../utils/urlState';

type EffectiveStyleKey = 'dark' | 'light' | 'satellite';
function getEffectiveStyleKey(theme: Theme, basemap: BasemapMode): EffectiveStyleKey {
  return basemap === 'satellite' ? 'satellite' : theme;
}

let pmtilesProtocolRegistered = false;
function ensurePmtilesProtocol(): void {
  if (pmtilesProtocolRegistered) return;
  const protocol = new Protocol();
  maplibregl.addProtocol('pmtiles', protocol.tile);
  pmtilesProtocolRegistered = true;
}

export interface MapViewProps {
  pointsGeoJson: GeoJSON.FeatureCollection | null;
  detailsMap: Record<string, BuildingDetail> | null;
  onMapReady?: (map: MapLibreMap) => void;
}

const SRC_POINTS = 'bd-points';
const SRC_3D = 'landsd-3d';
const PMTILES_SOURCE_LAYER = 'buildings';

const LYR_POINTS = 'buildings-points';
const LYR_FLAT = 'buildings-3d-flat';
const LYR_EXTRUSION = 'buildings-3d-extrusion';
const LYR_HIGHLIGHT_PTS = 'buildings-highlight-points';
const LYR_SELECTED_PTS = 'buildings-selected-points';

const EMPTY_FC: GeoJSON.FeatureCollection = { type: 'FeatureCollection', features: [] };

interface HoverInfo {
  x: number;
  y: number;
  title: string;
  year: number | null;
  heightMeters: number | null;
}

function hideBasemapBuildings(map: MapLibreMap): void {
  const style = map.getStyle();
  if (!style?.layers) return;
  for (const layer of style.layers) {
    if (
      layer.id.toLowerCase().includes('building') &&
      !layer.id.startsWith('buildings-')
    ) {
      try {
        map.setLayoutProperty(layer.id, 'visibility', 'none');
      } catch {
        // Ignore non-toggleable style layers
      }
    }
  }
}

export function MapView({ pointsGeoJson, detailsMap, onMapReady }: MapViewProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const layersReadyRef = useRef(false);
  const currentStyleKeyRef = useRef<EffectiveStyleKey | null>(null);
  const [hoverInfo, setHoverInfo] = useState<HoverInfo | null>(null);

  const mode = useAppStore((s) => s.mode);
  const selectedYear = useAppStore((s) => s.selectedYear);
  const view3D = useAppStore((s) => s.view3D);
  const colorblindPalette = useAppStore((s) => s.colorblindPalette);
  const theme = useAppStore((s) => s.theme);
  const basemap = useAppStore((s) => s.basemap);
  const showUnknown = useAppStore((s) => s.showUnknown);
  const selectedUsage = useAppStore((s) => s.selectedUsage);
  const selectedDistrict = useAppStore((s) => s.selectedDistrict);
  const selectedDecade = useAppStore((s) => s.selectedDecade);
  const selectedBuildingId = useAppStore((s) => s.selectedBuildingId);
  const selectedFootprintFallback = useAppStore((s) => s.selectedFootprintFallback);
  const language = useAppStore((s) => s.language);
  const flyToTarget = useAppStore((s) => s.flyToTarget);
  const selectBuilding = useAppStore((s) => s.selectBuilding);

  const detailsRef = useRef<Record<string, BuildingDetail> | null>(null);
  detailsRef.current = detailsMap;
  const langRef = useRef(language);
  langRef.current = language;
  const pointsRef = useRef<GeoJSON.FeatureCollection | null>(null);
  pointsRef.current = pointsGeoJson;

  const attachSourcesAndLayers = useCallback((map: MapLibreMap) => {
    hideBasemapBuildings(map);

    if (!map.getSource(SRC_POINTS)) {
      map.addSource(SRC_POINTS, {
        type: 'geojson',
        data: pointsRef.current ?? EMPTY_FC,
      });
    }
    if (!map.getSource(SRC_3D)) {
      const pmtilesUrl = `pmtiles://${window.location.origin}${DATA_BASE_URL}/buildings-3d.pmtiles`;
      map.addSource(SRC_3D, {
        type: 'vector',
        url: pmtilesUrl,
      });
    }

    const s = useAppStore.getState();
    const isSatellite = s.basemap === 'satellite';
    const mapPaletteTheme: Theme = isSatellite ? 'dark' : s.theme;
    const isLightMap = mapPaletteTheme === 'light';
    const pointColorExpr = buildBuildingColorExpression(s.colorblindPalette, mapPaletteTheme);
    const building3dColorExpr = buildBuildingColorExpression(s.colorblindPalette, mapPaletteTheme, {
      selectedBuildingId: s.selectedBuildingId,
      selectedFootprintFid: s.selectedFootprintFallback?.fid ?? null,
      highlightYear: s.mode === 'timeline' ? s.selectedYear : null,
    });
    const highlightColor = getHighlightColor(mapPaletteTheme);
    const selectedColor = getSelectedColor(mapPaletteTheme);
    const accentStroke = isLightMap ? '#0284C7' : '#38BDF8';

    const filterState = {
      mode: s.mode,
      selectedYear: s.selectedYear,
      showUnknown: s.showUnknown,
      selectedUsage: s.selectedUsage,
      selectedDistrict: s.selectedDistrict,
      selectedDecade: s.selectedDecade,
    };
    const baseFilter = buildBaseFilter(filterState);
    const extrFilter = buildExtrusionFilter(filterState);
    const flatFilter = buildFlatPolygonFilter(filterState);
    const highlightFilter = buildHighlightYearFilter(filterState);

    const selectedPtsFilter: FilterSpecification = s.selectedBuildingId
      ? ['==', ['get', 'id'], s.selectedBuildingId]
      : ['==', ['get', 'id'], '__none__'];

    // 1. Flat 3D footprints (for verified polygons missing height data)
    if (!map.getLayer(LYR_FLAT)) {
      map.addLayer({
        id: LYR_FLAT,
        type: 'fill',
        source: SRC_3D,
        'source-layer': PMTILES_SOURCE_LAYER,
        minzoom: 12,
        filter: flatFilter,
        paint: {
          'fill-color': building3dColorExpr,
          'fill-opacity': ['case', ['has', 'y'], isLightMap ? 0.8 : 0.72, isLightMap ? 0.45 : 0.36],
          'fill-outline-color': isLightMap ? 'rgba(15, 23, 42, 0.22)' : 'rgba(255, 255, 255, 0.18)',
        },
      });
    }

    // 2. Extruded 3D buildings (single-pass color handles selection & timeline highlight with zero z-fighting)
    if (!map.getLayer(LYR_EXTRUSION)) {
      map.addLayer({
        id: LYR_EXTRUSION,
        type: 'fill-extrusion',
        source: SRC_3D,
        'source-layer': PMTILES_SOURCE_LAYER,
        minzoom: 12,
        filter: extrFilter,
        paint: {
          'fill-extrusion-color': building3dColorExpr,
          'fill-extrusion-height': s.view3D
            ? [
                'case',
                ['==', ['get', 'sp'], 1],
                0,
                ['has', 'et'],
                ['to-number', ['get', 'et'], 0],
                ['+', ['to-number', ['get', 'eb'], 0], ['to-number', ['get', 'h'], 0]],
              ]
            : 0,
          'fill-extrusion-base': s.view3D ? ['to-number', ['get', 'eb'], 0] : 0,
          'fill-extrusion-opacity': s.view3D ? (isSatellite ? 0.84 : 0.92) : 0.78,
          'fill-extrusion-vertical-gradient': true,
        },
      });
    }

    // 3. Territory-wide building points (all 51,354 BD records)
    if (!map.getLayer(LYR_POINTS)) {
      map.addLayer({
        id: LYR_POINTS,
        type: 'circle',
        source: SRC_POINTS,
        filter: baseFilter,
        paint: {
          'circle-color': pointColorExpr,
          'circle-radius': [
            'interpolate',
            ['linear'],
            ['zoom'],
            9.5, 1.4,
            12, 2.5,
            14, 3.8,
            17, 6.2,
          ],
          // Dim matched points once zoomed into 3D PMTiles so extruded buildings stand out cleanly
          'circle-opacity': [
            'interpolate',
            ['linear'],
            ['zoom'],
            11.5, 0.85,
            13.2, ['case', ['==', ['get', 'm'], 1], 0.1, 0.86],
          ],
          'circle-stroke-width': isLightMap ? 0.6 : 0.5,
          'circle-stroke-color': isLightMap ? 'rgba(15, 23, 42, 0.35)' : 'rgba(8, 13, 20, 0.65)',
        },
      });
    }

    // 4. Highlight newly revealed building points in current playback year (2D/low-zoom points)
    if (!map.getLayer(LYR_HIGHLIGHT_PTS)) {
      map.addLayer({
        id: LYR_HIGHLIGHT_PTS,
        type: 'circle',
        source: SRC_POINTS,
        filter: highlightFilter,
        paint: {
          'circle-color': highlightColor,
          'circle-radius': ['interpolate', ['linear'], ['zoom'], 9.5, 3, 13, 5.5, 16, 8],
          'circle-opacity': 0.88,
          'circle-stroke-width': 1.5,
          'circle-stroke-color': accentStroke,
        },
      });
    }

    // 5. Selected building marker pin (points layer)
    if (!map.getLayer(LYR_SELECTED_PTS)) {
      map.addLayer({
        id: LYR_SELECTED_PTS,
        type: 'circle',
        source: SRC_POINTS,
        filter: selectedPtsFilter,
        paint: {
          'circle-color': selectedColor,
          'circle-radius': 8.5,
          'circle-stroke-width': 3,
          'circle-stroke-color': getSelectedStrokeColor(),
        },
      });
    }

    layersReadyRef.current = true;
    currentStyleKeyRef.current = getEffectiveStyleKey(s.theme, s.basemap);
  }, []);

  // Initialize MapLibre once
  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;
    ensurePmtilesProtocol();

    const urlInit = parseUrlState(window.location.search);
    const sInit = useAppStore.getState();
    const initialStyleKey = getEffectiveStyleKey(sInit.theme, sInit.basemap);
    const map = new maplibregl.Map({
      container: containerRef.current,
      style: getMapStyle(sInit.theme, sInit.basemap),
      center: [
        urlInit.lng ?? INITIAL_CAMERA.center[0],
        urlInit.lat ?? INITIAL_CAMERA.center[1],
      ],
      zoom: urlInit.zoom ?? INITIAL_CAMERA.zoom,
      pitch: urlInit.pitch ?? INITIAL_CAMERA.pitch,
      bearing: urlInit.bearing ?? INITIAL_CAMERA.bearing,
      minZoom: INITIAL_CAMERA.minZoom,
      maxZoom: INITIAL_CAMERA.maxZoom,
      maxPitch: INITIAL_CAMERA.maxPitch,
      maxBounds: HK_MAX_BOUNDS,
      attributionControl: false,
      canvasContextAttributes: { preserveDrawingBuffer: true },
    });
    currentStyleKeyRef.current = initialStyleKey;

    map.addControl(
      new maplibregl.AttributionControl({
        compact: true,
        customAttribution: 'Buildings Department & Lands Department, HKSAR',
      }),
      'bottom-right'
    );

    // Register layer interactions once (MapLibre preserves layer-bound listeners across setStyle)
    const interactiveLayers = [LYR_EXTRUSION, LYR_FLAT, LYR_POINTS];
    for (const lyr of interactiveLayers) {
      map.on('mouseenter', lyr, () => {
        map.getCanvas().style.cursor = 'pointer';
      });
      map.on('mouseleave', lyr, () => {
        map.getCanvas().style.cursor = '';
        setHoverInfo(null);
      });
      map.on('mousemove', lyr, (e: MapLayerMouseEvent) => {
        const f = e.features?.[0];
        if (!f) return;
        const p = (f.properties ?? {}) as Record<string, unknown>;
        const id = typeof p.id === 'string' && p.id ? p.id : null;
        const detail = id ? detailsRef.current?.[id] : null;
        const lang = langRef.current;
        const isPointLayer = lyr === LYR_POINTS;
        const title =
          (lang === 'zh-HK'
            ? (isPointLayer
              ? (detail?.nameZh || (p.nt as string | null) || detail?.addressZh || detail?.nameEn || detail?.addressEn)
              : ((p.nt as string | null) || detail?.nameZh || detail?.addressZh || (p.ne as string | null) || detail?.nameEn || detail?.addressEn))
            : (isPointLayer
              ? (detail?.nameEn || (p.ne as string | null) || detail?.addressEn || detail?.nameZh || detail?.addressZh)
              : ((p.ne as string | null) || detail?.nameEn || detail?.addressEn || (p.nt as string | null) || detail?.nameZh || detail?.addressZh))) ||
          (id && typeof p.d === 'string' && p.d
            ? p.d
            : lang === 'zh-HK'
              ? '未配對建築輪廓'
              : 'Unmatched footprint');
        const yRaw = p.y;
        const year = typeof yRaw === 'number' ? yRaw : (typeof yRaw === 'string' && yRaw ? Number(yRaw) : null);
        const hRaw = p.h;
        const heightMeters = typeof hRaw === 'number' ? hRaw : (detail?.heightMeters ?? null);
        setHoverInfo({
          x: e.point.x,
          y: e.point.y,
          title: String(title),
          year: year !== null && Number.isFinite(year) ? year : null,
          heightMeters: heightMeters !== null && Number.isFinite(heightMeters) && heightMeters > 0 ? heightMeters : null,
        });
      });
      map.on('click', lyr, (e: MapLayerMouseEvent) => {
        const f = e.features?.[0];
        if (!f) return;
        const p = (f.properties ?? {}) as Record<string, unknown>;
        const id = typeof p.id === 'string' && p.id ? p.id : null;
        if (typeof p.fid === 'string') {
          const clickedFootprint = {
            fid: p.fid,
            nameEn: (p.ne as string | null) || null,
            nameZh: (p.nt as string | null) || null,
            blockType: (p.bt as string | null) || null,
            heightMeters: typeof p.h === 'number' ? p.h : null,
            baseElevation: typeof p.be === 'number' ? p.be : null,
            roofElevation: typeof p.re === 'number' ? p.re : null,
            storeys: typeof p.st === 'number' ? p.st : null,
            matchConfidence: ((p.mc as MatchConfidence) || 'unmatched'),
            matchMethod: (p.mm as string | null) || null,
            noteReason: ((p.nr as FootprintNoteReason | undefined) || null),
            ambiguousYears: typeof p.ay === 'string' && p.ay ? p.ay : null,
            slopedPodium: p.sp === 1,
            lat: e.lngLat.lat,
            lng: e.lngLat.lng,
          };
          selectBuilding(id, clickedFootprint);
        } else if (id) {
          selectBuilding(id, null);
        }
      });
    }

    const handleInitialStyle = () => {
      attachSourcesAndLayers(map);
      onMapReady?.(map);
    };
    if (map.isStyleLoaded()) {
      handleInitialStyle();
    } else {
      map.once('style.load', handleInitialStyle);
    }

    // Sync camera state softly into URL
    let urlTimer: number | undefined;
    map.on('moveend', () => {
      window.clearTimeout(urlTimer);
      urlTimer = window.setTimeout(() => {
        const s = useAppStore.getState();
        const c = map.getCenter();
        const qs = buildUrlSearch({
          year: s.mode !== 'age-map' ? s.selectedYear : undefined,
          mode: s.mode,
          lang: s.language,
          theme: s.theme === 'dark' ? 'dark' : undefined,
          basemap: s.basemap === 'satellite' ? 'satellite' : undefined,
          district: s.selectedDistrict ?? undefined,
          building: s.selectedBuildingId ?? undefined,
          lat: c.lat,
          lng: c.lng,
          zoom: map.getZoom(),
          pitch: map.getPitch(),
          bearing: map.getBearing(),
        });
        window.history.replaceState(null, '', `${window.location.pathname}${qs}`);
      }, 450);
    });

    mapRef.current = map;
    return () => {
      window.clearTimeout(urlTimer);
      map.remove();
      mapRef.current = null;
      layersReadyRef.current = false;
      currentStyleKeyRef.current = null;
    };
  }, [attachSourcesAndLayers, onMapReady, selectBuilding]);

  // Switch basemap style when theme or basemap mode changes
  useEffect(() => {
    const map = mapRef.current;
    const nextStyleKey = getEffectiveStyleKey(theme, basemap);
    if (!map || !currentStyleKeyRef.current || nextStyleKey === currentStyleKeyRef.current) return;
    layersReadyRef.current = false;
    currentStyleKeyRef.current = nextStyleKey;
    setHoverInfo(null);
    const onStyleLoad = () => {
      if (currentStyleKeyRef.current === nextStyleKey) {
        attachSourcesAndLayers(map);
      }
    };
    map.once('style.load', onStyleLoad);
    map.setStyle(getMapStyle(theme, basemap));
    return () => {
      map.off('style.load', onStyleLoad);
    };
  }, [theme, basemap, attachSourcesAndLayers]);

  // Populate point source once loaded
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !pointsGeoJson || !layersReadyRef.current) return;
    const src = map.getSource(SRC_POINTS) as GeoJSONSource | undefined;
    if (src) src.setData(pointsGeoJson);
  }, [pointsGeoJson]);

  // Dynamic WebGL filter updates (ZERO GeoJSON rebuilds!)
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !layersReadyRef.current) return;

    const filterState = {
      mode,
      selectedYear,
      showUnknown,
      selectedUsage,
      selectedDistrict,
      selectedDecade,
    };

    const baseFilter = buildBaseFilter(filterState);
    const extrFilter = buildExtrusionFilter(filterState);
    const flatFilter = buildFlatPolygonFilter(filterState);
    const highlightFilter = buildHighlightYearFilter(filterState);

    if (map.getLayer(LYR_POINTS)) map.setFilter(LYR_POINTS, baseFilter);
    if (map.getLayer(LYR_EXTRUSION)) map.setFilter(LYR_EXTRUSION, extrFilter);
    if (map.getLayer(LYR_FLAT)) map.setFilter(LYR_FLAT, flatFilter);
    if (map.getLayer(LYR_HIGHLIGHT_PTS)) map.setFilter(LYR_HIGHLIGHT_PTS, highlightFilter);
  }, [mode, selectedYear, showUnknown, selectedUsage, selectedDistrict, selectedDecade, pointsGeoJson]);

  // Single-pass color update for palette, theme, basemap, selection, and timeline highlight (zero z-fighting)
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !layersReadyRef.current) return;
    const mapPaletteTheme: Theme = basemap === 'satellite' ? 'dark' : theme;
    const pointColorExpr = buildBuildingColorExpression(colorblindPalette, mapPaletteTheme);
    const building3dColorExpr = buildBuildingColorExpression(colorblindPalette, mapPaletteTheme, {
      selectedBuildingId,
      selectedFootprintFid: selectedFootprintFallback?.fid ?? null,
      highlightYear: mode === 'timeline' ? selectedYear : null,
    });
    if (map.getLayer(LYR_POINTS)) map.setPaintProperty(LYR_POINTS, 'circle-color', pointColorExpr);
    if (map.getLayer(LYR_EXTRUSION)) map.setPaintProperty(LYR_EXTRUSION, 'fill-extrusion-color', building3dColorExpr);
    if (map.getLayer(LYR_FLAT)) map.setPaintProperty(LYR_FLAT, 'fill-color', building3dColorExpr);
  }, [colorblindPalette, theme, basemap, selectedBuildingId, selectedFootprintFallback, mode, selectedYear]);

  // 2D / 3D toggle
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !layersReadyRef.current) return;
    const isSat = useAppStore.getState().basemap === 'satellite';
    if (map.getLayer(LYR_EXTRUSION)) {
      map.setPaintProperty(
        LYR_EXTRUSION,
        'fill-extrusion-height',
        view3D
          ? [
              'case',
              ['==', ['get', 'sp'], 1],
              0,
              ['has', 'et'],
              ['to-number', ['get', 'et'], 0],
              ['+', ['to-number', ['get', 'eb'], 0], ['to-number', ['get', 'h'], 0]],
            ]
          : 0
      );
      map.setPaintProperty(
        LYR_EXTRUSION,
        'fill-extrusion-base',
        view3D ? ['to-number', ['get', 'eb'], 0] : 0
      );
      map.setPaintProperty(
        LYR_EXTRUSION,
        'fill-extrusion-opacity',
        view3D ? (isSat ? 0.84 : 0.92) : 0.78
      );
    }
    map.easeTo({ pitch: view3D ? 52 : 0, duration: 550 });
  }, [view3D]);

  // Selected building marker pin (points layer)
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !layersReadyRef.current) return;
    if (selectedBuildingId) {
      map.setFilter(LYR_SELECTED_PTS, ['==', ['get', 'id'], selectedBuildingId]);
    } else {
      map.setFilter(LYR_SELECTED_PTS, ['==', ['get', 'id'], '__none__']);
    }
  }, [selectedBuildingId]);

  // Imperative flyTo commands (from search, district selector, reset)
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !flyToTarget) return;
    map.flyTo({
      center: [flyToTarget.lng, flyToTarget.lat],
      zoom: flyToTarget.zoom ?? Math.max(map.getZoom(), 15.8),
      pitch: flyToTarget.pitch ?? (view3D ? 52 : 0),
      duration: 900,
    });
  }, [flyToTarget, view3D]);

  return (
    <>
      <div ref={containerRef} id="chronobuild-map" className="map-container" aria-label="Interactive Hong Kong Building Age Map" />
      {hoverInfo && (
        <div
          className="map-tooltip glass-panel"
          style={{ left: hoverInfo.x, top: hoverInfo.y }}
          aria-hidden="true"
        >
          <div>
            <span
              className="map-tooltip-year"
              style={{ color: getYearColor(hoverInfo.year, colorblindPalette) }}
            >
              {hoverInfo.year ?? '—'}
            </span>
            <span>{hoverInfo.title}</span>
          </div>
          {hoverInfo.heightMeters !== null && (
            <div style={{ color: 'var(--text-muted)', fontSize: 10, marginTop: 2 }}>
              {hoverInfo.heightMeters.toFixed(1)} m
            </div>
          )}
        </div>
      )}
    </>
  );
}
