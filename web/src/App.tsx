import { useCallback, useEffect, useRef, useState } from 'react';
import type { Map as MapLibreMap } from 'maplibre-gl';
import { AboutModal } from './components/AboutModal';
import { BirthYearModal } from './components/BirthYearModal';
import { BuildingPanel } from './components/BuildingPanel';
import { Legend } from './components/Legend';
import { MapControls } from './components/MapControls';
import { MapView } from './components/MapView';
import { Timeline } from './components/Timeline';
import { TopBar } from './components/TopBar';
import { YearDisplay } from './components/YearDisplay';
import { useTimeline } from './hooks/useTimeline';
import { DATA_BASE_URL } from './map/camera';
import { useAppStore } from './stores/appStore';
import type { BuildingDetail, MarketStatsData, MetadataInfo, SearchIndexItem, StatisticsData } from './types/building';
import { t } from './utils/dates';
import { fetchDetailShardForId } from './utils/detailsLoader';
import { buildUrlSearch } from './utils/urlState';

export function App() {
  useTimeline();

  const language = useAppStore((s) => s.language);
  const theme = useAppStore((s) => s.theme);
  const basemap = useAppStore((s) => s.basemap);
  const selectedBuildingId = useAppStore((s) => s.selectedBuildingId);
  const setYearBounds = useAppStore((s) => s.setYearBounds);

  const [mapInstance, setMapInstance] = useState<MapLibreMap | null>(null);
  const [pointsGeoJson, setPointsGeoJson] = useState<GeoJSON.FeatureCollection | null>(null);
  const [detailsMap, setDetailsMap] = useState<Record<string, BuildingDetail>>({});
  const [detailLoading, setDetailLoading] = useState(false);
  const [searchIndex, setSearchIndex] = useState<SearchIndexItem[] | null>(null);
  const [searchLoading, setSearchLoading] = useState(false);
  const searchPromiseRef = useRef<Promise<void> | null>(null);
  const [statistics, setStatistics] = useState<StatisticsData | null>(null);
  const [marketStats, setMarketStats] = useState<MarketStatsData | null>(null);
  const [metadata, setMetadata] = useState<MetadataInfo | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const showToast = useCallback((msg: string) => {
    setToast(msg);
    window.setTimeout(() => setToast(null), 2200);
  }, []);

  const ensureSearchIndex = useCallback(() => {
    if (searchIndex || searchPromiseRef.current) return;
    setSearchLoading(true);
    const p = fetch(`${DATA_BASE_URL}/search-index.json`)
      .then((r) => (r.ok ? (r.json() as Promise<SearchIndexItem[]>) : null))
      .then((data) => {
        if (data) setSearchIndex(data);
      })
      .catch(() => {
        searchPromiseRef.current = null;
      })
      .finally(() => {
        setSearchLoading(false);
      });
    searchPromiseRef.current = p;
  }, [searchIndex]);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [statsRes, ptsRes, metaRes, marketRes] = await Promise.all([
        fetch(`${DATA_BASE_URL}/statistics.json`),
        fetch(`${DATA_BASE_URL}/buildings-points.geojson`),
        fetch(`${DATA_BASE_URL}/metadata.json`).catch(() => null),
        fetch(`${DATA_BASE_URL}/market-stats.json`).catch(() => null),
      ]);

      if (!statsRes.ok || !ptsRes.ok) {
        throw new Error(`HTTP ${statsRes.status}/${ptsRes.status}`);
      }

      const [statsData, ptsData] = await Promise.all([
        statsRes.json() as Promise<StatisticsData>,
        ptsRes.json() as Promise<GeoJSON.FeatureCollection>,
      ]);

      setStatistics(statsData);
      setYearBounds(statsData.minYear, statsData.maxYear);
      setPointsGeoJson(ptsData);

      if (metaRes && metaRes.ok) {
        setMetadata((await metaRes.json()) as MetadataInfo);
      }
      if (marketRes && marketRes.ok) {
        setMarketStats((await marketRes.json()) as MarketStatsData);
      }

      setLoading(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setLoading(false);
    }
  }, [setYearBounds]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  // Fetch the ~25 KB gzipped detail shard on demand whenever a building is selected (click, search, or deep link)
  useEffect(() => {
    if (!selectedBuildingId) {
      setDetailLoading(false);
      return;
    }
    if (detailsMap[selectedBuildingId]) {
      setDetailLoading(false);
      return;
    }
    let cancelled = false;
    setDetailLoading(true);
    fetchDetailShardForId(selectedBuildingId)
      .then((shard) => {
        if (cancelled) return;
        setDetailsMap((prev) => ({ ...prev, ...shard }));
      })
      .catch(() => {
        // Non-fatal: panel gracefully hides if shard unavailable
      })
      .finally(() => {
        if (!cancelled) setDetailLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedBuildingId, detailsMap]);

  useEffect(() => {
    document.documentElement.lang = language;
    document.title =
      language === 'en'
        ? 'Hong Kong Building Timeline · 香港樓宇時光機'
        : '香港樓宇時光機 · Hong Kong Building Timeline';
  }, [language]);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    const meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]');
    if (meta) {
      meta.content = theme === 'light' ? '#EEF2F6' : '#080D14';
    }
    const params = new URLSearchParams(window.location.search);
    const currentParam = params.get('theme');
    if (theme === 'dark' && currentParam !== 'dark') {
      if (params.size > 0) {
        params.set('theme', 'dark');
        window.history.replaceState(null, '', `${window.location.pathname}?${params.toString()}`);
      }
    } else if (theme === 'light' && currentParam !== null) {
      params.delete('theme');
      const next = params.toString();
      window.history.replaceState(null, '', `${window.location.pathname}${next ? `?${next}` : ''}`);
    }
  }, [theme]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const currentParam = params.get('basemap');
    if (basemap === 'satellite' && currentParam !== 'satellite') {
      if (params.size > 0) {
        params.set('basemap', 'satellite');
        window.history.replaceState(null, '', `${window.location.pathname}?${params.toString()}`);
      }
    } else if (basemap === 'map' && currentParam !== null) {
      params.delete('basemap');
      const next = params.toString();
      window.history.replaceState(null, '', `${window.location.pathname}${next ? `?${next}` : ''}`);
    }
  }, [basemap]);

  const handleMapReady = useCallback((map: MapLibreMap) => {
    setMapInstance(map);
  }, []);

  const copyShareUrl = useCallback(
    (buildingId?: string) => {
      const s = useAppStore.getState();
      const c = mapInstance?.getCenter();
      const qs = buildUrlSearch({
        year: s.mode !== 'age-map' ? s.selectedYear : undefined,
        mode: s.mode,
        lang: s.language,
        theme: s.theme === 'dark' ? 'dark' : undefined,
        basemap: s.basemap === 'satellite' ? 'satellite' : undefined,
        district: s.selectedDistrict ?? undefined,
        building: buildingId ?? s.selectedBuildingId ?? undefined,
        lat: c?.lat,
        lng: c?.lng,
        zoom: mapInstance?.getZoom(),
        pitch: mapInstance?.getPitch(),
        bearing: mapInstance?.getBearing(),
      });
      const url = `${window.location.origin}${window.location.pathname}${qs}`;
      navigator.clipboard?.writeText(url).catch(() => {});
      showToast(t(language, 'linkCopied'));
    },
    [language, mapInstance, showToast]
  );

  const handleExportPng = useCallback(() => {
    if (!mapInstance) return;
    try {
      const dataUrl = mapInstance.getCanvas().toDataURL('image/png');
      const a = document.createElement('a');
      a.href = dataUrl;
      const yr = useAppStore.getState().selectedYear;
      a.download = `hk-building-timeline-${yr}.png`;
      a.click();
    } catch {
      // ignore if canvas export restricted
    }
  }, [mapInstance]);

  return (
    <main className="app-shell">
      <MapView
        pointsGeoJson={pointsGeoJson}
        detailsMap={detailsMap}
        onMapReady={handleMapReady}
      />

      <TopBar
        searchIndex={searchIndex}
        searchLoading={searchLoading}
        onEnsureSearchIndex={ensureSearchIndex}
        districts={statistics?.byDistrict ?? []}
      />

      <div className="left-hud-rail">
        <YearDisplay statistics={statistics} marketStats={marketStats} />
        <Legend />
      </div>

      <MapControls
        mapInstance={mapInstance}
        onCopyLink={() => copyShareUrl()}
        onExportPng={handleExportPng}
      />

      <BuildingPanel
        detailsMap={detailsMap}
        detailLoading={detailLoading}
        marketStats={marketStats}
        referenceYear={statistics?.maxYear ?? 2025}
        onCopyBuildingLink={(id) => copyShareUrl(id)}
      />

      <Timeline statistics={statistics} marketStats={marketStats} />

      <BirthYearModal statistics={statistics} />
      <AboutModal statistics={statistics} metadata={metadata} marketStats={marketStats} />

      {loading && (
        <div className="loading-overlay" role="status" aria-live="polite">
          <div className="spinner" />
          <div style={{ fontSize: 13.5, fontWeight: 500 }}>{t(language, 'loadingData')}</div>
        </div>
      )}

      {error && (
        <div className="loading-overlay" role="alert">
          <h2 style={{ fontSize: 18 }}>{t(language, 'loadErrorTitle')}</h2>
          <p className="modal-body" style={{ textAlign: 'center', maxWidth: 380 }}>
            {t(language, 'loadErrorBody')}
          </p>
          <p className="mono" style={{ fontSize: 11, color: 'var(--danger)' }}>{error}</p>
          <button type="button" className="action-btn primary" style={{ width: 'auto', padding: '8px 20px' }} onClick={() => void loadData()}>
            {t(language, 'retry')}
          </button>
        </div>
      )}

      {toast && <div className="toast">{toast}</div>}
    </main>
  );
}

export default App;
