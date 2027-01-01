export type Language = 'zh-HK' | 'en';
export type Theme = 'dark' | 'light';
export type BasemapMode = 'map' | 'satellite';
export type ViewMode = 'age-map' | 'timeline' | 'single-year';
export type PlaybackSpeed = 1 | 2 | 5 | 10;
export type UsageFilter = 'all' | 'R' | 'O' | 'I' | 'X';
export type MatchConfidence = 'high' | 'medium' | 'low' | 'ambiguous' | 'unmatched' | 'unknown';

export type DecadeKey =
  | 'pre-1950'
  | '1950-1959'
  | '1960-1969'
  | '1970-1979'
  | '1980-1989'
  | '1990-1999'
  | '2000-2009'
  | '2010-2019'
  | '2020+';

export type FormerNameSource = 'rvd-archive' | 'bd-record' | 'landsd-podium';

export interface FormerNameEntry {
  nameEn: string | null;
  nameZh: string | null;
  period?: string | null;
  source: FormerNameSource;
}

export interface BuildingDetail {
  id: string;
  sourceId: string | null;
  blockId: string | null;
  nameEn: string | null;
  nameZh: string | null;
  nameSource?: string;
  formerNames?: FormerNameEntry[];
  addressEn: string | null;
  addressZh: string | null;
  districtEn: string | null;
  districtZh: string | null;
  regionEn: string | null;
  regionZh: string | null;
  permitNumber: string | null;
  permitDate: string | null;
  permitYear: number | null;
  buildingType: string | null;
  buildingTypeZh: string | null;
  usageEn: string | null;
  usageZh: string | null;
  heightMeters: number | null;
  baseElevation: number | null;
  roofElevation: number | null;
  storeys: number | null;
  footprintId: string | null;
  matchMethod: string;
  matchConfidence: MatchConfidence;
  lat: number;
  lng: number;
}

export interface SearchIndexItem {
  i: string; // id
  ne: string | null; // nameEn
  nt: string | null; // nameZh
  ae: string | null; // addressEn
  ac: string | null; // addressZh
  de: string | null; // districtEn
  dc: string | null; // districtZh
  p: string | null; // permitNumber
  y: number | null; // permitYear
  la: number; // lat
  ln: number; // lng
  fn?: string; // former names (zh/en joined)
}

export interface YearStat {
  year: number;
  count: number;
  cumulative: number;
  medianAgeAtYear: number | null;
}

export interface DecadeStat {
  decade: DecadeKey;
  count: number;
}

export interface DistrictStat {
  districtEn: string;
  districtZh: string;
  total: number;
  dated: number;
  medianYear: number | null;
  minLat: number;
  maxLat: number;
  minLng: number;
  maxLng: number;
  centerLat: number;
  centerLng: number;
}

export interface StatisticsData {
  generatedAt: string;
  minYear: number;
  maxYear: number;
  totalRecords: number;
  datedRecords: number;
  undatedRecords: number;
  missingDatePct: number;
  medianYearAtLatest: number;
  medianAgeAtLatest: number;
  meanAgeAtLatest: number;
  byYear: YearStat[];
  byDecade: DecadeStat[];
  byDistrict: DistrictStat[];
  byUsage: Record<string, number>;
  byType: Record<string, number>;
  oldestRecords: Array<{
    id: string;
    nameEn: string | null;
    nameZh: string | null;
    addressEn: string | null;
    addressZh: string | null;
    districtEn: string | null;
    permitYear: number;
    permitDate: string | null;
    lat: number;
    lng: number;
  }>;
  matchingSummary: {
    ageRecordsInBbox: number;
    matchedAgeRecordsInBbox: number;
    matchRateInBboxPct: number;
    highConfidenceRateInBboxPct: number;
    matchedFootprints: number;
    ambiguousFootprints: number;
    footprintsWithoutAge: number;
  } | null;
  coverage3D: {
    bbox: [number, number, number, number] | null;
    polygonCount: number;
    matchedPolygons: number;
    withHeight: number;
  } | null;
}

export interface MetadataInfo {
  generatedAt: string;
  project: string;
  sources: {
    buildingsDepartment: {
      name: string;
      nameZh: string;
      provider: string;
      providerZh: string;
      datasetPage: string;
      downloadedAt: string | null;
      csvSha256: string | null;
      recordCount: number;
    };
    landsDepartment: {
      name: string;
      nameZh: string;
      provider: string;
      providerZh: string;
      datasetPage: string;
      portalUrl: string;
      region: string;
      bbox: [number, number, number, number] | null;
      downloadedAt: string | null;
      featureCount: number;
    };
    rvd?: {
      name: string;
      nameZh: string;
      provider: string;
      providerZh: string;
      datasetPage: string;
      urbanUrl: string;
      ntUrl: string;
      downloadedAt: string | null;
      recordCount: number;
      archiveYears: string[];
    };
  };
  files: Record<string, { name: string; bytes: number }>;
}

export type FootprintNoteReason = 'gov' | 'hosp' | 'amb' | 'struct' | 'named';

export interface SelectedFootprintFallback {
  fid: string;
  nameEn: string | null;
  nameZh: string | null;
  blockType: string | null;
  heightMeters: number | null;
  baseElevation: number | null;
  roofElevation: number | null;
  storeys: number | null;
  matchConfidence: MatchConfidence;
  matchMethod?: string | null;
  noteReason?: FootprintNoteReason | null;
  ambiguousYears?: string | null;
  slopedPodium?: boolean;
  lat: number;
  lng: number;
}

export type MarketRegionKey = 'Hong Kong' | 'Kowloon' | 'New Territories';
export type DomesticClassKey = 'A' | 'B' | 'C' | 'D' | 'E';

export interface MarketYearStat {
  year: number;
  priceIndex: number | null;
  rentIndex: number | null;
  isPartial: boolean;
  avgPsfHK: number | null;
  avgPsfKLN: number | null;
  avgPsfNT: number | null;
  resTransactions: number | null;
  resTransactionsMonths: number | null;
}

export interface MarketSectorMetric {
  pricePsf: number | null;
  priceSqm: number | null;
  rentPsf: number | null;
  yieldPct: number | null;
  yoyPct?: number | null;
  period?: string | null;
}

export interface MarketOfficePair {
  gradeA: MarketSectorMetric | null;
  gradeB: MarketSectorMetric | null;
}

export interface TpsEstateStat {
  nameEn: string;
  nameZh: string | null;
  lat: number | null;
  lng: number | null;
  totalDeals: number;
  recentDeals12m: number;
  latestDate: string | null;
  medianPsfRecent: number | null;
  medianPriceRecent: number | null;
  avgDiscountPct: number | null;
}

export interface MarketStatsData {
  generatedAt: string;
  latestMonth: string;
  latestLrMonth: string | null;
  sqftPerSqm: number;
  sources: {
    rvdMarket: {
      name: string;
      nameZh: string;
      provider: string;
      providerZh: string;
      datasetPage: string;
      latestMonth: string;
    };
    landRegistry: {
      name: string;
      nameZh: string;
      provider: string;
      providerZh: string;
      datasetPage: string;
      latestMonth: string | null;
    };
    housingAuthorityTps: {
      name: string;
      nameZh: string;
      provider: string;
      providerZh: string;
      datasetPage: string;
      estateCount: number;
    };
  };
  byYear: MarketYearStat[];
  latest: {
    month: string;
    priceIndex: number | null;
    priceIndexYoY: number | null;
    rentIndex: number | null;
    rentIndexYoY: number | null;
    peakPriceIndex: {
      month: string;
      value: number;
    };
    domestic: Record<MarketRegionKey, Record<DomesticClassKey, MarketSectorMetric>>;
    retail: Record<MarketRegionKey, MarketSectorMetric>;
    industrial: Record<MarketRegionKey, MarketSectorMetric>;
    offices: {
      'Hong Kong': MarketOfficePair;
      Kowloon: MarketOfficePair;
      byArea: Record<string, MarketOfficePair>;
    };
  };
  tpsEstates: TpsEstateStat[];
}
