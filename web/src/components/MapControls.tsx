import { Camera, Compass, Minus, Plus, Satellite, Share2 } from 'lucide-react';
import type { Map as MapLibreMap } from 'maplibre-gl';
import { INITIAL_CAMERA } from '../map/camera';
import { useAppStore } from '../stores/appStore';
import { t } from '../utils/dates';

interface MapControlsProps {
  mapInstance: MapLibreMap | null;
  onCopyLink: () => void;
  onExportPng: () => void;
}

export function MapControls({ mapInstance, onCopyLink, onExportPng }: MapControlsProps) {
  const language = useAppStore((s) => s.language);
  const view3D = useAppStore((s) => s.view3D);
  const basemap = useAppStore((s) => s.basemap);
  const toggleView3D = useAppStore((s) => s.toggleView3D);
  const toggleBasemap = useAppStore((s) => s.toggleBasemap);

  return (
    <div className="map-controls" aria-label="Map controls">
      <div className="ctrl-group glass-panel">
        <button
          id="ctrl-zoom-in"
          type="button"
          className="ctrl-btn"
          title={t(language, 'zoomIn')}
          aria-label={t(language, 'zoomIn')}
          onClick={() => mapInstance?.zoomIn({ duration: 250 })}
        >
          <Plus size={16} />
        </button>
        <button
          id="ctrl-zoom-out"
          type="button"
          className="ctrl-btn"
          title={t(language, 'zoomOut')}
          aria-label={t(language, 'zoomOut')}
          onClick={() => mapInstance?.zoomOut({ duration: 250 })}
        >
          <Minus size={16} />
        </button>
        <button
          id="ctrl-reset-view"
          type="button"
          className="ctrl-btn"
          title={t(language, 'resetView')}
          aria-label={t(language, 'resetView')}
          onClick={() =>
            mapInstance?.flyTo({
              center: INITIAL_CAMERA.center,
              zoom: INITIAL_CAMERA.zoom,
              pitch: view3D ? INITIAL_CAMERA.pitch : 0,
              bearing: INITIAL_CAMERA.bearing,
              duration: 750,
            })
          }
        >
          <Compass size={16} />
        </button>
        <button
          id="ctrl-toggle-3d"
          type="button"
          className={`ctrl-btn mono${view3D ? ' active' : ''}`}
          title={view3D ? t(language, 'view2D') : t(language, 'view3D')}
          aria-label={view3D ? t(language, 'view2D') : t(language, 'view3D')}
          onClick={toggleView3D}
        >
          {view3D ? '3D' : '2D'}
        </button>
        <button
          id="ctrl-toggle-satellite"
          type="button"
          className={`ctrl-btn${basemap === 'satellite' ? ' active' : ''}`}
          title={basemap === 'satellite' ? t(language, 'switchToMap') : t(language, 'switchToSatellite')}
          aria-label={basemap === 'satellite' ? t(language, 'switchToMap') : t(language, 'switchToSatellite')}
          aria-pressed={basemap === 'satellite'}
          onClick={toggleBasemap}
        >
          <Satellite size={16} />
        </button>
      </div>

      <div className="ctrl-group glass-panel">
        <button
          id="ctrl-share-link"
          type="button"
          className="ctrl-btn"
          title={t(language, 'copyLink')}
          aria-label={t(language, 'copyLink')}
          onClick={onCopyLink}
        >
          <Share2 size={15} />
        </button>
        <button
          id="ctrl-export-png"
          type="button"
          className="ctrl-btn"
          title={t(language, 'exportPng')}
          aria-label={t(language, 'exportPng')}
          onClick={onExportPng}
        >
          <Camera size={15} />
        </button>
      </div>
    </div>
  );
}
