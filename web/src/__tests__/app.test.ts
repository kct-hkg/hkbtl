import { describe, expect, it } from 'vitest';
import en from '../locales/en.json';
import zhHK from '../locales/zh-HK.json';
import {
  buildBaseFilter,
  buildBuildingColorExpression,
  buildExtrusionFilter,
  buildHighlightYearFilter,
} from '../map/expressions';
import { getHighlightColor, getSelectedColor, getUnknownColor } from '../map/palette';
import { approximateBuildingAge, formatAgeText } from '../utils/dates';
import { normalizeQuery, searchBuildings } from '../utils/search';
import { buildUrlSearch, parseUrlState } from '../utils/urlState';
import type { SearchIndexItem } from '../types/building';

describe('dates & age calculation', () => {
  it('computes approximate building age accurately', () => {
    expect(approximateBuildingAge(1982, 2025)).toBe(43);
    expect(approximateBuildingAge(2025, 2025)).toBe(0);
    expect(approximateBuildingAge(null, 2025)).toBeNull();
    expect(approximateBuildingAge(2030, 2025)).toBeNull();
  });

  it('formats bilingual age labels', () => {
    expect(formatAgeText(1982, 2025, 'zh-HK')).toBe('約 43 年樓齡');
    expect(formatAgeText(1982, 2025, 'en')).toBe('~43 yrs');
    expect(formatAgeText(null, 2025, 'en')).toBe('—');
  });
});

describe('locales parity', () => {
  it('has matching keys across zh-HK and en', () => {
    const enKeys = Object.keys(en).sort();
    const zhKeys = Object.keys(zhHK).sort();
    expect(zhKeys).toEqual(enKeys);
  });
});

describe('MapLibre filter expressions', () => {
  it('filters dated records <= selectedYear in timeline mode', () => {
    const f = buildBaseFilter({
      mode: 'timeline',
      selectedYear: 1997,
      showUnknown: false,
      selectedUsage: 'all',
      selectedDistrict: null,
      selectedDecade: null,
    });
    expect(JSON.stringify(f)).toContain('1997');
    expect(JSON.stringify(f)).toContain('<=');
  });

  it('requires height > 0 for extrusion filter', () => {
    const f = buildExtrusionFilter({
      mode: 'age-map',
      selectedYear: 2025,
      showUnknown: true,
      selectedUsage: 'R',
      selectedDistrict: null,
      selectedDecade: null,
    });
    expect(JSON.stringify(f)).toContain('["get","h"]');
    expect(JSON.stringify(f)).toContain('["get","u"]');
  });

  it('highlights only selectedYear in timeline mode', () => {
    const off = buildHighlightYearFilter({
      mode: 'age-map',
      selectedYear: 1997,
      showUnknown: false,
      selectedUsage: 'all',
      selectedDistrict: null,
      selectedDecade: null,
    });
    expect(JSON.stringify(off)).toContain('-9999');

    const on = buildHighlightYearFilter({
      mode: 'timeline',
      selectedYear: 1997,
      showUnknown: false,
      selectedUsage: 'all',
      selectedDistrict: null,
      selectedDecade: null,
    });
    expect(JSON.stringify(on)).toContain('1997');
  });

  it('uses theme-appropriate unknown color in building color expression', () => {
    const darkExpr = JSON.stringify(buildBuildingColorExpression(false, 'dark'));
    const lightExpr = JSON.stringify(buildBuildingColorExpression(false, 'light'));
    expect(darkExpr).toContain(getUnknownColor('dark'));
    expect(lightExpr).toContain(getUnknownColor('light'));
    expect(getUnknownColor('light')).not.toBe(getUnknownColor('dark'));
  });

  it('embeds selected building and timeline highlight directly in single-pass color expression', () => {
    const selExpr = JSON.stringify(
      buildBuildingColorExpression(false, 'dark', {
        selectedBuildingId: '1003909',
        highlightYear: 2017,
      })
    );
    expect(selExpr).toContain('"1003909"');
    expect(selExpr).toContain(getSelectedColor('dark'));
    expect(selExpr).toContain('2017');
    expect(selExpr).toContain(getHighlightColor('dark'));
    expect(getSelectedColor('dark')).not.toBe(getHighlightColor('dark'));

    const fidExpr = JSON.stringify(
      buildBuildingColorExpression(false, 'light', {
        selectedFootprintFid: '3986',
      })
    );
    expect(fidExpr).toContain('"3986"');
    expect(fidExpr).toContain(getSelectedColor('light'));
    expect(getSelectedColor('light')).not.toBe(getHighlightColor('light'));

    // When both are set (clicking a specific polygon sharing a BD record ID), fid must win
    const bothExpr = JSON.stringify(
      buildBuildingColorExpression(false, 'dark', {
        selectedBuildingId: '5241877',
        selectedFootprintFid: '239374',
      })
    );
    expect(bothExpr).toContain('"fid"');
    expect(bothExpr).toContain('"239374"');
    expect(bothExpr).not.toContain('"5241877"');
  });
});

describe('bilingual search', () => {
  const sample: SearchIndexItem[] = [
    {
      i: '101',
      ne: 'Jardine House',
      nt: '怡和大廈',
      ae: '1 CONNAUGHT PLACE',
      ac: '康樂廣場1號',
      de: 'Central & Western',
      dc: '中西區',
      p: 'HK1/73',
      y: 1973,
      la: 22.2829,
      ln: 114.1592,
    },
    {
      i: '102',
      ne: 'Chater House',
      nt: '遮打大廈',
      ae: '8 CONNAUGHT ROAD CENTRAL',
      ac: '干諾道中8號',
      de: 'Central & Western',
      dc: '中西區',
      p: 'HK5/2002',
      y: 2002,
      la: 22.2822,
      ln: 114.1584,
    },
  ];

  it('normalizes full-width characters and punctuation', () => {
    expect(normalizeQuery('１　Ｃｏｎｎａｕｇｈｔ')).toBe('1 connaught');
  });

  it('ranks Chinese and English building name matches first', () => {
    expect(searchBuildings(sample, '怡和')[0].item.i).toBe('101');
    expect(searchBuildings(sample, 'chater')[0].item.i).toBe('102');
    expect(searchBuildings(sample, 'HK1/73')[0].item.i).toBe('101');
  });

  it('finds buildings by former names and flags matchedFormerName', () => {
    const renamed: SearchIndexItem[] = [
      {
        i: '1003909',
        ne: 'Telecom Digital Tower',
        nt: '電訊數碼大樓',
        ae: '58 TSUN YIP ST',
        ac: '駿業街58號',
        de: 'Kwun Tong',
        dc: '觀塘區',
        p: 'NK26/81',
        y: 1981,
        la: 22.3112,
        ln: 114.2231,
        fn: '宏開中心 · TY Wider · 宏開工業大廈 · WIDER INDUSTRIAL BUILDING',
      },
    ];
    for (const q of ['TY Wider', '宏開中心', 'Wider Industrial']) {
      const res = searchBuildings(renamed, q);
      expect(res[0].item.i).toBe('1003909');
      expect(res[0].matchedFormerName).toBe(true);
    }
  });
});

describe('URL state sync', () => {
  it('round-trips valid query parameters and rejects bad coords', () => {
    const qs = buildUrlSearch({
      year: 1997,
      mode: 'timeline',
      lang: 'en',
      theme: 'dark',
      basemap: 'satellite',
      district: 'Wan Chai',
      building: '12345',
      lat: 22.2812,
      lng: 114.1723,
      zoom: 15.5,
      pitch: 52,
      bearing: -15,
    });
    const parsed = parseUrlState(qs);
    expect(parsed.year).toBe(1997);
    expect(parsed.mode).toBe('timeline');
    expect(parsed.lang).toBe('en');
    expect(parsed.theme).toBe('dark');
    expect(parsed.basemap).toBe('satellite');
    expect(parsed.district).toBe('Wan Chai');
    expect(parsed.building).toBe('12345');
    expect(parsed.lat).toBeCloseTo(22.2812, 4);
    expect(parsed.lng).toBeCloseTo(114.1723, 4);

    // Default light theme & map basemap omitted from URL; invalid values ignored
    expect(buildUrlSearch({ theme: 'light', basemap: 'map' })).toBe('');
    expect(parseUrlState('?theme=light').theme).toBe('light');
    expect(parseUrlState('?theme=sepia').theme).toBeUndefined();
    expect(parseUrlState('?basemap=terrain').basemap).toBeUndefined();

    // Out-of-bounds HK coords ignored
    expect(parseUrlState('?lat=51.5&lng=-0.12').lat).toBeUndefined();
  });
});

describe('appStore actions', () => {
  it('stops playback, switches to age-map, and resets selectedYear to maxYear', async () => {
    const { useAppStore } = await import('../stores/appStore');
    useAppStore.setState({
      mode: 'single-year',
      minYear: 1947,
      maxYear: 2025,
      selectedYear: 1970,
      isPlaying: true,
    });
    useAppStore.getState().jumpToCurrent();
    const s = useAppStore.getState();
    expect(s.isPlaying).toBe(false);
    expect(s.mode).toBe('age-map');
    expect(s.selectedYear).toBe(2025);
  });

  it('defaults to light theme and toggles cleanly between light and dark', async () => {
    const { useAppStore } = await import('../stores/appStore');
    expect(useAppStore.getState().theme).toBe('light');
    useAppStore.getState().toggleTheme();
    expect(useAppStore.getState().theme).toBe('dark');
    useAppStore.getState().toggleTheme();
    expect(useAppStore.getState().theme).toBe('light');
  });

  it('defaults to street map and toggles cleanly between map and satellite', async () => {
    const { useAppStore } = await import('../stores/appStore');
    expect(useAppStore.getState().basemap).toBe('map');
    useAppStore.getState().toggleBasemap();
    expect(useAppStore.getState().basemap).toBe('satellite');
    useAppStore.getState().toggleBasemap();
    expect(useAppStore.getState().basemap).toBe('map');
  });
});

describe('property market open data helpers', () => {
  it('resolves core RVD office sub-districts accurately', async () => {
    const { resolveOfficeArea } = await import('../utils/market');
    expect(resolveOfficeArea('Central & Western', '1 CONNAUGHT PLACE')).toBe('Central');
    expect(resolveOfficeArea('Central & Western', '188 DES VOEUX ROAD WEST')).toBe('Sheung Wan');
    expect(resolveOfficeArea('Wan Chai', '1 HARBOUR ROAD')).toBe('Wan Chai / Causeway Bay');
    expect(resolveOfficeArea('Yau Tsim Mong', '21 CANTON ROAD')).toBe('Tsim Sha Tsui');
    expect(resolveOfficeArea('Yau Tsim Mong', '625 NATHAN ROAD')).toBe('Yau Ma Tei / Mong Kok');
    expect(resolveOfficeArea('Kwun Tong', '58 TSUN YIP STREET')).toBe('Kowloon Bay / Kwun Tong');
    expect(resolveOfficeArea('Tuen Mun', '1 TUEN MUN HEUNG SZE WUI RD')).toBeNull();
  });

  it('strictly matches TPS estates without false positives on private towers', async () => {
    const { matchTpsEstate, buildExternalPriceLinks, formatPsf, formatSignedPct } = await import('../utils/market');
    const mockMarket = {
      generatedAt: '2026-12-23T00:00:00Z',
      latestMonth: '2026-10',
      latestLrMonth: '2026-11',
      sqftPerSqm: 10.76391,
      sources: {} as never,
      byYear: [],
      latest: {} as never,
      tpsEstates: [
        {
          nameEn: 'LEUNG KING ESTATE',
          nameZh: '良景邨',
          lat: 22.40756,
          lng: 113.96332,
          totalDeals: 4000,
          recentDeals12m: 42,
          latestDate: '2026-12-22',
          medianPsfRecent: 1378,
          medianPriceRecent: 610600,
          avgDiscountPct: 79,
        },
      ],
    };

    expect(matchTpsEstate(mockMarket, { nameZh: '良景邨良俊樓', nameEn: 'Leung Chun House' })?.nameEn).toBe(
      'LEUNG KING ESTATE'
    );
    expect(matchTpsEstate(mockMarket, { nameEn: 'Grand YOHO Tower 3', lat: 22.408, lng: 113.964 })).toBeNull();

    const links = buildExternalPriceLinks({ nameZh: '怡和大廈', nameEn: 'Jardine House', language: 'zh-HK' });
    expect(links.centadata).toContain('hk.centanet.com');
    expect(links.midland).toContain('midland.com.hk');
    expect(links.rvdPio).toContain('rvdpi.gov.hk');

    expect(formatPsf(13459)).toBe('HK$13,459');
    expect(formatSignedPct(8.2)).toBe('+8.2%');
    expect(formatSignedPct(-4.5)).toBe('-4.5%');
  });

  it('computes identical FNV-1a detail shard keys to Python pipeline', async () => {
    const { detailShardKey } = await import('../utils/detailsLoader');
    expect(detailShardKey('1003909')).toBe('37');
    expect(detailShardKey('606599')).toBe('dc');
    expect(detailShardKey('101')).toBe('2f');
  });
});

describe('detail panel notes & irregularity messaging', () => {
  it('maps unmatched footprint noteReason tags cleanly', async () => {
    const { resolveUnmatchedNote } = await import('../components/BuildingPanel');
    const base = {
      fid: '1',
      nameEn: null,
      nameZh: null,
      blockType: 'Tower',
      heightMeters: 10,
      baseElevation: 4,
      roofElevation: 14,
      storeys: 3,
      matchConfidence: 'unmatched' as const,
      lat: 22.29,
      lng: 114.17,
    };
    expect(resolveUnmatchedNote({ ...base, noteReason: 'gov' }).titleKey).toBe('noteGovTitle');
    expect(resolveUnmatchedNote({ ...base, noteReason: 'hosp' }).titleKey).toBe('noteHospTitle');
    const amb = resolveUnmatchedNote({
      ...base,
      matchConfidence: 'ambiguous',
      noteReason: 'amb',
      ambiguousYears: '2017, 2018',
    });
    expect(amb.tone).toBe('warn');
    expect(amb.titleKey).toBe('noteAmbiguousTitle');
    expect(amb.years).toBe('2017, 2018');
    expect(resolveUnmatchedNote({ ...base, noteReason: 'struct' }).titleKey).toBe('noteStructTitle');
    expect(resolveUnmatchedNote({ ...base, noteReason: 'named' }).titleKey).toBe('noteNamedUnmatchedTitle');
    expect(resolveUnmatchedNote(base).bodyKey).toBe('unmatchedPolygonBody');
  });

  it('collects irregularity notes for matched records only when issues exist', async () => {
    const { collectMatchedIrregularityNotes } = await import('../components/BuildingPanel');
    const clean = {
      id: '1',
      sourceId: null,
      blockId: '1',
      nameEn: 'Regent Hong Kong',
      nameZh: '香港麗晶酒店',
      addressEn: '18 SALISBURY RD',
      addressZh: null,
      districtEn: 'Yau Tsim Mong',
      districtZh: '油尖旺區',
      regionEn: 'Kowloon',
      regionZh: '九龍',
      permitNumber: 'K25/83',
      permitDate: '1983-04-14',
      permitYear: 1983,
      buildingType: 'Tower',
      buildingTypeZh: null,
      usageEn: 'Office/Commercial',
      usageZh: null,
      heightMeters: 23.7,
      baseElevation: 35.6,
      roofElevation: 59.3,
      storeys: 14,
      footprintId: '305194',
      matchMethod: 'point-in-polygon',
      matchConfidence: 'high' as const,
      lat: 22.29,
      lng: 114.17,
    };
    expect(collectMatchedIrregularityNotes(clean, null, false)).toEqual([]);
    expect(
      collectMatchedIrregularityNotes(
        { ...clean, permitYear: null, footprintId: null, matchConfidence: 'ambiguous', heightMeters: null },
        null,
        false
      )
    ).toEqual(['noteMissingPermitDate', 'notePointAmbiguous']);
    expect(
      collectMatchedIrregularityNotes({ ...clean, heightMeters: null }, null, false)
    ).toEqual(['noteHeightMissing']);
    expect(
      collectMatchedIrregularityNotes(
        clean,
        {
          fid: '227390',
          nameEn: null,
          nameZh: null,
          blockType: 'Podium',
          heightMeters: 42.1,
          baseElevation: 196.0,
          roofElevation: 238.1,
          storeys: null,
          matchConfidence: 'high',
          matchMethod: 'tower-linked-podium',
          noteReason: null,
          ambiguousYears: null,
          slopedPodium: true,
          lat: 22.258,
          lng: 114.189,
        },
        false
      )
    ).toEqual(['noteSlopedPodium']);
  });
});
