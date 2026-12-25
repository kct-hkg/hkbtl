import { useEffect } from 'react';
import { useAppStore } from '../stores/appStore';

/** Drives smooth year progression during Time Machine playback and handles keyboard shortcuts. */
export function useTimeline(): void {
  const isPlaying = useAppStore((s) => s.isPlaying);
  const playbackSpeed = useAppStore((s) => s.playbackSpeed);
  const selectedYear = useAppStore((s) => s.selectedYear);
  const maxYear = useAppStore((s) => s.maxYear);
  const setSelectedYear = useAppStore((s) => s.setSelectedYear);
  const setIsPlaying = useAppStore((s) => s.setIsPlaying);
  const togglePlay = useAppStore((s) => s.togglePlay);
  const stepYear = useAppStore((s) => s.stepYear);

  useEffect(() => {
    if (!isPlaying) return;
    if (selectedYear >= maxYear) {
      setIsPlaying(false);
      return;
    }
    const intervalMs = Math.max(80, Math.round(1000 / playbackSpeed));
    const timer = window.setTimeout(() => {
      setSelectedYear(selectedYear + 1);
    }, intervalMs);
    return () => window.clearTimeout(timer);
  }, [isPlaying, playbackSpeed, selectedYear, maxYear, setSelectedYear, setIsPlaying]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.tagName === 'SELECT')) {
        return;
      }
      if (e.code === 'Space') {
        e.preventDefault();
        togglePlay();
      } else if (e.code === 'ArrowLeft') {
        e.preventDefault();
        stepYear(-1);
      } else if (e.code === 'ArrowRight') {
        e.preventDefault();
        stepYear(1);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [togglePlay, stepYear]);
}
