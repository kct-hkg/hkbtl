import { create } from 'zustand';
import type {
  BasemapMode,
  DecadeKey,
  Language,
  PlaybackSpeed,
  SelectedFootprintFallback,
  Theme,
  UsageFilter,
  ViewMode,
} from '../types/building';
import { parseUrlState } from '../utils/urlState';

const THEME_STORAGE_KEY = 'hk-chronobuild-theme';
const BASEMAP_STORAGE_KEY = 'hk-chronobuild-basemap';

function loadSavedTheme(): Theme | null {
  if (typeof window === 'undefined') return null;
  try {
    const val = window.localStorage.getItem(THEME_STORAGE_KEY);
    return val === 'light' || val === 'dark' ? val : null;
  } catch {
    return null;
  }
}

function saveTheme(theme: Theme): void {
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, theme);
  } catch {
    // Ignore storage errors (private browsing)
  }
}

function loadSavedBasemap(): BasemapMode | null {
  if (typeof window === 'undefined') return null;
  try {
    const val = window.localStorage.getItem(BASEMAP_STORAGE_KEY);
    return val === 'map' || val === 'satellite' ? val : null;
  } catch {
    return null;
  }
}

function saveBasemap(basemap: BasemapMode): void {
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.setItem(BASEMAP_STORAGE_KEY, basemap);
  } catch {
    // Ignore storage errors (private browsing)
  }
}

export interface AppState {
  language: Language;
  theme: Theme;
  basemap: BasemapMode;
  mode: ViewMode;
  minYear: number;
  maxYear: number;
  selectedYear: number;
  isPlaying: boolean;
  playbackSpeed: PlaybackSpeed;
  view3D: boolean;
  colorblindPalette: boolean;
  showUnknown: boolean;
  selectedUsage: UsageFilter;
  selectedDistrict: string | null;
  selectedDecade: DecadeKey | null;
  selectedBuildingId: string | null;
  selectedFootprintFallback: SelectedFootprintFallback | null;
  aboutOpen: boolean;
  birthModalOpen: boolean;
  flyToTarget: { lng: number; lat: number; zoom?: number; pitch?: number; ts: number } | null;

  setLanguage: (lang: Language) => void;
  setTheme: (theme: Theme) => void;
  toggleTheme: () => void;
  setBasemap: (basemap: BasemapMode) => void;
  toggleBasemap: () => void;
  setMode: (mode: ViewMode) => void;
  setYearBounds: (minYear: number, maxYear: number) => void;
  setSelectedYear: (year: number) => void;
  stepYear: (delta: number) => void;
  setIsPlaying: (playing: boolean) => void;
  togglePlay: () => void;
  jumpToCurrent: () => void;
  setPlaybackSpeed: (speed: PlaybackSpeed) => void;
  toggleView3D: () => void;
  setView3D: (v: boolean) => void;
  toggleColorblindPalette: () => void;
  toggleShowUnknown: () => void;
  setSelectedUsage: (usage: UsageFilter) => void;
  setSelectedDistrict: (district: string | null) => void;
  toggleDecade: (decade: DecadeKey) => void;
  clearFilters: () => void;
  selectBuilding: (id: string | null, fallback?: SelectedFootprintFallback | null) => void;
  setAboutOpen: (open: boolean) => void;
  setBirthModalOpen: (open: boolean) => void;
  requestFlyTo: (lng: number, lat: number, zoom?: number, pitch?: number) => void;
}

const initialUrl = typeof window !== 'undefined' ? parseUrlState(window.location.search) : {};
const initialTheme: Theme = initialUrl.theme ?? loadSavedTheme() ?? 'light';
const initialBasemap: BasemapMode = initialUrl.basemap ?? loadSavedBasemap() ?? 'map';

export const useAppStore = create<AppState>((set) => ({
  language: initialUrl.lang ?? 'zh-HK',
  theme: initialTheme,
  basemap: initialBasemap,
  mode: initialUrl.mode ?? 'age-map',
  minYear: 1947,
  maxYear: 2025,
  selectedYear: initialUrl.year ?? 2025,
  isPlaying: false,
  playbackSpeed: 2,
  view3D: (initialUrl.pitch ?? 52) > 5,
  colorblindPalette: false,
  showUnknown: true,
  selectedUsage: 'all',
  selectedDistrict: initialUrl.district ?? null,
  selectedDecade: null,
  selectedBuildingId: initialUrl.building ?? null,
  selectedFootprintFallback: null,
  aboutOpen: false,
  birthModalOpen: false,
  flyToTarget: null,

  setLanguage: (language) => set({ language }),
  setTheme: (theme) => {
    saveTheme(theme);
    set({ theme });
  },
  toggleTheme: () =>
    set((s) => {
      const next: Theme = s.theme === 'dark' ? 'light' : 'dark';
      saveTheme(next);
      return { theme: next };
    }),
  setBasemap: (basemap) => {
    saveBasemap(basemap);
    set({ basemap });
  },
  toggleBasemap: () =>
    set((s) => {
      const next: BasemapMode = s.basemap === 'map' ? 'satellite' : 'map';
      saveBasemap(next);
      return { basemap: next };
    }),
  setMode: (mode) =>
    set((s) => ({
      mode,
      isPlaying: mode === 'timeline' ? s.isPlaying : false,
    })),
  setYearBounds: (minYear, maxYear) =>
    set((s) => ({
      minYear,
      maxYear,
      selectedYear: Math.min(Math.max(initialUrl.year ?? s.selectedYear, minYear), maxYear),
    })),
  setSelectedYear: (year) =>
    set((s) => ({
      selectedYear: Math.min(Math.max(Math.round(year), s.minYear), s.maxYear),
    })),
  stepYear: (delta) =>
    set((s) => ({
      selectedYear: Math.min(Math.max(s.selectedYear + delta, s.minYear), s.maxYear),
    })),
  setIsPlaying: (isPlaying) => set({ isPlaying }),
  togglePlay: () =>
    set((s) => {
      if (s.isPlaying) return { isPlaying: false };
      const restartYear = s.selectedYear >= s.maxYear ? s.minYear : s.selectedYear;
      return {
        isPlaying: true,
        mode: 'timeline',
        selectedYear: restartYear,
      };
    }),
  jumpToCurrent: () =>
    set((s) => ({
      isPlaying: false,
      mode: 'age-map',
      selectedYear: s.maxYear,
    })),
  setPlaybackSpeed: (playbackSpeed) => set({ playbackSpeed }),
  toggleView3D: () => set((s) => ({ view3D: !s.view3D })),
  setView3D: (view3D) => set({ view3D }),
  toggleColorblindPalette: () => set((s) => ({ colorblindPalette: !s.colorblindPalette })),
  toggleShowUnknown: () => set((s) => ({ showUnknown: !s.showUnknown })),
  setSelectedUsage: (selectedUsage) => set({ selectedUsage }),
  setSelectedDistrict: (selectedDistrict) => set({ selectedDistrict }),
  toggleDecade: (decade) =>
    set((s) => ({
      selectedDecade: s.selectedDecade === decade ? null : decade,
    })),
  clearFilters: () =>
    set({
      selectedUsage: 'all',
      selectedDistrict: null,
      selectedDecade: null,
      showUnknown: true,
    }),
  selectBuilding: (selectedBuildingId, selectedFootprintFallback = null) =>
    set({ selectedBuildingId, selectedFootprintFallback }),
  setAboutOpen: (aboutOpen) => set({ aboutOpen }),
  setBirthModalOpen: (birthModalOpen) => set({ birthModalOpen }),
  requestFlyTo: (lng, lat, zoom, pitch) =>
    set({ flyToTarget: { lng, lat, zoom, pitch, ts: Date.now() } }),
}));
