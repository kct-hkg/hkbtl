import {
  AGE_PALETTE,
  getHighlightColor,
  getSelectedColor,
  getSelectedStrokeColor,
  getUnknownColor,
} from '../map/palette';
import { useAppStore } from '../stores/appStore';
import { t } from '../utils/dates';

export function Legend() {
  const language = useAppStore((s) => s.language);
  const theme = useAppStore((s) => s.theme);
  const basemap = useAppStore((s) => s.basemap);
  const mode = useAppStore((s) => s.mode);
  const selectedYear = useAppStore((s) => s.selectedYear);
  const selectedDecade = useAppStore((s) => s.selectedDecade);
  const selectedBuildingId = useAppStore((s) => s.selectedBuildingId);
  const selectedFootprintFallback = useAppStore((s) => s.selectedFootprintFallback);
  const colorblindPalette = useAppStore((s) => s.colorblindPalette);
  const toggleDecade = useAppStore((s) => s.toggleDecade);
  const toggleColorblindPalette = useAppStore((s) => s.toggleColorblindPalette);
  const clearFilters = useAppStore((s) => s.clearFilters);

  const mapPaletteTheme = basemap === 'satellite' ? 'dark' : theme;
  const accentRing = mapPaletteTheme === 'light' ? '#0284C7' : '#38BDF8';
  const hasSelection = Boolean(selectedBuildingId || selectedFootprintFallback);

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
        {mode === 'timeline' && (
          <div className="legend-item" style={{ cursor: 'default' }}>
            <span
              className="legend-swatch"
              style={{
                borderRadius: '50%',
                backgroundColor: getHighlightColor(mapPaletteTheme),
                boxShadow: `0 0 0 1.5px ${accentRing}`,
              }}
            />
            <span>
              {language === 'zh-HK'
                ? `${selectedYear} 年落成`
                : `${t(language, 'legendBuiltInYear')} ${selectedYear}`}
            </span>
          </div>
        )}
        {hasSelection && (
          <div className="legend-item" style={{ cursor: 'default' }}>
            <span
              className="legend-swatch"
              style={{
                borderRadius: '50%',
                backgroundColor: getSelectedColor(mapPaletteTheme),
                boxShadow: `0 0 0 1.5px ${getSelectedStrokeColor()}, 0 0 0 2.5px rgba(15, 23, 42, 0.2)`,
              }}
            />
            <span>{t(language, 'legendSelectedBuilding')}</span>
          </div>
        )}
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
