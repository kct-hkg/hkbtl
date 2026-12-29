import type { DecadeKey, Theme } from '../types/building';

export interface PaletteEntry {
  decade: DecadeKey;
  minYear: number;
  maxYear: number | null;
  labelEn: string;
  labelZh: string;
  standard: string;
  colorblind: string;
}

export const UNKNOWN_COLOR = '#374151';
export const UNKNOWN_COLOR_LIGHT = '#94A3B8';
export const SELECTED_COLOR = '#EC4899';
export const SELECTED_COLOR_LIGHT = '#DB2777';
export const SELECTED_STROKE_COLOR = '#FFFFFF';
export const HIGHLIGHT_YEAR_COLOR = '#F8FAFC';
export const HIGHLIGHT_YEAR_COLOR_LIGHT = '#0F172A';

export function getUnknownColor(theme: Theme = 'dark'): string {
  return theme === 'light' ? UNKNOWN_COLOR_LIGHT : UNKNOWN_COLOR;
}

export function getSelectedColor(theme: Theme = 'dark'): string {
  return theme === 'light' ? SELECTED_COLOR_LIGHT : SELECTED_COLOR;
}

export function getSelectedStrokeColor(): string {
  return SELECTED_STROKE_COLOR;
}

export function getHighlightColor(theme: Theme = 'dark'): string {
  return theme === 'light' ? HIGHLIGHT_YEAR_COLOR_LIGHT : HIGHLIGHT_YEAR_COLOR;
}

export const AGE_PALETTE: PaletteEntry[] = [
  { decade: 'pre-1950', minYear: 0, maxYear: 1949, labelEn: 'Before 1950', labelZh: '1950 前', standard: '#F05252', colorblind: '#440154' },
  { decade: '1950-1959', minYear: 1950, maxYear: 1959, labelEn: '1950–1959', labelZh: '1950–1959', standard: '#F97316', colorblind: '#482878' },
  { decade: '1960-1969', minYear: 1960, maxYear: 1969, labelEn: '1960–1969', labelZh: '1960–1969', standard: '#FBBF24', colorblind: '#3E4A89' },
  { decade: '1970-1979', minYear: 1970, maxYear: 1979, labelEn: '1970–1979', labelZh: '1970–1979', standard: '#FDE047', colorblind: '#31688E' },
  { decade: '1980-1989', minYear: 1980, maxYear: 1989, labelEn: '1980–1989', labelZh: '1980–1989', standard: '#A3E635', colorblind: '#26828E' },
  { decade: '1990-1999', minYear: 1990, maxYear: 1999, labelEn: '1990–1999', labelZh: '1990–1999', standard: '#34D399', colorblind: '#1F9E89' },
  { decade: '2000-2009', minYear: 2000, maxYear: 2009, labelEn: '2000–2009', labelZh: '2000–2009', standard: '#22D3EE', colorblind: '#35B779' },
  { decade: '2010-2019', minYear: 2010, maxYear: 2019, labelEn: '2010–2019', labelZh: '2010–2019', standard: '#3B82F6', colorblind: '#6DCD59' },
  { decade: '2020+', minYear: 2020, maxYear: null, labelEn: '2020+', labelZh: '2020 或以後', standard: '#A78BFA', colorblind: '#FDE725' },
];

export function getDecadeColor(decade: DecadeKey, colorblind: boolean): string {
  const entry = AGE_PALETTE.find((e) => e.decade === decade);
  if (!entry) return UNKNOWN_COLOR;
  return colorblind ? entry.colorblind : entry.standard;
}

export function getYearColor(year: number | null, colorblind = false): string {
  if (year === null) return UNKNOWN_COLOR;
  for (const entry of AGE_PALETTE) {
    if (year >= entry.minYear && (entry.maxYear === null || year <= entry.maxYear)) {
      return colorblind ? entry.colorblind : entry.standard;
    }
  }
  return UNKNOWN_COLOR;
}
