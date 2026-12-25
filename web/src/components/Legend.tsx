import { AGE_PALETTE, getUnknownColor } from '../map/palette';
import { useAppStore } from '../stores/appStore';
import { t } from '../utils/dates';

export function Legend() {
  const language = useAppStore((s) => s.language);
  const theme = useAppStore((s) => s.theme);
  const selectedDecade = useAppStore((s) => s.selectedDecade);
  const colorblindPalette = useAppStore((s) => s.colorblindPalette);
  const toggleDecade = useAppStore((s) => s.toggleDecade);
  const toggleColorblindPalette = useAppStore((s) => s.toggleColorblindPalette);
  const clearFilters = useAppStore((s) => s.clearFilters);

  return (
    <aside className="legend-card glass-panel" aria-label={t(language, 'legendTitle')}>
      <div className="legend-header">
        <span className="legend-title">{t(language, 'legendTitle')}</span>
        {selectedDecade && (
          <button type="button" className="mini-link" onClick={clearFilters}>
            {t(language, 'clearFilter')}
          </button>
        )}
      </div>

      <div className="legend-list">
        {AGE_PALETTE.map((entry) => {
          const isActive = selectedDecade === entry.decade;
          const isDimmed = selectedDecade !== null && !isActive;
          return (
            <button
              key={entry.decade}
              type="button"
              className={`legend-item${isActive ? ' active' : ''}${isDimmed ? ' dimmed' : ''}`}
              onClick={() => toggleDecade(entry.decade)}
            >
              <span
                className="legend-swatch"
                style={{ backgroundColor: colorblindPalette ? entry.colorblind : entry.standard }}
              />
              <span>{language === 'zh-HK' ? entry.labelZh : entry.labelEn}</span>
            </button>
          );
        })}
        <div className="legend-item" style={{ cursor: 'default', opacity: 0.75 }}>
          <span className="legend-swatch" style={{ backgroundColor: getUnknownColor(theme) }} />
          <span>{t(language, 'legendUnknown')}</span>
        </div>
      </div>

      <div className="legend-footer">
        <label style={{ display: 'flex', alignItems: 'center', gap: 5, cursor: 'pointer' }}>
          <input
            type="checkbox"
            checked={colorblindPalette}
            onChange={toggleColorblindPalette}
            style={{ accentColor: 'var(--accent)', cursor: 'pointer' }}
          />
          <span>{t(language, 'colorblindPalette')}</span>
        </label>
      </div>
    </aside>
  );
}
