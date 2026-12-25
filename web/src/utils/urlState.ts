import type { BasemapMode, Language, Theme, ViewMode } from '../types/building';

export interface UrlStateParams {
  year?: number;
  lat?: number;
  lng?: number;
  zoom?: number;
  pitch?: number;
  bearing?: number;
  building?: string;
  district?: string;
  mode?: ViewMode;
  lang?: Language;
  theme?: Theme;
  basemap?: BasemapMode;
}

const VALID_MODES = new Set<ViewMode>(['age-map', 'timeline', 'single-year']);

function parseNum(raw: string | null): number | undefined {
  if (raw === null || raw.trim() === '') return undefined;
  const n = Number(raw);
  return Number.isFinite(n) ? n : undefined;
}

export function parseUrlState(search: string): UrlStateParams {
  const params = new URLSearchParams(search);
  const out: UrlStateParams = {};

  const year = parseNum(params.get('year'));
  if (year !== undefined) out.year = Math.round(year);

  const lat = parseNum(params.get('lat'));
  if (lat !== undefined && lat >= 22.0 && lat <= 22.7) out.lat = lat;

  const lng = parseNum(params.get('lng'));
  if (lng !== undefined && lng >= 113.7 && lng <= 114.6) out.lng = lng;

  const zoom = parseNum(params.get('zoom'));
  if (zoom !== undefined && zoom >= 8 && zoom <= 21) out.zoom = zoom;

  const pitch = parseNum(params.get('pitch'));
  if (pitch !== undefined && pitch >= 0 && pitch <= 80) out.pitch = pitch;

  const bearing = parseNum(params.get('bearing'));
  if (bearing !== undefined) out.bearing = bearing;

  const building = params.get('building');
  if (building) out.building = building;

  const district = params.get('district');
  if (district) out.district = district;

  const mode = params.get('mode') as ViewMode | null;
  if (mode && VALID_MODES.has(mode)) out.mode = mode;

  const lang = params.get('lang');
  if (lang === 'en' || lang === 'zh-HK') out.lang = lang;

  const theme = params.get('theme');
  if (theme === 'light' || theme === 'dark') out.theme = theme;

  const basemap = params.get('basemap');
  if (basemap === 'map' || basemap === 'satellite') out.basemap = basemap;

  return out;
}

export function buildUrlSearch(state: UrlStateParams): string {
  const params = new URLSearchParams();
  if (state.year !== undefined) params.set('year', String(state.year));
  if (state.mode && state.mode !== 'age-map') params.set('mode', state.mode);
  if (state.lang) params.set('lang', state.lang);
  if (state.theme === 'dark') params.set('theme', 'dark');
  if (state.basemap === 'satellite') params.set('basemap', 'satellite');
  if (state.district) params.set('district', state.district);
  if (state.building) params.set('building', state.building);
  if (state.lat !== undefined) params.set('lat', state.lat.toFixed(4));
  if (state.lng !== undefined) params.set('lng', state.lng.toFixed(4));
  if (state.zoom !== undefined) params.set('zoom', state.zoom.toFixed(2));
  if (state.pitch !== undefined) params.set('pitch', String(Math.round(state.pitch)));
  if (state.bearing !== undefined) params.set('bearing', String(Math.round(state.bearing)));
  const qs = params.toString();
  return qs ? `?${qs}` : '';
}
