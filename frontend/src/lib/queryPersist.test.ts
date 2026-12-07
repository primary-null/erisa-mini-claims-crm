import { createElement } from "react";
import { QueryClient } from "@tanstack/react-query";
import { cleanup, render, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  QUERY_CACHE_DEBOUNCE_MS,
  QUERY_CACHE_MAX_AGE_MS,
  QUERY_CACHE_STORAGE_KEY,
  hydrateQueryClient,
  subscribeQueryClient,
  type PersistedQueryCache,
} from "./queryPersist";

describe("queryPersist", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("persists only allowlisted query prefixes under erisa-query-cache and excludes PHI/disallowed keys", () => {
    vi.useFakeTimers();
    const now = 1_765_000_000_000;
    vi.setSystemTime(now);

    const client = new QueryClient();
    const unsubscribe = subscribeQueryClient(client);

    // Allowed prefixes: dashboard, claims, import-batches
    client.setQueryData(["dashboard", ""], { recovered_cents: 10478269 });
    client.setQueryData(["claims", "today", 1], { items: [{ id: 10 }], total: 1 });
    client.setQueryData(["import-batches"], [{ batch_id: "b1" }]);

    // Disallowed prefixes (PHI / sensitive / non-allowlisted)
    client.setQueryData(["claim", 10], {
      id: 10,
      patient_ref: "PAT-PHI-SECRET-999",
    });
    client.setQueryData(["auth"], { email: "k.nguyen@erisarecovery.com" });
    client.setQueryData(["activities", 10], [{ note: "Called payer" }]);
    client.setQueryData(["comms", 10], [{ channel: "call" }]);
    client.setQueryData(["ai-summary", 10], { narrative: "Summary text" });
    client.setQueryData(["claims-overview"], { count: 5 });

    // Not written before 400ms debounce expires
    vi.advanceTimersByTime(QUERY_CACHE_DEBOUNCE_MS - 1);
    expect(localStorage.getItem(QUERY_CACHE_STORAGE_KEY)).toBeNull();

    vi.advanceTimersByTime(1);
    const raw = localStorage.getItem(QUERY_CACHE_STORAGE_KEY);
    expect(raw).not.toBeNull();
    expect(raw).not.toContain("PAT-PHI-SECRET-999");
    expect(raw).not.toContain("patient_ref");

    const parsed = JSON.parse(raw!) as PersistedQueryCache;
    expect(parsed.savedAt).toBe(now + QUERY_CACHE_DEBOUNCE_MS);
    expect(Array.isArray(parsed.queries)).toBe(true);
    expect(parsed.queries).toHaveLength(3);

    const persistedKeys = parsed.queries.map((q) => q.key);
    expect(persistedKeys).toEqual([
      ["dashboard", ""],
      ["claims", "today", 1],
      ["import-batches"],
    ]);

    for (const entry of parsed.queries) {
      expect(typeof entry.dataUpdatedAt).toBe("number");
      expect(entry.dataUpdatedAt).toBe(now);
    }

    unsubscribe();
  });

  it("debounces rapid updates into a single localStorage write and cancels on unsubscribe", () => {
    vi.useFakeTimers();
    const setItemSpy = vi.spyOn(Storage.prototype, "setItem");

    const client = new QueryClient();
    const unsubscribe = subscribeQueryClient(client);

    client.setQueryData(["dashboard", ""], { step: 1 });
    vi.advanceTimersByTime(200);
    client.setQueryData(["dashboard", ""], { step: 2 });
    vi.advanceTimersByTime(200);
    client.setQueryData(["claims", "today"], { step: 3 });

    // 400ms total elapsed since first write, but only 0ms since latest write
    expect(setItemSpy).not.toHaveBeenCalled();

    vi.advanceTimersByTime(QUERY_CACHE_DEBOUNCE_MS);
    expect(setItemSpy).toHaveBeenCalledTimes(1);

    // Subsequent update cancelled by unsubscribe before 400ms
    client.setQueryData(["dashboard", ""], { step: 4 });
    vi.advanceTimersByTime(100);
    unsubscribe();
    vi.advanceTimersByTime(1_000);

    // No further writes after unsubscribe, even on new updates
    client.setQueryData(["dashboard", ""], { step: 5 });
    vi.advanceTimersByTime(1_000);
    expect(setItemSpy).toHaveBeenCalledTimes(1);
  });

  it("hydrates fresh entries with preserved dataUpdatedAt and drops entries older than 5 minutes", () => {
    vi.useFakeTimers();
    const now = 1_765_000_500_000;
    vi.setSystemTime(now);

    const freshUpdatedAt = now - 10_000;
    const borderlineFreshUpdatedAt = now - QUERY_CACHE_MAX_AGE_MS;
    const expiredUpdatedAt = now - QUERY_CACHE_MAX_AGE_MS - 1;

    const snapshot: PersistedQueryCache = {
      savedAt: now - 5_000,
      queries: [
        {
          key: ["dashboard", ""],
          data: { recovered_cents: 5000 },
          dataUpdatedAt: freshUpdatedAt,
        },
        {
          key: ["import-batches"],
          data: [{ id: 1 }],
          dataUpdatedAt: borderlineFreshUpdatedAt,
        },
        {
          key: ["claims", "today"],
          data: { items: [] },
          dataUpdatedAt: expiredUpdatedAt,
        },
        {
          key: ["claim", 99],
          data: { patient_ref: "SHOULD-NEVER-HYDRATE" },
          dataUpdatedAt: freshUpdatedAt,
        },
      ],
    };

    localStorage.setItem(QUERY_CACHE_STORAGE_KEY, JSON.stringify(snapshot));

    const client = new QueryClient({
      defaultOptions: { queries: { staleTime: 15_000 } },
    });
    hydrateQueryClient(client);

    expect(client.getQueryData(["dashboard", ""])).toEqual({
      recovered_cents: 5000,
    });
    expect(client.getQueryState(["dashboard", ""])?.dataUpdatedAt).toBe(
      freshUpdatedAt,
    );

    expect(client.getQueryData(["import-batches"])).toEqual([{ id: 1 }]);
    expect(client.getQueryData(["claims", "today"])).toBeUndefined();
    expect(client.getQueryData(["claim", 99])).toBeUndefined();
  });

  it("drops the entire snapshot when savedAt is older than 5 minutes", () => {
    vi.useFakeTimers();
    const now = 1_765_001_000_000;
    vi.setSystemTime(now);

    localStorage.setItem(
      QUERY_CACHE_STORAGE_KEY,
      JSON.stringify({
        savedAt: now - QUERY_CACHE_MAX_AGE_MS - 1,
        queries: [
          {
            key: ["dashboard", ""],
            data: { recovered_cents: 123 },
            dataUpdatedAt: now - QUERY_CACHE_MAX_AGE_MS - 1,
          },
        ],
      }),
    );

    const client = new QueryClient();
    hydrateQueryClient(client);
    expect(client.getQueryData(["dashboard", ""])).toBeUndefined();
  });

  it("swallows QuotaExceededError during persist writes and JSON parse / junk errors during hydrate", () => {
    vi.useFakeTimers();

    // 1. Corrupt JSON and malformed shapes on hydrate
    for (const junk of [
      "{{{not-json",
      "null",
      "42",
      "[]",
      JSON.stringify({ savedAt: "bad", queries: [] }),
      JSON.stringify({ savedAt: Date.now(), queries: "not-an-array" }),
      JSON.stringify({
        savedAt: Date.now(),
        queries: [null, 123, { key: "bad" }, { key: ["dashboard"], dataUpdatedAt: "NaN" }],
      }),
    ]) {
      localStorage.setItem(QUERY_CACHE_STORAGE_KEY, junk);
      const client = new QueryClient();
      expect(() => hydrateQueryClient(client)).not.toThrow();
      expect(client.getQueryCache().getAll()).toHaveLength(0);
    }

    // 2. QuotaExceededError on setItem
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      const err = new DOMException("Quota exceeded", "QuotaExceededError");
      throw err;
    });

    const client = new QueryClient();
    const unsubscribe = subscribeQueryClient(client);
    client.setQueryData(["dashboard", ""], { recovered_cents: 999 });

    expect(() => {
      vi.advanceTimersByTime(QUERY_CACHE_DEBOUNCE_MS);
    }).not.toThrow();

    unsubscribe();
  });

  it("renders App cleanly even when localStorage contains corrupt junk", async () => {
    localStorage.setItem(QUERY_CACHE_STORAGE_KEY, "<<<corrupt-payload>>>");
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        Promise.resolve(
          new Response(JSON.stringify({ detail: "Not authenticated" }), {
            status: 401,
            headers: { "Content-Type": "application/json" },
          }),
        ),
      ),
    );

    vi.resetModules();
    const { App } = await import("../App");
    const { unmount } = render(createElement(App));

    await waitFor(() => {
      expect(document.body.textContent ?? "").not.toBe("");
    });

    unmount();
  });
});
