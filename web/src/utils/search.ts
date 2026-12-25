import type { SearchIndexItem } from '../types/building';

/** Normalize full-width ASCII characters, case, whitespace, and punctuation for bilingual search. */
export function normalizeQuery(input: string): string {
  return input
    .normalize('NFKC')
    .toLowerCase()
    .replace(/[\s,.\-_/()（）「」『』·]+/g, ' ')
    .trim();
}

export interface SearchResult {
  item: SearchIndexItem;
  score: number;
  matchedFormerName?: boolean;
}

/** Rank local building search matches across TC/EN current & former names, addresses, districts, permit nos, and IDs. */
export function searchBuildings(
  items: SearchIndexItem[],
  rawQuery: string,
  limit = 12
): SearchResult[] {
  const q = normalizeQuery(rawQuery);
  if (!q) return [];
  const compactQ = q.replace(/\s+/g, '');

  const results: SearchResult[] = [];

  for (const item of items) {
    let best = 0;
    let bestIsFormer = false;
    const fields: Array<[string | null | undefined, number, boolean]> = [
      [item.nt, 120, false],
      [item.ne, 115, false],
      [item.ac, 90, false],
      [item.ae, 85, false],
      [item.p, 95, false],
      [item.i, 100, false],
      [item.fn, 78, true],
      [item.dc, 40, false],
      [item.de, 38, false],
    ];

    for (const [val, weight, isFormer] of fields) {
      if (!val) continue;
      const nv = normalizeQuery(val);
      let s = 0;
      if (nv === q) {
        s = weight + 60;
      } else if (nv.startsWith(q)) {
        s = weight + 30;
      } else if (nv.includes(q)) {
        s = weight;
      } else if (compactQ.length >= 2 && nv.replace(/\s+/g, '').includes(compactQ)) {
        s = weight - 10;
      }
      if (s > best) {
        best = s;
        bestIsFormer = isFormer;
      }
    }

    if (best > 0) {
      // Slight tie-breaker favoring named buildings with known permit years
      const bonus = (item.nt || item.ne ? 4 : 0) + (item.y ? 2 : 0);
      results.push({ item, score: best + bonus, matchedFormerName: bestIsFormer });
    }
  }

  results.sort((a, b) => b.score - a.score);
  return results.slice(0, limit);
}
