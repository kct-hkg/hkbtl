import { DATA_BASE_URL } from '../map/camera';
import type { BuildingDetail } from '../types/building';

const utf8Encoder = new TextEncoder();

/**
 * Deterministic 2-hex-digit shard key (00..ff) matching pipeline.export_geojson.detail_shard_key
 * (32-bit FNV-1a hash over UTF-8 bytes).
 */
export function detailShardKey(id: string): string {
  const bytes = utf8Encoder.encode(id);
  let h = 2166136261;
  for (let i = 0; i < bytes.length; i++) {
    h ^= bytes[i];
    h = Math.imul(h, 16777619) >>> 0;
  }
  return (h & 0xff).toString(16).padStart(2, '0');
}

const loadedShards = new Map<string, Record<string, BuildingDetail>>();
const inFlightShards = new Map<string, Promise<Record<string, BuildingDetail>>>();

/**
 * Fetch and cache the ~16 KB gzipped shard containing `id`, deduplicating concurrent requests.
 */
export async function fetchDetailShardForId(id: string): Promise<Record<string, BuildingDetail>> {
  const shard = detailShardKey(id);
  const cached = loadedShards.get(shard);
  if (cached) return cached;

  const existing = inFlightShards.get(shard);
  if (existing) return existing;

  const promise = fetch(`${DATA_BASE_URL}/details/${shard}.json`)
    .then(async (res) => {
      if (!res.ok) {
        throw new Error(`HTTP ${res.status} loading detail shard ${shard}`);
      }
      const data = (await res.json()) as Record<string, BuildingDetail>;
      loadedShards.set(shard, data);
      return data;
    })
    .finally(() => {
      inFlightShards.delete(shard);
    });

  inFlightShards.set(shard, promise);
  return promise;
}
