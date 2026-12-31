import { X } from 'lucide-react';
import { useAppStore } from '../stores/appStore';
import type { MarketStatsData, MetadataInfo, StatisticsData } from '../types/building';
import { formatNumber, t } from '../utils/dates';

interface AboutModalProps {
  statistics: StatisticsData | null;
  metadata: MetadataInfo | null;
  marketStats: MarketStatsData | null;
}

export function AboutModal({ statistics, metadata, marketStats }: AboutModalProps) {
  const language = useAppStore((s) => s.language);
  const aboutOpen = useAppStore((s) => s.aboutOpen);
  const setAboutOpen = useAppStore((s) => s.setAboutOpen);

  if (!aboutOpen) return null;

  return (
    <div className="modal-backdrop" onClick={() => setAboutOpen(false)}>
      <div className="modal-card glass-panel" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true">
        <div className="panel-header">
          <h2>{t(language, 'aboutTitle')}</h2>
          <button type="button" className="panel-close" onClick={() => setAboutOpen(false)} aria-label={t(language, 'panelClose')}>
            <X size={18} />
          </button>
        </div>

        <div>
          <div className="modal-section-title">{t(language, 'aboutControlsTitle')}</div>
          <div className="detail-list" style={{ borderTop: 'none', paddingTop: 4 }}>
            <div className="detail-row">
              <span className="detail-key">{t(language, 'aboutControlPanLabel')}</span>
              <span className="detail-val">{t(language, 'aboutControlPanVal')}</span>
            </div>
            <div className="detail-row">
              <span className="detail-key">{t(language, 'aboutControlTiltLabel')}</span>
              <span className="detail-val">{t(language, 'aboutControlTiltVal')}</span>
            </div>
            <div className="detail-row">
              <span className="detail-key">{t(language, 'aboutControlRotateLabel')}</span>
              <span className="detail-val">{t(language, 'aboutControlRotateVal')}</span>
            </div>
            <div className="detail-row">
              <span className="detail-key">{t(language, 'aboutControlKeysLabel')}</span>
              <span className="detail-val">{t(language, 'aboutControlKeysVal')}</span>
            </div>
          </div>
        </div>

        <div>
          <div className="modal-section-title">{t(language, 'aboutDisclaimerTitle')}</div>
          <p className="modal-body">{t(language, 'aboutDisclaimerBody')}</p>
        </div>

        {statistics && (
          <div>
            <div className="modal-section-title">{t(language, 'aboutDataTitle')}</div>
            <div className="detail-list" style={{ borderTop: 'none', paddingTop: 4 }}>
              <div className="detail-row">
                <span className="detail-key">{t(language, 'totalRecordsLabel')}</span>
                <span className="detail-val mono">
                  {formatNumber(statistics.totalRecords)} ({formatNumber(statistics.datedRecords)} dated · {formatNumber(statistics.undatedRecords)} unknown)
                </span>
              </div>
              <div className="detail-row">
                <span className="detail-key">{t(language, 'permitYearLabel')}</span>
                <span className="detail-val mono">{statistics.minYear} – {statistics.maxYear}</span>
              </div>
              {statistics.coverage3D && (
                <>
                  <div className="detail-row">
                    <span className="detail-key">{t(language, 'aboutCoverage3D')}</span>
                    <span className="detail-val mono">{formatNumber(statistics.coverage3D.polygonCount)} polygons</span>
                  </div>
                  <div className="detail-row">
                    <span className="detail-key">{t(language, 'aboutWithHeight')}</span>
                    <span className="detail-val mono">{formatNumber(statistics.coverage3D.withHeight)}</span>
                  </div>
                </>
              )}
              {statistics.matchingSummary && (
                <div className="detail-row">
                  <span className="detail-key">{t(language, 'aboutMatchedRate')}</span>
                  <span className="detail-val mono">
                    {statistics.matchingSummary.matchRateInBboxPct}% ({formatNumber(statistics.matchingSummary.matchedAgeRecordsInBbox)} / {formatNumber(statistics.matchingSummary.ageRecordsInBbox)})
                  </span>
                </div>
              )}
              {metadata?.sources.buildingsDepartment.downloadedAt && (
                <div className="detail-row">
                  <span className="detail-key">BD snapshot</span>
                  <span className="detail-val mono">{metadata.sources.buildingsDepartment.downloadedAt.slice(0, 10)}</span>
                </div>
              )}
              {metadata?.sources.rvd && metadata.sources.rvd.recordCount > 0 && (
                <div className="detail-row">
                  <span className="detail-key">{t(language, 'aboutRvdCoverage')}</span>
                  <span className="detail-val mono">
                    {formatNumber(metadata.sources.rvd.recordCount)}
                    {metadata.sources.rvd.archiveYears.length > 0
                      ? ` (${metadata.sources.rvd.archiveYears[0]}–${metadata.sources.rvd.archiveYears[metadata.sources.rvd.archiveYears.length - 1]})`
                      : ''}
                  </span>
                </div>
              )}
              {marketStats && (
                <div className="detail-row">
                  <span className="detail-key">{t(language, 'aboutMarketCoverage')}</span>
                  <span className="detail-val mono">
                    RVD 1979–{marketStats.latestMonth} · LR {marketStats.latestLrMonth ?? '—'} · HA TPS ({marketStats.tpsEstates.length})
                  </span>
                </div>
              )}
              <div className="detail-row">
                <span className="detail-key">{t(language, 'aboutDirectoryLabel')}</span>
                <span className="detail-val">
                  <a
                    href="/directory.html"
                    style={{ color: 'var(--accent)', textDecoration: 'none', fontWeight: 500 }}
                  >
                    {t(language, 'aboutDirectoryLink')}
                  </a>
                </span>
              </div>
            </div>
          </div>
        )}

        <div className="source-note" style={{ borderTop: '1px solid var(--border-subtle)', paddingTop: 10 }}>
          {t(language, 'aboutLicense')}
        </div>
      </div>
    </div>
  );
}
