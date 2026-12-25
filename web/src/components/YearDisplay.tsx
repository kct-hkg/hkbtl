import { useMemo } from 'react';
import { useAppStore } from '../stores/appStore';
import type { MarketStatsData, StatisticsData, UsageFilter } from '../types/building';
import { formatNumber, t } from '../utils/dates';
import { findMarketYearRow, formatPsf, formatSignedPct } from '../utils/market';

interface YearDisplayProps {
  statistics: StatisticsData | null;
  marketStats: MarketStatsData | null;
}

export function YearDisplay({ statistics, marketStats }: YearDisplayProps) {
  const language = useAppStore((s) => s.language);
  const mode = useAppStore((s) => s.mode);
  const selectedYear = useAppStore((s) => s.selectedYear);
  const selectedUsage = useAppStore((s) => s.selectedUsage);
  const showUnknown = useAppStore((s) => s.showUnknown);
  const setSelectedUsage = useAppStore((s) => s.setSelectedUsage);
  const toggleShowUnknown = useAppStore((s) => s.toggleShowUnknown);

  const yearInfo = useMemo(() => {
    if (!statistics) return null;
    if (mode === 'age-map') {
      const latest = statistics.byYear[statistics.byYear.length - 1];
      return {
        displayYear: statistics.maxYear,
        count: statistics.datedRecords,
        delta: latest?.count ?? 0,
        medianAge: statistics.medianAgeAtLatest,
      };
    }
    const row = statistics.byYear.find((r) => r.year === selectedYear);
    return {
      displayYear: selectedYear,
      count: mode === 'single-year' ? (row?.count ?? 0) : (row?.cumulative ?? 0),
      delta: row?.count ?? 0,
      medianAge: mode === 'single-year' ? Math.max(0, statistics.maxYear - selectedYear) : (row?.medianAgeAtYear ?? null),
    };
  }, [statistics, mode, selectedYear]);

  const isLatestMode = mode === 'age-map';

  const marketRow = useMemo(() => {
    if (!marketStats || !yearInfo) return null;
    if (isLatestMode && marketStats.byYear.length > 0) {
      return marketStats.byYear[marketStats.byYear.length - 1];
    }
    return findMarketYearRow(marketStats, yearInfo.displayYear);
  }, [marketStats, yearInfo, isLatestMode]);

  const usageOptions: Array<{ id: UsageFilter; label: string }> = [
    { id: 'all', label: t(language, 'usageAll') },
    { id: 'R', label: t(language, 'usageR') },
    { id: 'O', label: t(language, 'usageO') },
    { id: 'I', label: t(language, 'usageI') },
    { id: 'X', label: t(language, 'usageX') },
  ];

  const badgeLabel =
    mode === 'age-map'
      ? t(language, 'modeAgeMap')
      : mode === 'single-year'
        ? t(language, 'modeSingleYear')
        : t(language, 'modeTimeline');

  const displayPriceIndex = isLatestMode
    ? (marketStats?.latest.priceIndex ?? marketRow?.priceIndex ?? null)
    : (marketRow?.priceIndex ?? null);
  const displayRentIndex = isLatestMode
    ? (marketStats?.latest.rentIndex ?? marketRow?.rentIndex ?? null)
    : (marketRow?.rentIndex ?? null);
  const displayPriceYoY = isLatestMode ? marketStats?.latest.priceIndexYoY : null;

  const psfRangeText = useMemo(() => {
    if (!marketRow) return null;
    const vals = [marketRow.avgPsfNT, marketRow.avgPsfKLN, marketRow.avgPsfHK].filter(
      (v): v is number => v !== null
    );
    if (vals.length === 0) return null;
    const lo = Math.min(...vals);
    const hi = Math.max(...vals);
    if (lo === hi) return `${formatPsf(lo)}`;
    return `${formatPsf(lo)}–${hi.toLocaleString('en-US')}`;
  }, [marketRow]);

  return (
    <section className="year-card glass-panel" aria-label="Year and building statistics">
      <div className="year-hero">
        <div id="hud-year-value" className="year-number">
          {yearInfo?.displayYear ?? '—'}
        </div>
        <span className="year-badge">{badgeLabel}</span>
      </div>

      <div className="stats-grid">
        <div className="stat-block-full">
          <div id="hud-record-count" className="stat-value">
            {yearInfo ? formatNumber(yearInfo.count) : '—'}
          </div>
          <div className="stat-label">
            {mode === 'single-year' ? t(language, 'sameYearCount') : t(language, 'recordsLabel')}
          </div>
        </div>

        <div>
          <div className="stat-value accent">
            {yearInfo ? `+${formatNumber(yearInfo.delta)}` : '—'}
          </div>
          <div className="stat-label">{t(language, 'newThisYear')}</div>
        </div>

        <div>
          <div className="stat-value">
            {yearInfo?.medianAge !== null && yearInfo?.medianAge !== undefined
              ? `${yearInfo.medianAge.toFixed(0)} ${t(language, 'yearsUnit')}`
              : '—'}
          </div>
          <div className="stat-label">{t(language, 'medianAge')}</div>
        </div>
      </div>

      {marketStats && (
        <div id="hud-market-pulse" className="market-pulse-box">
          <div className="market-pulse-header">
            <span>{t(language, 'marketPulseTitle')}</span>
            <span className="mono">
              {isLatestMode ? marketStats.latestMonth : (yearInfo?.displayYear ?? '')}
            </span>
          </div>
          {marketRow ? (
            <div className="market-pulse-grid">
              <div>
                <div className="market-pulse-val mono">
                  {displayPriceIndex !== null ? displayPriceIndex.toFixed(1) : '—'}
                  {displayPriceYoY !== null && displayPriceYoY !== undefined && (
                    <span className={`yoy-chip${displayPriceYoY >= 0 ? ' pos' : ' neg'}`}>
                      {formatSignedPct(displayPriceYoY)}
                    </span>
                  )}
                </div>
                <div className="market-pulse-lbl">{t(language, 'marketPriceIndex')}</div>
              </div>
              <div>
                <div className="market-pulse-val mono">
                  {displayRentIndex !== null ? displayRentIndex.toFixed(1) : '—'}
                </div>
                <div className="market-pulse-lbl">{t(language, 'marketRentIndex')}</div>
              </div>
              {psfRangeText && (
                <div className="market-pulse-wide">
                  <span className="market-pulse-lbl">{t(language, 'marketAvgPsf')}</span>
                  <span className="market-pulse-sub mono">{psfRangeText}</span>
                </div>
              )}
              {marketRow.resTransactions !== null && (
                <div className="market-pulse-wide">
                  <span className="market-pulse-lbl">{t(language, 'marketResDeals')}</span>
                  <span className="market-pulse-sub mono">
                    {formatNumber(marketRow.resTransactions)}
                    {marketRow.resTransactionsMonths && marketRow.resTransactionsMonths < 12
                      ? ` (${marketRow.resTransactionsMonths}m)`
                      : ''}
                  </span>
                </div>
              )}
            </div>
          ) : (
            <div className="market-pulse-note">{t(language, 'marketIndexPre1979')}</div>
          )}
        </div>
      )}

      <div className="usage-pills" role="group" aria-label={t(language, 'usageLabel')}>
        {usageOptions.map((u) => (
          <button
            key={u.id}
            type="button"
            className={`usage-pill${selectedUsage === u.id ? ' active' : ''}`}
            onClick={() => setSelectedUsage(u.id)}
          >
            {u.label}
          </button>
        ))}
      </div>

      {mode !== 'single-year' && (
        <label className="checkbox-row">
          <input
            type="checkbox"
            checked={showUnknown}
            onChange={toggleShowUnknown}
          />
          <span>{t(language, 'showUnknown')}</span>
        </label>
      )}
    </section>
  );
}
