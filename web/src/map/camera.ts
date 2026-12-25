import type { StyleSpecification } from 'maplibre-gl';
import type { BasemapMode, Theme } from '../types/building';

export const INITIAL_CAMERA = {
  center: [114.1655, 22.2865] as [number, number],
  zoom: 13.8,
  pitch: 52,
  bearing: -20,
  minZoom: 9.5,
  maxZoom: 19.5,
  maxPitch: 75,
};

export const HK_MAX_BOUNDS: [[number, number], [number, number]] = [
  [113.75, 22.10],
  [114.52, 22.62],
];

export const BASEMAP_DARK_STYLE_URL =
  import.meta.env.VITE_BASEMAP_STYLE_URL ||
  'https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json';

export const BASEMAP_LIGHT_STYLE_URL =
  import.meta.env.VITE_BASEMAP_LIGHT_STYLE_URL ||
  'https://basemaps.cartocdn.com/gl/positron-gl-style/style.json';

export const BASEMAP_STYLE_URL = BASEMAP_DARK_STYLE_URL;

export function getBasemapStyleUrl(theme: Theme): string {
  return theme === 'light' ? BASEMAP_LIGHT_STYLE_URL : BASEMAP_DARK_STYLE_URL;
}

export function buildSatelliteStyle(): StyleSpecification {
  return {
    version: 8,
    sources: {
      'esri-world-imagery': {
        type: 'raster',
        tiles: [
          'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
        ],
        tileSize: 256,
        maxzoom: 19,
        attribution: 'Imagery © Esri, Maxar, Earthstar Geographics',
      },
      'esri-world-transportation': {
        type: 'raster',
        tiles: [
          'https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}',
        ],
        tileSize: 256,
        maxzoom: 19,
      },
      'esri-world-places': {
        type: 'raster',
        tiles: [
          'https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}',
        ],
        tileSize: 256,
        maxzoom: 19,
      },
    },
    layers: [
      {
        id: 'satellite-imagery',
        type: 'raster',
        source: 'esri-world-imagery',
        paint: {
          'raster-saturation': -0.08,
          'raster-brightness-max': 0.94,
        },
      },
      {
        id: 'satellite-roads',
        type: 'raster',
        source: 'esri-world-transportation',
        paint: {
          'raster-opacity': 0.82,
        },
      },
      {
        id: 'satellite-places',
        type: 'raster',
        source: 'esri-world-places',
        paint: {
          'raster-opacity': 0.9,
        },
      },
    ],
  };
}

export function getMapStyle(theme: Theme, basemap: BasemapMode): string | StyleSpecification {
  return basemap === 'satellite' ? buildSatelliteStyle() : getBasemapStyleUrl(theme);
}

export const DATA_BASE_URL = import.meta.env.VITE_DATA_BASE_URL || '/data';
