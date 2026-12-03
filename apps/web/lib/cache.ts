interface CacheEntry<T> {
  value: T;
  expiresAt: number;
}

const globalCache = globalThis as unknown as {
  __eventLedgerReadCache?: Map<string, CacheEntry<unknown>>;
  __eventLedgerInflight?: Map<string, Promise<unknown>>;
};

function getStore(): Map<string, CacheEntry<unknown>> {
  if (!globalCache.__eventLedgerReadCache) {
    globalCache.__eventLedgerReadCache = new Map();
  }
  return globalCache.__eventLedgerReadCache;
}

function getInflight(): Map<string, Promise<unknown>> {
  if (!globalCache.__eventLedgerInflight) {
    globalCache.__eventLedgerInflight = new Map();
  }
  return globalCache.__eventLedgerInflight;
}

/**
 * 进程内只读短 TTL 缓存（含并发请求合并），让路由切换达到毫秒级响应。
 * 任何写操作成功后通过 invalidateAllReadCache() 即时清空，确保强一致。
 */
export async function cachedQuery<T>(
  key: string,
  ttlMs: number,
  loader: () => Promise<T>
): Promise<T> {
  const store = getStore();
  const hit = store.get(key);
  if (hit && hit.expiresAt > Date.now()) {
    return hit.value as T;
  }

  const inflight = getInflight();
  const pending = inflight.get(key);
  if (pending) {
    return pending as Promise<T>;
  }

  const promise = loader()
    .then((val) => {
      store.set(key, { value: val, expiresAt: Date.now() + ttlMs });
      return val;
    })
    .finally(() => {
      inflight.delete(key);
    });

  inflight.set(key, promise);
  return promise;
}

export function invalidateAllReadCache(): void {
  getStore().clear();
}

export function invalidateCacheByPrefix(prefix: string): void {
  const store = getStore();
  for (const key of Array.from(store.keys())) {
    if (key.startsWith(prefix)) {
      store.delete(key);
    }
  }
}
