import type {
  Language,
  MarketRegionKey,
  MarketStatsData,
  MarketYearStat,
  TpsEstateStat,
} from '../types/building';

export function findMarketYearRow(
  market: MarketStatsData | null,
  year: number
): MarketYearStat | null {
  if (!market || market.byYear.length === 0) return null;
  const exact = market.byYear.find((r) => r.year === year);
  if (exact) return exact;
  const last = market.byYear[market.byYear.length - 1];
  if (year > last.year) return last;
  return null;
}

export function normalizeMarketRegion(regionEn: string | null | undefined): MarketRegionKey | null {
  if (!regionEn) return null;
  const lower = regionEn.trim().toLowerCase();
  if (lower.includes('hong kong')) return 'Hong Kong';
  if (lower.includes('kowloon')) return 'Kowloon';
  if (lower.includes('new territories')) return 'New Territories';
  return null;
}

export function resolveOfficeArea(
  districtEn: string | null | undefined,
  addressEn: string | null | undefined
): string | null {
  if (!districtEn) return null;
  const dist = districtEn.trim().toLowerCase();
  const addr = (addressEn ?? '').toLowerCase();

  if (dist.includes('central')) {
    if (
      addr.includes('sheung wan') ||
      addr.includes('wing lok') ||
      addr.includes('bonham') ||
      addr.includes('connaught road west') ||
      addr.includes('des voeux road west') ||
      addr.includes("queen's road west")
    ) {
      return 'Sheung Wan';
    }
    return 'Central';
  }
  if (dist.includes('wan chai')) return 'Wan Chai / Causeway Bay';
  if (dist.includes('eastern')) return 'North Point / Quarry Bay';
  if (dist.includes('yau tsim mong')) {
    if (
      addr.includes('tsim sha tsui') ||
      addr.includes('canton road') ||
      addr.includes('salisbury') ||
      addr.includes('mody') ||
      addr.includes('chatham') ||
      addr.includes('kimberley') ||
      addr.includes('granville') ||
      addr.includes('hankow') ||
      addr.includes('peking road') ||
      addr.includes('ashley') ||
      addr.includes('austin')
    ) {
      return 'Tsim Sha Tsui';
    }
    return 'Yau Ma Tei / Mong Kok';
  }
  if (dist.includes('kwun tong')) return 'Kowloon Bay / Kwun Tong';
  return null;
}

function normalizeName(val: string | null | undefined): string {
  return (val ?? '')
    .toUpperCase()
    .replace(/[^A-Z0-9\u4E00-\u9FFF]+/g, ' ')
    .trim();
}

function approxDistanceMeters(lat1: number, lng1: number, lat2: number, lng2: number): number {
  const dLat = (lat2 - lat1) * 111_320;
  const dLng = (lng2 - lng1) * 111_320 * Math.cos((lat1 * Math.PI) / 180);
  return Math.hypot(dLat, dLng);
}

/**
 * Strictly match a building or footprint to an official Housing Authority TPS estate.
 * Requires explicit estate name match (EN or ZH) so neighbouring private buildings never false-match.
 */
export function matchTpsEstate(
  market: MarketStatsData | null,
  candidate: {
    nameEn?: string | null;
    nameZh?: string | null;
    addressEn?: string | null;
    addressZh?: string | null;
    lat?: number | null;
    lng?: number | null;
  }
): TpsEstateStat | null {
  if (!market?.tpsEstates?.length) return null;

  const enHaystack = normalizeName(`${candidate.nameEn ?? ''} ${candidate.addressEn ?? ''}`);
  const zhHaystack = `${candidate.nameZh ?? ''} ${candidate.addressZh ?? ''}`.trim();
  if (!enHaystack && !zhHaystack) return null;

  for (const est of market.tpsEstates) {
    const estZh = (est.nameZh ?? '').trim();
    if (estZh && zhHaystack.includes(estZh)) {
      return est;
    }

    const estEn = normalizeName(est.nameEn);
    if (estEn && enHaystack.includes(estEn)) {
      return est;
    }

    // Stem match (e.g. "LEUNG KING") only when within 300 m of estate centroid
    const stem = estEn.replace(/\bESTATE\b/g, '').trim();
    if (
      stem.length >= 5 &&
      enHaystack.includes(stem) &&
      candidate.lat != null &&
      candidate.lng != null &&
      est.lat != null &&
      est.lng != null &&
      approxDistanceMeters(candidate.lat, candidate.lng, est.lat, est.lng) <= 350
    ) {
      return est;
    }
  }
  return null;
}

export interface ExternalPriceLinks {
  centadata: string;
  midland: string;
  rvdPio: string;
  queryLabel: string;
}

export function buildExternalPriceLinks(opts: {
  nameZh?: string | null;
  nameEn?: string | null;
  addressZh?: string | null;
  addressEn?: string | null;
  language: Language;
}): ExternalPriceLinks {
  const primaryQuery =
    opts.language === 'zh-HK'
      ? (opts.nameZh || opts.nameEn || opts.addressZh || opts.addressEn || '').trim()
      : (opts.nameEn || opts.nameZh || opts.addressEn || opts.addressZh || '').trim();

  const encodedCenta = encodeURIComponent(`site:hk.centanet.com ${primaryQuery}`.trim());
  const encodedMidland = encodeURIComponent(`site:midland.com.hk ${primaryQuery}`.trim());

  return {
    centadata: primaryQuery
      ? `https://www.google.com/search?q=${encodedCenta}`
      : opts.language === 'zh-HK'
        ? 'https://hk.centanet.com/findproperty/list/transaction'
        : 'https://hk.centanet.com/findproperty/en/list/transaction',
    midland: primaryQuery
      ? `https://www.google.com/search?q=${encodedMidland}`
      : opts.language === 'zh-HK'
        ? 'https://www.midland.com.hk/zh-hk/list/transaction'
        : 'https://www.midland.com.hk/en/list/transaction',
    rvdPio:
      opts.language === 'zh-HK'
        ? 'https://www.rvdpi.gov.hk/epayment/public/pihHome.do?req_locale=zh_TW'
        : 'https://www.rvdpi.gov.hk/epayment/public/pihHome.do?req_locale=en_US',
    queryLabel: primaryQuery,
  };
}

export function formatPsf(val: number | null | undefined, decimals = 0): string {
  if (val === null || val === undefined || Number.isNaN(val)) return '—';
  const formatted = val.toLocaleString('en-US', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
  return `HK$${formatted}`;
}

export function formatSignedPct(val: number | null | undefined): string {
  if (val === null || val === undefined || Number.isNaN(val)) return '—';
  const sign = val > 0 ? '+' : '';
  return `${sign}${val.toFixed(1)}%`;
}
