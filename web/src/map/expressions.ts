import type { ExpressionSpecification, FilterSpecification } from 'maplibre-gl';
import type { DecadeKey, Theme, UsageFilter, ViewMode } from '../types/building';
import { AGE_PALETTE, getHighlightColor, getSelectedColor, getUnknownColor } from './palette';

export interface BuildingColorHighlight {
  selectedBuildingId?: string | null;
  selectedFootprintFid?: string | null;
  highlightYear?: number | null;
}

export function buildBuildingColorExpression(
  colorblind: boolean,
  theme: Theme = 'dark',
  highlight?: BuildingColorHighlight
): ExpressionSpecification {
  const c = (idx: number) => (colorblind ? AGE_PALETTE[idx].colorblind : AGE_PALETTE[idx].standard);
  const unknownColor = getUnknownColor(theme);
  const args: unknown[] = ['case'];

  if (highlight?.selectedBuildingId) {
    args.push(['==', ['get', 'id'], highlight.selectedBuildingId], getSelectedColor(theme));
  } else if (highlight?.selectedFootprintFid) {
    args.push(['==', ['get', 'fid'], highlight.selectedFootprintFid], getSelectedColor(theme));
  }

  if (highlight?.highlightYear != null) {
    args.push(
      [
        'all',
        ['has', 'y'],
        ['!=', ['get', 'y'], null],
        ['==', ['to-number', ['get', 'y'], -1], highlight.highlightYear],
      ],
      getHighlightColor(theme)
    );
  }

  args.push(
    ['!', ['has', 'y']],
    unknownColor,
    ['==', ['get', 'y'], null],
    unknownColor,
    [
      'step',
      ['to-number', ['get', 'y'], 0],
      c(0),
      1950, c(1),
      1960, c(2),
      1970, c(3),
      1980, c(4),
      1990, c(5),
      2000, c(6),
      2010, c(7),
      2020, c(8),
    ]
  );

  return args as ExpressionSpecification;
}

export interface LayerFilterState {
  mode: ViewMode;
  selectedYear: number;
  showUnknown: boolean;
  selectedUsage: UsageFilter;
  selectedDistrict: string | null;
  selectedDecade: DecadeKey | null;
}

function buildAttributeClauses(state: LayerFilterState): ExpressionSpecification[] {
  const clauses: ExpressionSpecification[] = [];

  if (state.selectedUsage !== 'all') {
    clauses.push(['==', ['get', 'u'], state.selectedUsage]);
  }
  if (state.selectedDistrict) {
    clauses.push(['==', ['get', 'd'], state.selectedDistrict]);
  }
  if (state.selectedDecade) {
    const entry = AGE_PALETTE.find((e) => e.decade === state.selectedDecade);
    if (entry) {
      clauses.push(['has', 'y']);
      clauses.push(['!=', ['get', 'y'], null]);
      clauses.push(['>=', ['to-number', ['get', 'y'], 0], entry.minYear]);
      if (entry.maxYear !== null) {
        clauses.push(['<=', ['to-number', ['get', 'y'], 0], entry.maxYear]);
      }
    }
  }
  return clauses;
}

function buildYearClause(state: LayerFilterState): ExpressionSpecification | null {
  const hasYear: ExpressionSpecification = ['all', ['has', 'y'], ['!=', ['get', 'y'], null]];

  if (state.mode === 'age-map') {
    return state.showUnknown ? null : hasYear;
  }
  if (state.mode === 'timeline') {
    return [
      'all',
      hasYear,
      ['<=', ['to-number', ['get', 'y'], 9999], state.selectedYear],
    ];
  }
  // single-year mode
  return [
    'all',
    hasYear,
    ['==', ['to-number', ['get', 'y'], -1], state.selectedYear],
  ];
}

export function buildBaseFilter(state: LayerFilterState): FilterSpecification {
  const clauses: ExpressionSpecification[] = [];
  const yearClause = buildYearClause(state);
  if (yearClause) clauses.push(yearClause);
  clauses.push(...buildAttributeClauses(state));
  if (clauses.length === 0) return true;
  if (clauses.length === 1) return clauses[0];
  return ['all', ...clauses];
}

export function buildExtrusionFilter(state: LayerFilterState): FilterSpecification {
  const base = buildBaseFilter(state);
  const hasHeight: ExpressionSpecification = ['>', ['to-number', ['get', 'h'], 0], 0];
  if (base === true) return hasHeight;
  return ['all', hasHeight, base as ExpressionSpecification];
}

export function buildFlatPolygonFilter(state: LayerFilterState): FilterSpecification {
  const base = buildBaseFilter(state);
  const noHeight: ExpressionSpecification = ['any', ['!', ['has', 'h']], ['==', ['get', 'h'], null], ['<=', ['to-number', ['get', 'h'], 0], 0]];
  if (base === true) return noHeight;
  return ['all', noHeight, base as ExpressionSpecification];
}

export function buildHighlightYearFilter(state: LayerFilterState): FilterSpecification {
  if (state.mode !== 'timeline') return ['==', ['get', 'y'], -9999];
  const clauses: ExpressionSpecification[] = [
    ['has', 'y'],
    ['!=', ['get', 'y'], null],
    ['==', ['to-number', ['get', 'y'], -1], state.selectedYear],
    ...buildAttributeClauses(state),
  ];
  return ['all', ...clauses];
}
