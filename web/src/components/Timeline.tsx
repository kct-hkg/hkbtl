import { useMemo, useState } from 'react';
import { ChevronLeft, ChevronRight, Pause, Play, RotateCcw, SkipForward, TrendingUp } from 'lucide-react';
import { getYearColor } from '../map/palette';
import { useAppStore } from '../stores/appStore';
import type { MarketStatsData, PlaybackSpeed, StatisticsData } from '../types/building';
import { formatNumber, t } from '../utils/dates';
import { findMarketYearRow } from '../utils/market';

interface TimelineProps {
  statistics: StatisticsData | null;
  marketStats: MarketStatsData | null;
}

const SPEEDS: PlaybackSpeed[] = [1, 2, 5, 10];

export function Timeline({ statistics, marketStats }: TimelineProps) {
  const language = useAppStore((s) => s.language);
  const theme = useAppStore((s) => s.theme);
  const mode = useAppStore((s) => s.mode);
  const minYear = useAppStore((s) => s.minYear);
  const maxYear = useAppStore((s) => s.maxYear);
  const selectedYear = useAppStore((s) => s.selectedYear);
  const isPlaying = useAppStore((s) => s.isPlaying);
  const playbackSpeed = useAppStore((s) => s.playbackSpeed);
  const colorblindPalette = useAppStore((s) => s.colorblindPalette);
  const setSelectedYear = useAppStore((s) => s.setSelectedYear);
  const setMode = useAppStore((s) => s.setMode);
  const togglePlay = useAppStore((s) => s.togglePlay);
  const jumpToCurrent = useAppStore((s) => s.jumpToCurrent);
  const setIsPlaying = useAppStore((s) => s.setIsPlaying);
  const setPlaybackSpeed = useAppStore((s) => s.setPlaybackSpeed);
  const stepYear = useAppStore((s) => s.stepYear);

  const [showPriceOverlay, setShowPriceOverlay] = useState(true);

  const histogram = useMemo(() => {
    const rows = statistics?.byYear ?? [];
    const maxCount = rows.reduce((m, r) => Math.max(m, r.count), 1);
    return { rows, maxCount };
  }, [statistics]);

  const priceOverlay = useMemo(() => {
    if (!marketStats || histogram.rows.length === 0) return null;
    const priceByYear = new Map<number, number>();
    let maxIdx = 1;
    for (const m of marketStats.byYear) {
      if (m.priceIndex !== null) {
        priceByYear.set(m.year, m.priceIndex);
        if (m.priceIndex > maxIdx) maxIdx = m.priceIndex;
      }
    }
    const pts: Array<{ year: number; x: number; y: number; val: number }> = [];
    histogram.rows.forEach((row, idx) => {
      const val = priceByYear.get(row.year);
      if (val !== undefined) {
        const y = 34 - (val / maxIdx) * 30;
        pts.push({ year: row.year, x: idx + 0.5, y, val });
      }
    });
    if (pts.length < 2) return null;
    const polyline = pts.map((p) => `${p.x.toFixed(2)},${p.y.toFixed(2)}`).join(' ');
    const activeYr = mode === 'age-map' ? maxYear : selectedYear;
    const activePt = pts.find((p) => p.year === activeYr) ?? null;
    return { pts, polyline, activePt };
  }, [marketStats, histogram.rows, mode, maxYear, selectedYear]);

  const activeMarketRow = useMemo(() => {
    const yr = mode === 'age-map' ? maxYear : selectedYear;
    return findMarketYearRow(marketStats, yr);
  }, [marketStats, mode, maxYear, selectedYear]);

  const jumpToYear = (y: number) => {
    setSelectedYear(y);
    if (mode === 'age-map') setMode('timeline');
  };

  const axisTicks = useMemo(() => {
    const ticks: number[] = [];
    const span = Math.max(1, maxYear - minYear);
    const step = span > 60 ? 20 : 10;
    const first = Math.ceil(minYear / step) * step;
    ticks.push(minYear);
    for (let y = first; y < maxYear - 5; y += step) {
      if (y > minYear + 5) ticks.push(y);
    }
    ticks.push(maxYear);
    return ticks;
  }, [minYear, maxYear]);

  const overlayStroke = theme === 'light' ? '#D97706' : '#FBBF24';

  return (
    <section className="timeline-dock glass-panel" aria-label="Historical building timeline">
      <div className="timeline-top">
        <div className="playback-controls">
          <button
            id="timeline-reset-btn"
            type="button"
            className="step-btn"
            title={t(language, 'reset')}
            aria-label={t(language, 'reset')}
            onClick={() => {
              setIsPlaying(false);
              setMode('timeline');
              setSelectedYear(minYear);
            }}
          >
            <RotateCcw size={14} />
          </button>

          <button
            id="timeline-prev-btn"
            type="button"
            className="step-btn"
            title={t(language, 'prevYear')}
            aria-label={t(language, 'prevYear')}
            onClick={() => {
              if (mode === 'age-map') setMode('timeline');
              stepYear(-1);
            }}
          >
            <ChevronLeft size={16} />
          </button>

          <button
            id="timeline-play-btn"
            type="button"
            className="play-btn"
            title={isPlaying ? t(language, 'pause') : t(language, 'play')}
            aria-label={isPlaying ? t(language, 'pause') : t(language, 'play')}
            onClick={togglePlay}
          >
            {isPlaying ? <Pause size={15} fill="currentColor" /> : <Play size={15} fill="currentColor" style={{ marginLeft: 2 }} />}
          </button>

          <button
            id="timeline-next-btn"
            type="button"
            className="step-btn"
            title={t(language, 'nextYear')}
            aria-label={t(language, 'nextYear')}
            onClick={() => {
              if (mode === 'age-map') setMode('timeline');
              stepYear(1);
            }}
          >
            <ChevronRight size={16} />
          </button>

          <button
            id="timeline-current-btn"
            type="button"
            className={`current-btn${mode === 'age-map' ? ' active' : ' highlight'}`}
            title={t(language, 'jumpToCurrent')}
            aria-label={t(language, 'jumpToCurrent')}
            onClick={jumpToCurrent}
          >
            <SkipForward size={12} />
            <span>{t(language, 'currentBtn')}</span>
          </button>
        </div>

        <div className="timeline-center-meta">
          <div className="timeline-year-label">
            <strong>{mode === 'age-map' ? `${minYear}–${maxYear}` : selectedYear}</strong>
          </div>
          {priceOverlay && (
            <button
              id="timeline-price-toggle"
              type="button"
              className={`price-overlay-pill${showPriceOverlay ? ' active' : ''}`}
              onClick={() => setShowPriceOverlay((v) => !v)}
              title={`${t(language, 'marketPriceIndex')} (RVD 1999=100)`}
            >
              <TrendingUp size={11} />
              <span>{t(language, 'marketIndexToggle')}</span>
              {showPriceOverlay && (
                <strong className="mono">
                  {(mode === 'age-map'
                    ? (marketStats?.latest.priceIndex ?? activeMarketRow?.priceIndex)
                    : activeMarketRow?.priceIndex
                  )?.toFixed(1) ?? '—'}
                </strong>
              )}
            </button>
          )}
        </div>

        <div className="speed-group" role="group" aria-label={t(language, 'speed')}>
          {SPEEDS.map((sp) => (
            <button
              key={sp}
              type="button"
              className={`speed-btn${playbackSpeed === sp ? ' active' : ''}`}
              onClick={() => setPlaybackSpeed(sp)}
            >
              {sp}×
            </button>
          ))}
        </div>
      </div>

      {/* Interactive SVG Permit Histogram + RVD Price Index Overlay */}
      {histogram.rows.length > 0 && (
        <div className="histogram-wrap">
          <svg
            className="histogram-svg"
            viewBox={`0 0 ${histogram.rows.length} 36`}
            preserveAspectRatio="none"
            role="img"
            aria-label="Annual occupation permit record histogram and RVD property price index"
          >
            {histogram.rows.map((row, idx) => {
              const h = Math.max(1.5, (row.count / histogram.maxCount) * 34);
              const isSelected = row.year === selectedYear && mode !== 'age-map';
              const isVisible =
                mode === 'age-map' ||
                (mode === 'timeline' && row.year <= selectedYear) ||
                (mode === 'single-year' && row.year === selectedYear);
              return (
                <rect
                  key={row.year}
                  x={idx + 0.08}
                  y={36 - h}
                  width={0.84}
                  height={h}
                  rx={0.15}
                  fill={
                    isSelected
                      ? theme === 'light'
                        ? '#0F172A'
                        : '#FFFFFF'
                      : getYearColor(row.year, colorblindPalette)
                  }
                  opacity={isSelected ? 1 : isVisible ? 0.78 : 0.16}
                  onClick={() => jumpToYear(row.year)}
                >
                  <title>{`${row.year}: ${formatNumber(row.count)}`}</title>
                </rect>
              );
            })}

            {showPriceOverlay && priceOverlay && (
              <g pointerEvents="none">
                <polyline
                  points={priceOverlay.polyline}
                  fill="none"
                  stroke={overlayStroke}
                  strokeWidth={1.6}
                  vectorEffect="non-scaling-stroke"
                  strokeLinejoin="round"
                  strokeLinecap="round"
                  opacity={0.95}
                />
                {priceOverlay.activePt && (
                  <ellipse
                    cx={priceOverlay.activePt.x}
                    cy={priceOverlay.activePt.y}
                    rx={0.9}
                    ry={2.3}
                    fill={overlayStroke}
                    stroke={theme === 'light' ? '#FFFFFF' : '#080D14'}
                    strokeWidth={0.5}
                    vectorEffect="non-scaling-stroke"
                  />
                )}
              </g>
            )}
          </svg>
        </div>
      )}

      <input
        id="timeline-slider"
        type="range"
        className="timeline-slider"
        min={minYear}
        max={maxYear}
        step={1}
        value={mode === 'age-map' ? maxYear : selectedYear}
        onChange={(e) => jumpToYear(Number(e.target.value))}
        aria-label="Permit year timeline slider"
      />

      <div className="timeline-axis">
        {axisTicks.map((yr) => (
          <span key={yr}>{yr}</span>
        ))}
      </div>

      <p className="timeline-notice">{t(language, 'timelineNotice')}</p>
    </section>
  );
}
