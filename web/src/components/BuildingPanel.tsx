import { AlertTriangle, Building2, CalendarSearch, Copy, ExternalLink, Info, Landmark, TrendingUp, X } from 'lucide-react';
import { getYearColor } from '../map/palette';
import { useAppStore } from '../stores/appStore';
import type {
  BuildingDetail,
  DomesticClassKey,
  FormerNameSource,
  Language,
  MarketRegionKey,
  MarketSectorMetric,
  MarketStatsData,
  MatchConfidence,
  SelectedFootprintFallback,
  TpsEstateStat,
} from '../types/building';
import { formatAgeText, formatNumber, t, type LocaleKey } from '../utils/dates';
import {
  buildExternalPriceLinks,
  formatPsf,
  formatSignedPct,
  matchTpsEstate,
  normalizeMarketRegion,
  resolveOfficeArea,
} from '../utils/market';

export interface PanelNoteConfig {
  tone: 'info' | 'warn' | 'neutral';
  titleKey: LocaleKey;
  bodyKey: LocaleKey;
  years?: string | null;
}

export function resolveUnmatchedNote(fp: SelectedFootprintFallback): PanelNoteConfig {
  const reason = fp.noteReason ?? (fp.matchConfidence === 'ambiguous' ? 'amb' : null);
  switch (reason) {
    case 'gov':
      return { tone: 'info', titleKey: 'noteGovTitle', bodyKey: 'noteGovBody' };
    case 'hosp':
      return { tone: 'info', titleKey: 'noteHospTitle', bodyKey: 'noteHospBody' };
    case 'amb':
      return {
        tone: 'warn',
        titleKey: 'noteAmbiguousTitle',
        bodyKey: 'noteAmbiguousBody',
        years: fp.ambiguousYears ?? null,
      };
    case 'struct':
      return { tone: 'neutral', titleKey: 'noteStructTitle', bodyKey: 'noteStructBody' };
    case 'named':
      return { tone: 'neutral', titleKey: 'noteNamedUnmatchedTitle', bodyKey: 'noteNamedUnmatchedBody' };
    default:
      return { tone: 'neutral', titleKey: 'noteVillageTitle', bodyKey: 'unmatchedPolygonBody' };
  }
}

export function collectMatchedIrregularityNotes(
  detail: BuildingDetail,
  fp: SelectedFootprintFallback | null,
  isSecondaryFp: boolean
): LocaleKey[] {
  const notes: LocaleKey[] = [];
  if (detail.permitYear === null) {
    notes.push('noteMissingPermitDate');
  }
  if (!detail.footprintId && !isSecondaryFp) {
    notes.push(detail.matchConfidence === 'ambiguous' ? 'notePointAmbiguous' : 'notePointNoFootprint');
  }
  const hasFootprint = Boolean(detail.footprintId || isSecondaryFp);
  const displayHeight = isSecondaryFp ? fp!.heightMeters : detail.heightMeters;
  if (hasFootprint && displayHeight === null) {
    notes.push('noteHeightMissing');
  }
  if (fp?.slopedPodium) {
    notes.push('noteSlopedPodium');
  }
  return notes;
}

function formatBlockType(lang: Language, blockType: string | null | undefined): string {
  switch (blockType) {
    case 'Tower':
      return t(lang, 'typeTower');
    case 'Podium':
      return t(lang, 'typePodium');
    case 'Open-sided Structure':
      return t(lang, 'typeOpenSided');
    case 'Temporary Structure':
      return t(lang, 'typeTemporary');
    default:
      return blockType ?? '—';
  }
}

interface BuildingPanelProps {
  detailsMap: Record<string, BuildingDetail> | null;
  detailLoading?: boolean;
  marketStats: MarketStatsData | null;
  referenceYear: number;
  onCopyBuildingLink: (id: string) => void;
}

function formerSourceLabel(lang: Language, src: FormerNameSource, period?: string | null): string {
  const base =
    src === 'rvd-archive'
      ? t(lang, 'nameSourceRvdArchive')
      : src === 'landsd-podium'
        ? t(lang, 'nameSourceLandsdPodium')
        : t(lang, 'nameSourceBdRecord');
  return period ? `${base} · ${period}` : base;
}

function matchLabel(lang: Language, mc: MatchConfidence, method?: string | null): string {
  if (method === 'tower-linked-podium') {
    return t(lang, 'matchTowerLinkedPodium');
  }
  if (method === 'podium-inherited') {
    return t(lang, 'matchPodiumLinked');
  }
  if (method === 'swapped-type-containment' || method === 'podium-tower-reroute') {
    return t(lang, 'matchTowerPodiumCorrected');
  }
  if (method === 'name-verified-proximity') {
    return t(lang, 'matchNameVerifiedProximity');
  }
  switch (mc) {
    case 'high':
      return t(lang, 'matchHigh');
    case 'medium':
      return t(lang, 'matchMedium');
    case 'low':
      return t(lang, 'matchLow');
    case 'ambiguous':
      return t(lang, 'matchAmbiguous');
    default:
      return t(lang, 'matchUnmatched');
  }
}

function regionLabel(lang: Language, reg: MarketRegionKey): string {
  if (reg === 'Hong Kong') return t(lang, 'marketRegionHK');
  if (reg === 'Kowloon') return t(lang, 'marketRegionKLN');
  return t(lang, 'marketRegionNT');
}

function TpsSummaryCard({ estate, language }: { estate: TpsEstateStat; language: Language }) {
  const title = language === 'zh-HK' ? estate.nameZh || estate.nameEn : estate.nameEn;
  return (
    <div id="panel-tps-card" className="tps-box">
      <div className="market-ref-header">
        <span className="market-ref-title">
          <Building2 size={12} />
          {t(language, 'marketTpsTitle')}
        </span>
      </div>
      <div className="tps-estate-name">{title}</div>
      <div className="tps-grid">
        <div>
          <div className="tps-val mono">{formatPsf(estate.medianPsfRecent)}</div>
          <div className="tps-lbl">{t(language, 'marketTpsMedianPsf')}</div>
        </div>
        <div>
          <div className="tps-val mono">
            {estate.medianPriceRecent !== null
              ? `HK$${(estate.medianPriceRecent / 1_000_000).toFixed(2)}M`
              : '—'}
          </div>
          <div className="tps-lbl">{t(language, 'marketTpsMedianPrice')}</div>
        </div>
        <div>
          <div className="tps-val mono">
            {formatNumber(estate.recentDeals12m)} / {formatNumber(estate.totalDeals)}
          </div>
          <div className="tps-lbl">{t(language, 'marketTpsRecent12m')}</div>
        </div>
        <div>
          <div className="tps-val mono">
            {estate.avgDiscountPct !== null ? `${estate.avgDiscountPct.toFixed(0)}%` : '—'}
          </div>
          <div className="tps-lbl">{t(language, 'marketTpsDiscount')}</div>
        </div>
      </div>
      {estate.latestDate && (
        <div className="market-ref-sub mono">
          {t(language, 'marketTpsLatest')}: {estate.latestDate}
        </div>
      )}
    </div>
  );
}

function ExternalLinksCard({
  nameZh,
  nameEn,
  addressZh,
  addressEn,
  language,
}: {
  nameZh?: string | null;
  nameEn?: string | null;
  addressZh?: string | null;
  addressEn?: string | null;
  language: Language;
}) {
  const links = buildExternalPriceLinks({ nameZh, nameEn, addressZh, addressEn, language });
  return (
    <div id="panel-external-links" className="ext-links-box">
      <div className="ext-links-title">{t(language, 'marketExternalTitle')}</div>
      <div className="ext-links-row">
        <a
          href={links.centadata}
          target="_blank"
          rel="noopener noreferrer"
          className="ext-link-btn"
        >
          <span>{t(language, 'marketLinkCentadata')}</span>
          <ExternalLink size={11} />
        </a>
        <a
          href={links.midland}
          target="_blank"
          rel="noopener noreferrer"
          className="ext-link-btn"
        >
          <span>{t(language, 'marketLinkMidland')}</span>
          <ExternalLink size={11} />
        </a>
        <a
          href={links.rvdPio}
          target="_blank"
          rel="noopener noreferrer"
          className="ext-link-btn"
        >
          <span>{t(language, 'marketLinkRvdPio')}</span>
          <ExternalLink size={11} />
        </a>
      </div>
    </div>
  );
}

function MetricTableRow({
  label,
  metric,
}: {
  label: string;
  metric: MarketSectorMetric | null | undefined;
}) {
  if (!metric || (metric.pricePsf === null && metric.rentPsf === null)) return null;
  return (
    <tr>
      <td>{label}</td>
      <td className="mono num">
        {formatPsf(metric.pricePsf)}
        {metric.yoyPct !== null && metric.yoyPct !== undefined && (
          <span className={`yoy-inline${metric.yoyPct >= 0 ? ' pos' : ' neg'}`}>
            {formatSignedPct(metric.yoyPct)}
          </span>
        )}
      </td>
      <td className="mono num">{metric.rentPsf !== null ? `$${metric.rentPsf.toFixed(1)}` : '—'}</td>
      <td className="mono num">{metric.yieldPct !== null ? `${metric.yieldPct.toFixed(1)}%` : '—'}</td>
    </tr>
  );
}

function RegionalMarketCard({
  detail,
  marketStats,
  language,
}: {
  detail: BuildingDetail;
  marketStats: MarketStatsData;
  language: Language;
}) {
  const region = normalizeMarketRegion(detail.regionEn);
  if (!region) return null;

  const usage = detail.usageEn ?? '';
  const isOfficeCommercial = usage === 'Office/Commercial';
  const isIndustrial = usage === 'Industrial';
  const isDomestic = !isOfficeCommercial && !isIndustrial;

  const officeArea = isOfficeCommercial ? resolveOfficeArea(detail.districtEn, detail.addressEn) : null;
  const officePair = isOfficeCommercial
    ? (officeArea ? marketStats.latest.offices.byArea[officeArea] : null) ??
      (region === 'Hong Kong' || region === 'Kowloon' ? marketStats.latest.offices[region] : null)
    : null;

  const sectorTitle = isOfficeCommercial
    ? `${t(language, 'marketSectorOffice')} / ${t(language, 'marketSectorRetail')}`
    : isIndustrial
      ? t(language, 'marketSectorIndustrial')
      : t(language, 'marketSectorDomestic');

  const domesticClasses: Array<{ key: DomesticClassKey; labelKey: 'marketClassA' | 'marketClassB' | 'marketClassC' | 'marketClassD' }> = [
    { key: 'A', labelKey: 'marketClassA' },
    { key: 'B', labelKey: 'marketClassB' },
    { key: 'C', labelKey: 'marketClassC' },
    { key: 'D', labelKey: 'marketClassD' },
  ];

  return (
    <div id="panel-market-ref" className="market-ref-box">
      <div className="market-ref-header">
        <span className="market-ref-title">
          <TrendingUp size={12} />
          {t(language, 'marketRefTitle')}
        </span>
        <span className="market-ref-date mono">{marketStats.latest.month}</span>
      </div>

      <div className="market-ref-meta">
        <span>{regionLabel(language, region)} · {sectorTitle}</span>
      </div>

      <table className="market-table">
        <thead>
          <tr>
            <th>{t(language, 'marketColSize')}</th>
            <th className="num">{t(language, 'marketColPrice')}</th>
            <th className="num">{t(language, 'marketColRent')}</th>
            <th className="num">{t(language, 'marketColYield')}</th>
          </tr>
        </thead>
        <tbody>
          {isDomestic &&
            domesticClasses.map(({ key, labelKey }) => (
              <MetricTableRow
                key={key}
                label={t(language, labelKey)}
                metric={marketStats.latest.domestic[region]?.[key]}
              />
            ))}

          {isOfficeCommercial && (
            <>
              <MetricTableRow
                label={officeArea ? `${t(language, 'marketGradeA')} (${officeArea.split('/')[0].trim()})` : t(language, 'marketGradeA')}
                metric={officePair?.gradeA}
              />
              <MetricTableRow
                label={officeArea ? `${t(language, 'marketGradeB')} (${officeArea.split('/')[0].trim()})` : t(language, 'marketGradeB')}
                metric={officePair?.gradeB}
              />
              <MetricTableRow
                label={t(language, 'marketSectorRetail')}
                metric={marketStats.latest.retail[region]}
              />
            </>
          )}

          {isIndustrial && (
            <MetricTableRow
              label={t(language, 'marketSectorIndustrial')}
              metric={marketStats.latest.industrial[region]}
            />
          )}
        </tbody>
      </table>

      <div className="market-ref-disclaimer">
        {t(language, 'marketRefDisclaimer')}
        {isOfficeCommercial && officePair?.gradeA?.period
          ? ` · ${t(language, 'marketOfficeWindowNote')} (${officePair.gradeA.period})`
          : ''}
      </div>
    </div>
  );
}

export function BuildingPanel({
  detailsMap,
  detailLoading = false,
  marketStats,
  referenceYear,
  onCopyBuildingLink,
}: BuildingPanelProps) {
  const language = useAppStore((s) => s.language);
  const colorblindPalette = useAppStore((s) => s.colorblindPalette);
  const selectedBuildingId = useAppStore((s) => s.selectedBuildingId);
  const selectedFootprintFallback = useAppStore((s) => s.selectedFootprintFallback);
  const selectBuilding = useAppStore((s) => s.selectBuilding);
  const setMode = useAppStore((s) => s.setMode);
  const setSelectedYear = useAppStore((s) => s.setSelectedYear);

  if (!selectedBuildingId && !selectedFootprintFallback) return null;

  const detail = selectedBuildingId ? detailsMap?.[selectedBuildingId] ?? null : null;

  if (!detail && selectedBuildingId && detailLoading) {
    return (
      <aside id="building-detail-panel" className="building-panel glass-panel" aria-label="Building details">
        <div className="panel-header">
          <div style={{ fontSize: 13, fontWeight: 600 }}>{t(language, 'loadingBuildingDetails')}</div>
          <button
            id="panel-close-btn"
            type="button"
            className="panel-close"
            onClick={() => selectBuilding(null, null)}
            aria-label={t(language, 'panelClose')}
          >
            <X size={16} />
          </button>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '8px 0' }}>
          <div className="spinner" style={{ width: 20, height: 20, borderWidth: 2 }} />
          <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
            #{selectedBuildingId}
          </span>
        </div>
      </aside>
    );
  }

  // Unmatched LandsD footprint drawer
  if (!detail && selectedFootprintFallback) {
    const fp = selectedFootprintFallback;
    const title = language === 'zh-HK' ? (fp.nameZh || fp.nameEn || t(language, 'unmatchedPolygonTitle')) : (fp.nameEn || fp.nameZh || t(language, 'unmatchedPolygonTitle'));
    const subtitle = language === 'zh-HK' ? (fp.nameEn && fp.nameZh ? fp.nameEn : '') : (fp.nameZh && fp.nameEn ? fp.nameZh : '');
    const tpsMatch = matchTpsEstate(marketStats, {
      nameEn: fp.nameEn,
      nameZh: fp.nameZh,
      lat: fp.lat,
      lng: fp.lng,
    });
    const noteCfg = resolveUnmatchedNote(fp);
    const hideAgencyLinks = fp.noteReason === 'gov' || fp.noteReason === 'hosp' || fp.noteReason === 'struct';
    const NoteIcon =
      fp.noteReason === 'gov' ? Landmark : noteCfg.tone === 'warn' ? AlertTriangle : Info;

    return (
      <aside id="building-detail-panel" className="building-panel glass-panel" aria-label="Building details">
        <div className="panel-header">
          <div>
            <h2 className="panel-title">{title}</h2>
            {subtitle && <div className="panel-subtitle">{subtitle}</div>}
          </div>
          <button
            type="button"
            className="panel-close"
            onClick={() => selectBuilding(null, null)}
            aria-label={t(language, 'panelClose')}
          >
            <X size={16} />
          </button>
        </div>

        <div id="panel-note-box" className={`panel-note-box ${noteCfg.tone}`} role="note">
          <div className="panel-note-header">
            <NoteIcon size={13} aria-hidden="true" />
            <span>{t(language, noteCfg.titleKey)}</span>
          </div>
          <p className="panel-note-body">{t(language, noteCfg.bodyKey)}</p>
          {fp.slopedPodium && (
            <p className="panel-note-body" style={{ marginTop: 6 }}>
              {t(language, 'noteSlopedPodium')}
            </p>
          )}
          {noteCfg.years && (
            <div className="panel-note-years mono">
              <span>{t(language, 'noteAmbiguousYearsPrefix')}</span>
              <span>{noteCfg.years}</span>
            </div>
          )}
        </div>

        {tpsMatch && <TpsSummaryCard estate={tpsMatch} language={language} />}

        <div className="detail-list">
          <div className="detail-row">
            <span className="detail-key">{t(language, 'typeLabel')}</span>
            <span className="detail-val">{formatBlockType(language, fp.blockType)}</span>
          </div>
          <div className="detail-row">
            <span className="detail-key">{t(language, 'heightLabel')}</span>
            <span className="detail-val mono">
              {fp.heightMeters !== null ? `${fp.heightMeters.toFixed(1)} m` : t(language, 'heightUnavailable')}
            </span>
          </div>
          {fp.baseElevation !== null && fp.roofElevation !== null && (
            <div className="detail-row">
              <span className="detail-key">{t(language, 'elevationLabel')}</span>
              <span className="detail-val mono">{fp.baseElevation.toFixed(1)} – {fp.roofElevation.toFixed(1)} m</span>
            </div>
          )}
          {fp.storeys !== null && (
            <div className="detail-row">
              <span className="detail-key">{t(language, 'storeysLabel')}</span>
              <span className="detail-val mono">{fp.storeys}</span>
            </div>
          )}
          <div className="detail-row">
            <span className="detail-key">{t(language, 'matchLabel')}</span>
            <span className="detail-val">{matchLabel(language, fp.matchConfidence, fp.matchMethod)}</span>
          </div>
        </div>

        {(fp.nameZh || fp.nameEn) && !hideAgencyLinks && (
          <ExternalLinksCard nameZh={fp.nameZh} nameEn={fp.nameEn} language={language} />
        )}

        <div className="source-note">
          <div>{t(language, 'sourceLandsD')}</div>
          {tpsMatch && <div>{t(language, 'sourceHaTps')}</div>}
        </div>
      </aside>
    );
  }

  if (!detail) return null;

  const fp = selectedFootprintFallback;
  const isSecondaryFp = Boolean(fp && detail.footprintId && fp.fid !== detail.footprintId);
  const displayNameEn = isSecondaryFp && fp?.nameEn ? fp.nameEn : detail.nameEn;
  const displayNameZh = isSecondaryFp && fp?.nameZh ? fp.nameZh : detail.nameZh;
  const displayBlockType =
    fp?.blockType ??
    (detail.matchMethod === 'swapped-type-containment' ? 'Tower' : detail.buildingType);
  const displayHeight = isSecondaryFp ? fp!.heightMeters : detail.heightMeters;
  const displayBaseElev = isSecondaryFp ? fp!.baseElevation : detail.baseElevation;
  const displayRoofElev = isSecondaryFp ? fp!.roofElevation : detail.roofElevation;
  const displayStoreys = isSecondaryFp ? fp!.storeys : detail.storeys;
  const displayMatchConf = isSecondaryFp ? fp!.matchConfidence : detail.matchConfidence;
  const displayMatchMethod = (isSecondaryFp ? fp!.matchMethod : detail.matchMethod) ?? fp?.matchMethod ?? null;
  const displayFormerNames = isSecondaryFp ? undefined : detail.formerNames;

  const title =
    language === 'zh-HK'
      ? displayNameZh || detail.addressZh || displayNameEn || detail.addressEn || detail.id
      : displayNameEn || detail.addressEn || displayNameZh || detail.addressZh || detail.id;
  const subtitle =
    language === 'zh-HK'
      ? displayNameEn || (displayNameZh ? detail.addressZh : detail.addressEn) || ''
      : displayNameZh || (displayNameEn ? detail.addressEn : detail.addressZh) || '';
  const yearColor = getYearColor(detail.permitYear, colorblindPalette);
  const showRvdSource =
    detail.nameSource === 'rvd' ||
    Boolean(displayFormerNames?.some((f) => f.source === 'rvd-archive'));

  const tpsMatch = matchTpsEstate(marketStats, {
    nameEn: displayNameEn,
    nameZh: displayNameZh,
    addressEn: detail.addressEn,
    addressZh: detail.addressZh,
    lat: detail.lat,
    lng: detail.lng,
  });
  const irregularityNotes = collectMatchedIrregularityNotes(detail, fp, isSecondaryFp);

  return (
    <aside id="building-detail-panel" className="building-panel glass-panel" aria-label="Building details">
      <div className="panel-header">
        <div>
          <h2 className="panel-title">{title}</h2>
          {subtitle && <div className="panel-subtitle">{subtitle}</div>}
        </div>
        <button
          id="panel-close-btn"
          type="button"
          className="panel-close"
          onClick={() => selectBuilding(null, null)}
          aria-label={t(language, 'panelClose')}
        >
          <X size={16} />
        </button>
      </div>

      <div className="panel-year-box">
        <div>
          <div className="panel-year-num" style={{ color: yearColor }}>
            {detail.permitYear ?? '—'}
          </div>
          <div style={{ fontSize: 10.5, color: 'var(--text-muted)', marginTop: 3 }}>
            {t(language, 'permitYearLabel')}
          </div>
        </div>
        <div className="panel-age-chip">
          {formatAgeText(detail.permitYear, referenceYear, language)}
        </div>
      </div>

      {displayFormerNames && displayFormerNames.length > 0 && (
        <div className="former-names-box" aria-label={t(language, 'formerNamesLabel')}>
          <div className="former-names-title">{t(language, 'formerNamesLabel')}</div>
          <div className="former-names-list">
            {displayFormerNames.map((fn, idx) => {
              const label =
                language === 'zh-HK'
                  ? [fn.nameZh, fn.nameEn].filter(Boolean).join(' · ')
                  : [fn.nameEn, fn.nameZh].filter(Boolean).join(' · ');
              return (
                <div key={`${label}-${idx}`} className="former-name-item">
                  <span className="former-name-text">{label}</span>
                  <span className="former-name-badge">
                    {formerSourceLabel(language, fn.source, fn.period)}
                  </span>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {irregularityNotes.length > 0 && (
        <div id="panel-note-box" className="panel-note-box warn" role="note">
          <div className="panel-note-header">
            <AlertTriangle size={13} aria-hidden="true" />
            <span>{t(language, 'noteDataIrregularityTitle')}</span>
          </div>
          {irregularityNotes.length === 1 ? (
            <p className="panel-note-body">{t(language, irregularityNotes[0])}</p>
          ) : (
            <ul className="panel-note-list panel-note-body">
              {irregularityNotes.map((key) => (
                <li key={key}>{t(language, key)}</li>
              ))}
            </ul>
          )}
        </div>
      )}

      <div className="detail-list">
        <div className="detail-row">
          <span className="detail-key">{t(language, 'addressLabel')}</span>
          <span className="detail-val">
            {language === 'zh-HK' ? detail.addressZh || detail.addressEn || '—' : detail.addressEn || detail.addressZh || '—'}
          </span>
        </div>
        <div className="detail-row">
          <span className="detail-key">{t(language, 'districtLabel')}</span>
          <span className="detail-val">
            {language === 'zh-HK' ? detail.districtZh || detail.districtEn || '—' : detail.districtEn || detail.districtZh || '—'}
          </span>
        </div>
        <div className="detail-row">
          <span className="detail-key">{t(language, 'usageLabel')}</span>
          <span className="detail-val">
            {language === 'zh-HK' ? detail.usageZh || detail.usageEn || '—' : detail.usageEn || detail.usageZh || '—'}
          </span>
        </div>
        <div className="detail-row">
          <span className="detail-key">{t(language, 'typeLabel')}</span>
          <span className="detail-val">{formatBlockType(language, displayBlockType)}</span>
        </div>
        <div className="detail-row">
          <span className="detail-key">{t(language, 'heightLabel')}</span>
          <span className="detail-val mono">
            {displayHeight !== null ? `${displayHeight.toFixed(1)} m` : t(language, 'heightUnavailable')}
          </span>
        </div>
        {displayBaseElev !== null && displayRoofElev !== null && (
          <div className="detail-row">
            <span className="detail-key">{t(language, 'elevationLabel')}</span>
            <span className="detail-val mono">
              {displayBaseElev.toFixed(1)} – {displayRoofElev.toFixed(1)} m
            </span>
          </div>
        )}
        {displayStoreys !== null && (
          <div className="detail-row">
            <span className="detail-key">{t(language, 'storeysLabel')}</span>
            <span className="detail-val mono">{displayStoreys}</span>
          </div>
        )}
        <div className="detail-row">
          <span className="detail-key">{t(language, 'permitDateLabel')}</span>
          <span className="detail-val mono">{detail.permitDate ?? '—'}</span>
        </div>
        <div className="detail-row">
          <span className="detail-key">{t(language, 'permitNoLabel')}</span>
          <span className="detail-val mono">{detail.permitNumber ?? '—'}</span>
        </div>
        <div className="detail-row">
          <span className="detail-key">{t(language, 'blockIdLabel')}</span>
          <span className="detail-val mono">{detail.blockId ?? detail.id}</span>
        </div>
        {(detail.footprintId || isSecondaryFp) && (
          <div className="detail-row">
            <span className="detail-key">{t(language, 'matchLabel')}</span>
            <span className="detail-val">{matchLabel(language, displayMatchConf, displayMatchMethod)}</span>
          </div>
        )}
      </div>

      {tpsMatch && <TpsSummaryCard estate={tpsMatch} language={language} />}

      {marketStats && (
        <RegionalMarketCard detail={detail} marketStats={marketStats} language={language} />
      )}

      <ExternalLinksCard
        nameZh={displayNameZh}
        nameEn={displayNameEn}
        addressZh={detail.addressZh}
        addressEn={detail.addressEn}
        language={language}
      />

      <div className="panel-actions">
        {detail.permitYear !== null && (
          <button
            type="button"
            className="action-btn primary"
            onClick={() => {
              setSelectedYear(detail.permitYear!);
              setMode('single-year');
            }}
          >
            <CalendarSearch size={14} />
            {t(language, 'viewSameYear')} ({detail.permitYear})
          </button>
        )}
        <button
          type="button"
          className="action-btn"
          onClick={() => onCopyBuildingLink(detail.id)}
        >
          <Copy size={14} />
          {t(language, 'copyBuildingLink')}
        </button>
      </div>

      <div className="source-note">
        <div>{t(language, 'sourceBD')}</div>
        {detail.footprintId && <div>{t(language, 'sourceLandsD')}</div>}
        {showRvdSource && <div>{t(language, 'sourceRVD')}</div>}
        {marketStats && <div>{t(language, 'sourceRvdMarket')}</div>}
        {tpsMatch && <div>{t(language, 'sourceHaTps')}</div>}
      </div>
    </aside>
  );
}
