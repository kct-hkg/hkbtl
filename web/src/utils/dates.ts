import en from '../locales/en.json';
import zhHK from '../locales/zh-HK.json';
import type { Language } from '../types/building';

export type LocaleKey = keyof typeof en;

const DICTS: Record<Language, Record<string, string>> = {
  'zh-HK': zhHK,
  en,
};

export function t(lang: Language, key: LocaleKey): string {
  return DICTS[lang]?.[key] ?? DICTS.en[key] ?? key;
}

export function approximateBuildingAge(
  permitYear: number | null,
  referenceYear: number
): number | null {
  if (permitYear === null || !Number.isFinite(permitYear)) return null;
  if (permitYear > referenceYear) return null;
  return referenceYear - permitYear;
}

export function formatNumber(n: number): string {
  return n.toLocaleString('en-US');
}

export function formatAgeText(
  permitYear: number | null,
  referenceYear: number,
  lang: Language
): string {
  const age = approximateBuildingAge(permitYear, referenceYear);
  if (age === null) return '—';
  if (lang === 'zh-HK') return `約 ${age} 年樓齡`;
  return `~${age} yrs`;
}
