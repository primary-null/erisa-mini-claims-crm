import type { QueryClient, QueryKey } from "@tanstack/react-query";

export const QUERY_CACHE_STORAGE_KEY = "erisa-query-cache";
export const QUERY_CACHE_MAX_AGE_MS = 5 * 60 * 1000;
export const QUERY_CACHE_DEBOUNCE_MS = 400;

const ALLOWED_QUERY_PREFIXES = new Set<string>([
  "dashboard",
  "claims",
  "import-batches",
]);

export interface PersistedQueryEntry {
  key: unknown;
  data: unknown;
  dataUpdatedAt: number;
}

export interface PersistedQueryCache {
  savedAt: number;
  queries: PersistedQueryEntry[];
}

function isAllowedQueryKey(key: unknown): key is QueryKey {
  return (
    Array.isArray(key) &&
    key.length > 0 &&
    typeof key[0] === "string" &&
    ALLOWED_QUERY_PREFIXES.has(key[0])
  );
}

function persistQueryClient(client: QueryClient): void {
  try {
    if (typeof localStorage === "undefined") {
      return;
    }

    const now = Date.now();
    const queries: PersistedQueryEntry[] = [];

    for (const query of client.getQueryCache().getAll()) {
      if (!isAllowedQueryKey(query.queryKey)) {
        continue;
      }
      if (
        query.state.status !== "success" ||
        query.state.isInvalidated ||
        query.state.data === undefined
      ) {
        continue;
      }

      const { dataUpdatedAt } = query.state;
      if (
        typeof dataUpdatedAt !== "number" ||
        !Number.isFinite(dataUpdatedAt) ||
        dataUpdatedAt <= 0 ||
        now - dataUpdatedAt > QUERY_CACHE_MAX_AGE_MS
      ) {
        continue;
      }

      queries.push({
        key: query.queryKey,
        data: query.state.data,
        dataUpdatedAt,
      });
    }

    const payload: PersistedQueryCache = {
      savedAt: now,
      queries,
    };

    localStorage.setItem(QUERY_CACHE_STORAGE_KEY, JSON.stringify(payload));
  } catch {
    // Swallow QuotaExceededError, SecurityError, or JSON serialization errors.
  }
}

export function hydrateQueryClient(client: QueryClient): void {
  try {
    if (typeof localStorage === "undefined") {
      return;
    }

    const raw = localStorage.getItem(QUERY_CACHE_STORAGE_KEY);
    if (!raw) {
      return;
    }

    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
      return;
    }

    const cache = parsed as Record<string, unknown>;
    if (
      typeof cache.savedAt !== "number" ||
      !Number.isFinite(cache.savedAt) ||
      !Array.isArray(cache.queries)
    ) {
      return;
    }

    const now = Date.now();
    if (now - cache.savedAt > QUERY_CACHE_MAX_AGE_MS) {
      return;
    }

    for (const item of cache.queries) {
      if (typeof item !== "object" || item === null || Array.isArray(item)) {
        continue;
      }

      const entry = item as Record<string, unknown>;
      if (!isAllowedQueryKey(entry.key)) {
        continue;
      }
      if (!("data" in entry) || entry.data === undefined) {
        continue;
      }

      const { dataUpdatedAt } = entry;
      if (
        typeof dataUpdatedAt !== "number" ||
        !Number.isFinite(dataUpdatedAt) ||
        dataUpdatedAt <= 0 ||
        now - dataUpdatedAt > QUERY_CACHE_MAX_AGE_MS
      ) {
        continue;
      }

      client.setQueryData(entry.key, () => entry.data, {
        updatedAt: dataUpdatedAt,
      });
    }
  } catch {
    // Swallow JSON parse errors or storage access failures and start empty.
  }
}

export function subscribeQueryClient(client: QueryClient): () => void {
  let timerId: ReturnType<typeof setTimeout> | null = null;

  const schedulePersist = () => {
    if (timerId !== null) {
      clearTimeout(timerId);
    }
    timerId = setTimeout(() => {
      timerId = null;
      persistQueryClient(client);
    }, QUERY_CACHE_DEBOUNCE_MS);
  };

  const unsubscribeCache = client.getQueryCache().subscribe((event) => {
    if (!isAllowedQueryKey(event.query.queryKey)) {
      return;
    }

    if (event.type === "removed") {
      schedulePersist();
      return;
    }

    if (
      event.type === "added" &&
      event.query.state.status === "success" &&
      event.query.state.data !== undefined
    ) {
      schedulePersist();
      return;
    }

    if (
      event.type === "updated" &&
      (event.action.type === "success" ||
        event.action.type === "setState" ||
        event.action.type === "invalidate" ||
        event.action.type === "error")
    ) {
      schedulePersist();
    }
  });

  return () => {
    if (timerId !== null) {
      clearTimeout(timerId);
      timerId = null;
    }
    unsubscribeCache();
  };
}
