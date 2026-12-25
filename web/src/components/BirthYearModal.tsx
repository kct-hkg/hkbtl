import { useMemo, useState } from 'react';
import { Download, X } from 'lucide-react';
import { useAppStore } from '../stores/appStore';
import type { StatisticsData } from '../types/building';
import { formatNumber, t } from '../utils/dates';

interface BirthYearModalProps {
  statistics: StatisticsData | null;
}

export function BirthYearModal({ statistics }: BirthYearModalProps) {
  const language = useAppStore((s) => s.language);
  const birthModalOpen = useAppStore((s) => s.birthModalOpen);
  const minYear = useAppStore((s) => s.minYear);
  const maxYear = useAppStore((s) => s.maxYear);
  const setBirthModalOpen = useAppStore((s) => s.setBirthModalOpen);
  const setSelectedYear = useAppStore((s) => s.setSelectedYear);
  const setMode = useAppStore((s) => s.setMode);

  const [inputYear, setInputYear] = useState('1992');

  const parsedYear = useMemo(() => {
    const n = Number(inputYear);
    if (!Number.isFinite(n)) return 1992;
    return Math.min(Math.max(Math.round(n), minYear), maxYear);
  }, [inputYear, minYear, maxYear]);

  const summary = useMemo(() => {
    if (!statistics) return null;
    const row = statistics.byYear.find((r) => r.year === parsedYear);
    return {
      cumulative: row?.cumulative ?? 0,
      sameYear: row?.count ?? 0,
      oldest: statistics.minYear,
    };
  }, [statistics, parsedYear]);

  if (!birthModalOpen) return null;

  const downloadShareCard = () => {
    if (!summary) return;
    const canvas = document.createElement('canvas');
    canvas.width = 1080;
    canvas.height = 1350;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const grad = ctx.createLinearGradient(0, 0, 0, 1350);
    grad.addColorStop(0, '#080D14');
    grad.addColorStop(0.55, '#0F1B2B');
    grad.addColorStop(1, '#080D14');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, 1080, 1350);

    // Subtle decorative colour strip across the top representing age bands
    const bandColors = ['#F05252', '#F97316', '#FBBF24', '#FDE047', '#A3E635', '#34D399', '#22D3EE', '#3B82F6', '#A78BFA'];
    const bw = 1080 / bandColors.length;
    bandColors.forEach((c, i) => {
      ctx.fillStyle = c;
      ctx.fillRect(i * bw, 0, bw + 1, 14);
    });

    ctx.textAlign = 'center';
    ctx.fillStyle = '#94A3B8';
    ctx.font = '600 32px Inter, "Noto Sans TC", sans-serif';
    ctx.fillText(
      language === 'zh-HK' ? '香港樓宇時光機' : 'Hong Kong Building Timeline',
      540,
      170
    );

    ctx.fillStyle = '#F1F5F9';
    ctx.font = '700 54px "Noto Sans TC", Inter, sans-serif';
    ctx.fillText(language === 'zh-HK' ? '你出世嗰年，香港係點？' : 'Hong Kong in the Year You Were Born', 540, 290);

    ctx.fillStyle = '#38BDF8';
    ctx.font = '700 220px "JetBrains Mono", monospace';
    ctx.fillText(String(parsedYear), 540, 560);

    ctx.fillStyle = '#FFFFFF';
    ctx.font = '700 92px "JetBrains Mono", monospace';
    ctx.fillText(formatNumber(summary.cumulative), 540, 770);
    ctx.fillStyle = '#94A3B8';
    ctx.font = '500 34px "Noto Sans TC", Inter, sans-serif';
    ctx.fillText(language === 'zh-HK' ? '項現存樓宇紀錄早於或等於此年份' : 'existing records dated on or before this year', 540, 825);

    ctx.fillStyle = '#A3E635';
    ctx.font = '700 84px "JetBrains Mono", monospace';
    ctx.fillText(`+${formatNumber(summary.sameYear)}`, 540, 990);
    ctx.fillStyle = '#94A3B8';
    ctx.font = '500 34px "Noto Sans TC", Inter, sans-serif';
    ctx.fillText(language === 'zh-HK' ? '項紀錄與你同年取得入伙紙' : 'records received occupation permits this year', 540, 1045);

    ctx.fillStyle = '#64748B';
    ctx.font = '400 24px "Noto Sans TC", Inter, sans-serif';
    ctx.fillText(
      language === 'zh-HK'
        ? '資料來源：香港屋宇署現存私人樓宇入伙紙紀錄（不含已拆卸樓宇）'
        : 'Source: HKSAR Buildings Department existing private building records',
      540,
      1250
    );

    const a = document.createElement('a');
    a.href = canvas.toDataURL('image/png');
    a.download = `hk-building-timeline-${parsedYear}.png`;
    a.click();
  };

  return (
    <div className="modal-backdrop" onClick={() => setBirthModalOpen(false)}>
      <div className="modal-card glass-panel" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true">
        <div className="panel-header">
          <div>
            <h2>{t(language, 'birthTitle')}</h2>
            <p className="modal-body" style={{ marginTop: 4 }}>{t(language, 'birthSubtitle')}</p>
          </div>
          <button type="button" className="panel-close" onClick={() => setBirthModalOpen(false)} aria-label={t(language, 'panelClose')}>
            <X size={18} />
          </button>
        </div>

        <div className="birth-input-row">
          <input
            id="birth-year-input"
            type="number"
            className="birth-year-input"
            min={minYear}
            max={maxYear}
            value={inputYear}
            onChange={(e) => setInputYear(e.target.value)}
          />
          <button
            type="button"
            className="action-btn primary"
            style={{ height: 50, flex: 1, fontSize: 14 }}
            onClick={() => {
              setSelectedYear(parsedYear);
              setMode('timeline');
              setBirthModalOpen(false);
            }}
          >
            {t(language, 'birthGo')}
          </button>
        </div>

        {summary && (
          <>
            <div style={{ fontSize: 12.5, color: 'var(--text-secondary)' }}>
              {t(language, 'birthSummaryPrefix')} <strong className="mono" style={{ color: 'var(--text-primary)' }}>{parsedYear}</strong>
            </div>

            <div className="birth-summary-grid">
              <div className="birth-stat-box">
                <div className="birth-stat-num">{formatNumber(summary.cumulative)}</div>
                <div className="stat-label" style={{ marginTop: 4 }}>{t(language, 'birthCumulative')}</div>
              </div>
              <div className="birth-stat-box">
                <div className="birth-stat-num" style={{ color: '#A3E635' }}>+{formatNumber(summary.sameYear)}</div>
                <div className="stat-label" style={{ marginTop: 4 }}>{t(language, 'birthSameYear')}</div>
              </div>
            </div>

            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <button
                type="button"
                className="action-btn primary"
                style={{ flex: 1 }}
                onClick={() => {
                  setSelectedYear(parsedYear);
                  setMode('single-year');
                  setBirthModalOpen(false);
                }}
              >
                {t(language, 'birthExploreSame')}
              </button>
              <button type="button" className="action-btn" style={{ flex: 1 }} onClick={downloadShareCard}>
                <Download size={14} />
                {t(language, 'birthDownloadCard')}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
