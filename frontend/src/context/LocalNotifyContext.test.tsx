import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LocalNotifyHost } from "../components/LocalNotifyHost";
import { LocalRuntimeChip } from "../components/LocalRuntimeChip";
import { DESK_PREFS_STORAGE_KEY } from "../lib/deskPrefs";
import {
  LOCAL_RUNTIME_POLL_MS,
  LOCAL_TOAST_TTL_MS,
  LocalNotifyProvider,
} from "./LocalNotifyContext";

function runtimePayload(overrides: Record<string, unknown> = {}) {
  return {
    llm_configured: true,
    llm_reachable: false,
    llm_model: "llama3.2",
    llm_timeout_seconds: 120,
    ollama_detected: true,
    warmup_recommended: true,
    cache: { entries: 0 },
    hardware: { gpu: "Example GPU 8GB", vram_gb: 8 },
    ...overrides,
  };
}

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  window.localStorage.removeItem(DESK_PREFS_STORAGE_KEY);
});

describe("LocalNotifyContext", () => {
  it("does not poll when disabled", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    render(
      <LocalNotifyProvider enabled={false}>
        <LocalRuntimeChip />
        <LocalNotifyHost />
      </LocalNotifyProvider>,
    );

    await act(async () => {
      await Promise.resolve();
    });

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("handles 404 silently while backend endpoint is absent", async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve(
        Response.json({ detail: "Not Found" }, { status: 404 }),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    render(
      <LocalNotifyProvider>
        <LocalRuntimeChip />
        <LocalNotifyHost />
      </LocalNotifyProvider>,
    );

    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/local/runtime",
      expect.objectContaining({ credentials: "include" }),
    );
    expect(screen.getByText("Local AI off")).toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("polls every 20s, toasts on reachability flips, auto-dismisses after 6s, and mirrors granted desk alerts", async () => {
    vi.useFakeTimers();

    const responses = [
      runtimePayload({ llm_reachable: false, warmup_recommended: true }),
      runtimePayload({ llm_reachable: true, warmup_recommended: false }),
      runtimePayload({ llm_reachable: false, warmup_recommended: true }),
    ];
    let callIndex = 0;

    const fetchMock = vi.fn(() => {
      const next = responses[Math.min(callIndex, responses.length - 1)];
      callIndex += 1;
      return Promise.resolve(Response.json(next));
    });
    vi.stubGlobal("fetch", fetchMock);

    const notificationInstances: { title: string; options?: NotificationOptions }[] = [];
    const requestPermission = vi.fn(async () => {
      MockNotification.permission = "granted";
      return "granted" as NotificationPermission;
    });

    class MockNotification {
      static permission: NotificationPermission = "granted";
      static requestPermission = requestPermission;
      constructor(title: string, options?: NotificationOptions) {
        notificationInstances.push({ title, options });
      }
    }
    vi.stubGlobal("Notification", MockNotification);
    window.localStorage.setItem(
      DESK_PREFS_STORAGE_KEY,
      JSON.stringify({ desktopAlerts: true }),
    );

    render(
      <LocalNotifyProvider>
        <LocalRuntimeChip />
        <LocalNotifyHost />
      </LocalNotifyProvider>,
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(requestPermission).not.toHaveBeenCalled();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start model" })).not.toBeInTheDocument();

    // 20s later -> false -> true transition
    await act(async () => {
      await vi.advanceTimersByTimeAsync(LOCAL_RUNTIME_POLL_MS);
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(
      screen.getByText("Local AI is ready (llama3.2)"),
    ).toBeInTheDocument();
    const region = screen.getByLabelText("Local AI notifications");
    expect(region.className).toContain("bottom-4");
    expect(region.className).not.toContain("top-14");
    expect(screen.getAllByRole("status").length).toBeLessThanOrEqual(2);
    expect(notificationInstances).toHaveLength(1);
    expect(notificationInstances[0].options?.body).toBe(
      "Local AI is ready (llama3.2)",
    );

    // Auto-dismiss after 6s
    await act(async () => {
      await vi.advanceTimersByTimeAsync(LOCAL_TOAST_TTL_MS);
    });
    expect(
      screen.queryByText("Local AI is ready (llama3.2)"),
    ).not.toBeInTheDocument();

    // Remaining 14s to hit next 20s poll -> true -> false transition
    await act(async () => {
      await vi.advanceTimersByTimeAsync(LOCAL_RUNTIME_POLL_MS - LOCAL_TOAST_TTL_MS);
    });
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(
      screen.getByText("Local AI is unavailable — AI summaries cannot run right now"),
    ).toBeInTheDocument();
    expect(notificationInstances).toHaveLength(2);
    expect(notificationInstances[1].options?.body).toBe(
      "Local AI is unavailable — AI summaries cannot run right now",
    );

    // Escape dismisses immediately
    await act(async () => {
      fireEvent.keyDown(window, { key: "Escape" });
    });
    expect(
      screen.queryByText(
        "Local AI is unavailable — AI summaries cannot run right now",
      ),
    ).not.toBeInTheDocument();
  });

  it("does not raise a browser notification unless desktop alerts are on", async () => {
    vi.useFakeTimers();
    const responses = [
      runtimePayload({ llm_reachable: false }),
      runtimePayload({ llm_reachable: true, warmup_recommended: false }),
    ];
    let callIndex = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(() => {
        const next = responses[Math.min(callIndex, responses.length - 1)];
        callIndex += 1;
        return Promise.resolve(Response.json(next));
      }),
    );
    const constructed: string[] = [];
    const requestPermission = vi.fn();
    class MockNotification {
      static permission: NotificationPermission = "granted";
      static requestPermission = requestPermission;
      constructor(_title: string, options?: NotificationOptions) {
        constructed.push(options?.body ?? "");
      }
    }
    vi.stubGlobal("Notification", MockNotification);

    render(
      <LocalNotifyProvider>
        <LocalNotifyHost />
      </LocalNotifyProvider>,
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(LOCAL_RUNTIME_POLL_MS);
    });

    expect(screen.getByText("Local AI is ready (llama3.2)")).toBeInTheDocument();
    expect(constructed).toEqual([]);
    expect(requestPermission).not.toHaveBeenCalled();
  });

  it("keeps at most two in-app toasts", async () => {
    vi.useFakeTimers();
    const sequence = [false, true, false, true];
    let callIndex = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(() => {
        const reachable = sequence[Math.min(callIndex, sequence.length - 1)];
        callIndex += 1;
        return Promise.resolve(
          Response.json(
            runtimePayload({
              llm_reachable: reachable,
              warmup_recommended: !reachable,
            }),
          ),
        );
      }),
    );

    render(
      <LocalNotifyProvider pollIntervalMs={1_000}>
        <LocalNotifyHost />
      </LocalNotifyProvider>,
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(screen.queryByRole("status")).not.toBeInTheDocument();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(3_000);
    });
    expect(screen.getAllByRole("status")).toHaveLength(2);
  });
});
