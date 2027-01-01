import { useEffect, useMemo, useRef, useState } from 'react';
import { CalendarHeart, Info, Languages, Moon, Search, Sun, X } from 'lucide-react';
import { useAppStore } from '../stores/appStore';
import type { DistrictStat, SearchIndexItem, ViewMode } from '../types/building';
import { t } from '../utils/dates';
import { searchBuildings } from '../utils/search';
import { getYearColor } from '../map/palette';

interface TopBarProps {
  searchIndex: SearchIndexItem[] | null;
  searchLoading: boolean;
  onEnsureSearchIndex: () => void;
  districts: DistrictStat[];
}

export function TopBar({ searchIndex, searchLoading, onEnsureSearchIndex, districts }: TopBarProps) {
  const language = useAppStore((s) => s.language);
  const theme = useAppStore((s) => s.theme);
  const mode = useAppStore((s) => s.mode);
  const selectedDistrict = useAppStore((s) => s.selectedDistrict);
  const colorblindPalette = useAppStore((s) => s.colorblindPalette);
  const setLanguage = useAppStore((s) => s.setLanguage);
  const toggleTheme = useAppStore((s) => s.toggleTheme);
  const setMode = useAppStore((s) => s.setMode);
  const setSelectedDistrict = useAppStore((s) => s.setSelectedDistrict);
  const setAboutOpen = useAppStore((s) => s.setAboutOpen);
  const setBirthModalOpen = useAppStore((s) => s.setBirthModalOpen);
  const selectBuilding = useAppStore((s) => s.selectBuilding);
  const requestFlyTo = useAppStore((s) => s.requestFlyTo);

  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(false);
  const [activeIdx, setActiveIdx] = useState(0);
  const wrapRef = useRef<HTMLDivElement | null>(null);

  const results = useMemo(() => {
    if (!searchIndex || !query.trim()) return [];
    return searchBuildings(searchIndex, query, 10);
  }, [searchIndex, query]);

  useEffect(() => {
    setActiveIdx(0);
  }, [query]);

  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', onDocClick);
    return () => document.removeEventListener('mousedown', onDocClick);
  }, []);

  const handlePick = (item: SearchIndexItem) => {
    selectBuilding(item.i, null);
    requestFlyTo(item.ln, item.la, 16.4);
    setOpen(false);
    setQuery(language === 'zh-HK' ? (item.nt || item.ac || item.ne || item.ae || '') : (item.ne || item.ae || item.nt || item.ac || ''));
  };

  const handleDistrictChange = (val: string) => {
    const next = val || null;
    setSelectedDistrict(next);
    if (next) {
      const dist = districts.find((d) => d.districtEn === next);
      if (dist) requestFlyTo(dist.centerLng, dist.centerLat, 13.6);
    }
  };

  const modes: Array<{ id: ViewMode; label: string }> = [
    { id: 'age-map', label: t(language, 'modeAgeMap') },
    { id: 'timeline', label: t(language, 'modeTimeline') },
    { id: 'single-year', label: t(language, 'modeSingleYear') },
  ];

  return (
    <header className="top-bar">
      <div className="brand-chip glass-panel">
        <img
          src="/icon-192.png"
          alt=""
          aria-hidden="true"
          width={28}
          height={28}
          className="brand-icon"
        />
        {language === 'en' ? (
          <h1 className="brand-title brand-title-stacked">
            <span>{t(language, 'appTitleLine1')}</span>
            <span>{t(language, 'appTitleLine2')}</span>
            <span>{t(language, 'appTitleLine3')}</span>
          </h1>
        ) : (
          <h1 className="brand-title brand-title-zh">{t(language, 'appTitle')}</h1>
        )}
      </div>

      <div className="top-center">
        <div className="search-wrap" ref={wrapRef}>
          <div className="search-box glass-panel">
            <Search size={14} color="var(--text-muted)" />
            <input
              id="building-search-input"
              type="text"
              className="search-input"
              value={query}
              placeholder={t(language, 'searchPlaceholder')}
              onFocus={() => {
                onEnsureSearchIndex();
                setOpen(true);
              }}
              onChange={(e) => {
                onEnsureSearchIndex();
                setQuery(e.target.value);
                setOpen(true);
              }}
              onKeyDown={(e) => {
                if (!open || results.length === 0) return;
                if (e.key === 'ArrowDown') {
                  e.preventDefault();
                  setActiveIdx((i) => Math.min(i + 1, results.length - 1));
                } else if (e.key === 'ArrowUp') {
                  e.preventDefault();
                  setActiveIdx((i) => Math.max(i - 1, 0));
                } else if (e.key === 'Enter') {
                  e.preventDefault();
                  handlePick(results[activeIdx].item);
                } else if (e.key === 'Escape') {
                  setOpen(false);
                }
              }}
              aria-label={t(language, 'searchPlaceholder')}
            />
            {query && (
              <button
                type="button"
                aria-label="Clear search"
                onClick={() => {
                  setQuery('');
                  setOpen(false);
                }}
              >
                <X size={13} color="var(--text-muted)" />
              </button>
            )}
          </div>

          {open && query.trim().length > 0 && (
            <div className="search-dropdown glass-panel" role="listbox">
              {!searchIndex && searchLoading ? (
                <div style={{ padding: '10px 12px', fontSize: 12, color: 'var(--text-muted)' }}>
                  {t(language, 'loadingSearchIndex')}
                </div>
              ) : results.length === 0 ? (
                <div style={{ padding: '10px 12px', fontSize: 12, color: 'var(--text-muted)' }}>
                  {t(language, 'searchNoResults')}
                </div>
              ) : (
                results.map(({ item, matchedFormerName }, idx) => {
                  const title =
                    language === 'zh-HK'
                      ? item.nt || item.ac || item.ne || item.ae || item.i
                      : item.ne || item.ae || item.nt || item.ac || item.i;
                  const baseSub =
                    language === 'zh-HK'
                      ? `${item.dc ?? ''}${item.ac && item.nt ? ` · ${item.ac}` : ''}`
                      : `${item.de ?? ''}${item.ae && item.ne ? ` · ${item.ae}` : ''}`;
                  const sub =
                    matchedFormerName && item.fn
                      ? `${t(language, 'formerlyPrefix')}${item.fn}`
                      : baseSub;
                  return (
                    <button
                      key={item.i}
                      type="button"
                      className={`search-item${idx === activeIdx ? ' active' : ''}`}
                      onClick={() => handlePick(item)}
                      role="option"
                      aria-selected={idx === activeIdx}
                    >
                      <div style={{ minWidth: 0 }}>
                        <div className="search-item-title">{title}</div>
                        <div className="search-item-sub">{sub}</div>
                      </div>
                      <span
                        className="search-item-year"
                        style={{ color: getYearColor(item.y, colorblindPalette) }}
                      >
                        {item.y ?? '—'}
                      </span>
                    </button>
                  );
                })
              )}
            </div>
          )}
        </div>

        <select
          id="district-selector"
          className="district-select glass-panel"
          value={selectedDistrict ?? ''}
          onChange={(e) => handleDistrictChange(e.target.value)}
          aria-label={t(language, 'districtLabel')}
        >
          <option value="">{t(language, 'allDistricts')}</option>
          {districts.map((d) => (
            <option key={d.districtEn} value={d.districtEn}>
              {language === 'zh-HK' ? d.districtZh : d.districtEn}
            </option>
          ))}
        </select>

        <nav className="mode-switch glass-panel" aria-label="Visualization mode">
          {modes.map((m) => (
            <button
              key={m.id}
              id={`mode-btn-${m.id}`}
              type="button"
              className={`mode-btn${mode === m.id ? ' active' : ''}`}
              onClick={() => setMode(m.id)}
            >
              {m.label}
            </button>
          ))}
        </nav>
      </div>

      <div className="top-right">
        <button
          id="birth-year-btn"
          type="button"
          className="icon-btn glass-panel accent-outline"
          onClick={() => setBirthModalOpen(true)}
          title={t(language, 'birthTitle')}
        >
          <CalendarHeart size={14} />
          <span className="hide-mobile">{t(language, 'birthYearBtn')}</span>
        </button>

        <button
          id="theme-toggle-btn"
          type="button"
          className="icon-btn glass-panel"
          onClick={toggleTheme}
          title={t(language, theme === 'dark' ? 'switchToLight' : 'switchToDark')}
          aria-label={t(language, theme === 'dark' ? 'switchToLight' : 'switchToDark')}
        >
          {theme === 'dark' ? <Sun size={14} /> : <Moon size={14} />}
        </button>

        <button
          id="language-toggle-btn"
          type="button"
          className="icon-btn glass-panel"
          onClick={() => setLanguage(language === 'zh-HK' ? 'en' : 'zh-HK')}
          aria-label="Toggle language"
        >
          <Languages size={14} />
          <span className="mono">{language === 'zh-HK' ? 'EN' : '繁'}</span>
        </button>

        <button
          id="about-btn"
          type="button"
          className="icon-btn glass-panel"
          onClick={() => setAboutOpen(true)}
          aria-label={t(language, 'about')}
          title={t(language, 'about')}
        >
          <Info size={15} />
        </button>
      </div>
    </header>
  );
}
