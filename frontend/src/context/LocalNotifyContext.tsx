import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { api, ApiError } from "../lib/api";
import { desktopAlertsEnabled } from "../lib/deskPrefs";
import type { LocalRuntime, LocalWarmupResponse } from "../types/api";

export const LOCAL_RUNTIME_POLL_MS = 20_000;
export const LOCAL_TOAST_TTL_MS = 6_000;
export const LOCAL_TOAST_MAX = 2;

export type LocalToastTone = "ok" | "warn" | "info";

export interface LocalToast {
  id: string;
  message: string;
  tone: LocalToastTone;
}

export type DeskNotificationPermission = NotificationPermission | "unsupported";

export interface WarmupTraceLine {
  atMs: number;
  text: string;
}

export interface WarmupTraceState {
  startedAt: number;
  elapsedMs: number;
  status: "running" | "ok" | "fail";
  model: string | null;
  lines: WarmupTraceLine[];
}

export interface LocalNotifyContextValue {
  runtime: LocalRuntime | null;
  warming: boolean;
  warmupTrace: WarmupTraceState | null;
  toasts: LocalToast[];
  notificationPermission: DeskNotificationPermission;
  requestDeskAlerts: () => Promise<DeskNotificationPermission>;
  warmup: () => Promise<LocalWarmupResponse | null>;
  dismissToast: (id: string) => void;
  dismissAllToasts: () => void;
}

const LocalNotifyContext = createContext<LocalNotifyContextValue | null>(null);

function readNotificationPermission(): DeskNotificationPermission {
  if (typeof Notification === "undefined") {
    return "unsupported";
  }
  return Notification.permission;
}

function hardwareSummary(runtime: LocalRuntime | null): string[] {
  const hw = runtime?.hardware ?? {};
  const lines: string[] = [];
  const gpu =
    typeof hw.gpu_hint === "string"
      ? hw.gpu_hint
      : typeof hw.gpu === "string"
        ? hw.gpu
        : null;
  const ram =
    typeof hw.ram_gb_hint === "number"
      ? `${hw.ram_gb_hint} GB RAM`
      : typeof hw.ram_gb === "number"
        ? `${hw.ram_gb} GB RAM`
        : typeof hw.vram_gb === "number"
          ? `${hw.vram_gb} GB VRAM hint`
          : null;
  if (gpu) lines.push(gpu);
  if (ram) lines.push(ram);
  if (typeof hw.note === "string" && hw.note.trim()) {
    lines.push(hw.note.trim());
  }
  return lines;
}

function formatMs(ms: number): string {
  if (ms < 1000) return `${Math.round(ms)}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}

function mirrorToDesktopNotification(body: string): void {
  // Opt-in lives in erisa-desk-prefs. Permission is never requested here —
  // Settings is the only caller of requestDeskAlerts(). A focused desk
  // already shows the in-app toast; the browser notification is the same
  // non-PHI line, and it is the one that matters when document.hidden.
  // Focused tabs still mirror when desktop alerts are on.
  if (!desktopAlertsEnabled()) {
    return;
  }
  if (typeof Notification === "undefined") {
    return;
  }
  if (Notification.permission !== "granted") {
    return;
  }
  try {
    new Notification("ERISA Claims Desk", { body });
  } catch {
    // Ignore restricted notification environments.
  }
}

export interface LocalNotifyProviderProps {
  children: ReactNode;
  enabled?: boolean;
  pollIntervalMs?: number;
}

export function LocalNotifyProvider({
  children,
  enabled = true,
  pollIntervalMs = LOCAL_RUNTIME_POLL_MS,
}: LocalNotifyProviderProps) {
  const [runtime, setRuntime] = useState<LocalRuntime | null>(null);
  const [warming, setWarming] = useState(false);
  const [warmupTrace, setWarmupTrace] = useState<WarmupTraceState | null>(null);
  const runtimeRef = useRef<LocalRuntime | null>(null);
  const [toasts, setToasts] = useState<LocalToast[]>([]);
  const [notificationPermission, setNotificationPermission] =
    useState<DeskNotificationPermission>(() => readNotificationPermission());

  const prevReachableRef = useRef<boolean | null>(null);
  const inFlightRef = useRef(false);
  const warmingRef = useRef(false);
  const mountedRef = useRef(true);
  const toastCounterRef = useRef(0);
  const toastTimersRef = useRef<Map<string, number>>(new Map());
  const toastsRef = useRef<LocalToast[]>([]);

  const dismissToast = useCallback((id: string) => {
    const timer = toastTimersRef.current.get(id);
    if (timer !== undefined) {
      window.clearTimeout(timer);
      toastTimersRef.current.delete(id);
    }
    toastsRef.current = toastsRef.current.filter((item) => item.id !== id);
    setToasts(toastsRef.current);
  }, []);

  const dismissAllToasts = useCallback(() => {
    for (const timer of toastTimersRef.current.values()) {
      window.clearTimeout(timer);
    }
    toastTimersRef.current.clear();
    toastsRef.current = [];
    setToasts([]);
  }, []);

  const pushToast = useCallback(
    (message: string, tone: LocalToastTone, mirrorDesktop: boolean) => {
      toastCounterRef.current += 1;
      const id = `local-notify-${toastCounterRef.current}`;
      const toast: LocalToast = { id, message, tone };
      const prior = toastsRef.current;
      const overflow =
        prior.length >= LOCAL_TOAST_MAX
          ? prior.slice(0, prior.length - LOCAL_TOAST_MAX + 1)
          : [];
      for (const dropped of overflow) {
        const existing = toastTimersRef.current.get(dropped.id);
        if (existing !== undefined) {
          window.clearTimeout(existing);
          toastTimersRef.current.delete(dropped.id);
        }
      }
      const kept =
        prior.length >= LOCAL_TOAST_MAX
          ? [...prior.slice(prior.length - LOCAL_TOAST_MAX + 1), toast]
          : [...prior, toast];
      toastsRef.current = kept;
      setToasts(kept);

      const timer = window.setTimeout(() => {
        toastTimersRef.current.delete(id);
        toastsRef.current = toastsRef.current.filter((item) => item.id !== id);
        setToasts(toastsRef.current);
      }, LOCAL_TOAST_TTL_MS);
      toastTimersRef.current.set(id, timer);

      if (mirrorDesktop) {
        mirrorToDesktopNotification(message);
      }
    },
    [],
  );

  const pollRuntime = useCallback(async (): Promise<boolean> => {
    if (!enabled || inFlightRef.current) {
      return false;
    }
    inFlightRef.current = true;
    try {
      const next = await api.getLocalRuntime();
      if (!mountedRef.current) {
        return false;
      }

      const prev = prevReachableRef.current;
      prevReachableRef.current = next.llm_reachable;
      runtimeRef.current = next;
      setRuntime(next);

      if (prev === false && next.llm_reachable === true) {
        const model = next.llm_model ?? "the selected model";
        pushToast(`Local AI is reachable (${model})`, "ok", true);
      } else if (prev === true && next.llm_reachable === false) {
        pushToast(
          "Local AI unreachable — summaries will wait or fail closed",
          "warn",
          true,
        );
      }
      return true;
    } catch (err) {
      if (!mountedRef.current) {
        return false;
      }
      if (err instanceof ApiError && err.status === 503) {
        const prev = prevReachableRef.current;
        prevReachableRef.current = false;
        setRuntime((current) => {
          const next = current ? { ...current, llm_reachable: false } : current;
          runtimeRef.current = next;
          return next;
        });
        if (prev === true) {
          pushToast(
            "Local AI unreachable — summaries will wait or fail closed",
            "warn",
            true,
          );
        }
      }
      // 401/404 and transient network errors stay quiet until endpoint/session is ready.
      return false;
    } finally {
      inFlightRef.current = false;
    }
  }, [enabled, pushToast]);

  useEffect(() => {
    mountedRef.current = true;
    const timers = toastTimersRef.current;
    return () => {
      mountedRef.current = false;
      for (const timer of timers.values()) {
        window.clearTimeout(timer);
      }
      timers.clear();
    };
  }, []);

  useEffect(() => {
    if (!enabled) {
      prevReachableRef.current = null;
      setRuntime(null);
      return;
    }

    void pollRuntime();
    const id = window.setInterval(() => {
      void pollRuntime();
    }, pollIntervalMs);

    return () => {
      window.clearInterval(id);
    };
  }, [enabled, pollIntervalMs, pollRuntime]);

  const requestDeskAlerts = useCallback(async (): Promise<DeskNotificationPermission> => {
    if (typeof Notification === "undefined") {
      setNotificationPermission("unsupported");
      return "unsupported";
    }
    try {
      const result = await Notification.requestPermission();
      if (mountedRef.current) {
        setNotificationPermission(result);
      }
      return result;
    } catch {
      const fallback = readNotificationPermission();
      if (mountedRef.current) {
        setNotificationPermission(fallback);
      }
      return fallback;
    }
  }, []);

  const warmup = useCallback(async (): Promise<LocalWarmupResponse | null> => {
    if (warmingRef.current) {
      return null;
    }
    warmingRef.current = true;
    setWarming(true);
    const startedAt = Date.now();
    const currentRuntime = runtimeRef.current;
    const model = currentRuntime?.llm_model ?? "the selected model";
    const timeout = currentRuntime?.llm_timeout_seconds ?? 120;
    const opening: WarmupTraceLine[] = [
      { atMs: 0, text: `POST /api/local/warmup for ${model}` },
      {
        atMs: 0,
        text: `Ollama generate prompt "ok", stream off, timeout ${timeout}s. No claim data.`,
      },
      ...hardwareSummary(currentRuntime).map((text) => ({ atMs: 0, text })),
    ];
    setWarmupTrace({
      startedAt,
      elapsedMs: 0,
      status: "running",
      model,
      lines: opening,
    });

    const stageTimers = [
      window.setTimeout(() => {
        if (!warmingRef.current) return;
        setWarmupTrace((trace) =>
          trace && trace.status === "running"
            ? {
                ...trace,
                lines: [
                  ...trace.lines,
                  {
                    atMs: Date.now() - startedAt,
                    text: "Waiting on model load into VRAM (first generate after idle).",
                  },
                ],
              }
            : trace,
        );
      }, 3000),
      window.setTimeout(() => {
        if (!warmingRef.current) return;
        setWarmupTrace((trace) =>
          trace && trace.status === "running"
            ? {
                ...trace,
                lines: [
                  ...trace.lines,
                  {
                    atMs: Date.now() - startedAt,
                    text: "Still loading. Compact usually fits GPU VRAM; bulk often spills to CPU.",
                  },
                ],
              }
            : trace,
        );
      }, 12000),
      window.setTimeout(() => {
        if (!warmingRef.current) return;
        setWarmupTrace((trace) =>
          trace && trace.status === "running"
            ? {
                ...trace,
                lines: [
                  ...trace.lines,
                  {
                    atMs: Date.now() - startedAt,
                    text: `Request still open. Desk waits up to ${timeout}s before unreachable.`,
                  },
                ],
              }
            : trace,
        );
      }, 25000),
    ];

    try {
      const res = await api.warmupLocalRuntime();
      const elapsedMs = Date.now() - startedAt;
      if (!mountedRef.current) {
        return res;
      }

      const closing: WarmupTraceLine[] = [];
      if (res.ok && res.warm) {
        const parts = [`Generate returned warm in ${formatMs(elapsedMs)}.`];
        if (typeof res.load_duration_ms === "number") {
          parts.push(`Ollama load ${formatMs(res.load_duration_ms)}.`);
        }
        if (typeof res.total_duration_ms === "number") {
          parts.push(`Total ${formatMs(res.total_duration_ms)}.`);
        }
        if (typeof res.eval_count === "number") {
          parts.push(`eval_count ${res.eval_count}.`);
        }
        closing.push({ atMs: elapsedMs, text: parts.join(" ") });
      } else if (res.ok) {
        closing.push({ atMs: elapsedMs, text: "This AI server does not require warm-up." });
      } else {
        closing.push({
          atMs: elapsedMs,
          text: `Warm-up did not complete (${res.error ?? "unreachable"}).`,
        });
        pushToast(res.error ?? "Local AI warm-up did not complete.", "warn", false);
      }

      setWarmupTrace((trace) => ({
        startedAt,
        elapsedMs,
        status: res.ok ? "ok" : "fail",
        model: res.llm_model ?? model,
        lines: [...(trace?.lines ?? opening), ...closing],
      }));

      const refreshed = await pollRuntime();
      if (!refreshed && mountedRef.current && res.ok && res.warm) {
        const prev = prevReachableRef.current;
        prevReachableRef.current = true;
        setRuntime((current) => {
          const next = current
            ? {
                ...current,
                llm_reachable: true,
                llm_model: res.llm_model ?? current.llm_model,
                warmup_recommended: false,
              }
            : current;
          runtimeRef.current = next;
          return next;
        });
        if (prev === false) {
          const ready = res.llm_model ?? "the selected model";
          pushToast(`Local AI is reachable (${ready})`, "ok", true);
        }
      }
      return res;
    } catch (err) {
      const elapsedMs = Date.now() - startedAt;
      if (mountedRef.current) {
        const msg =
          err instanceof ApiError
            ? err.detail
            : "Local AI warm-up request failed.";
        pushToast(msg, "warn", false);
        setWarmupTrace((trace) => ({
          startedAt,
          elapsedMs,
          status: "fail",
          model,
          lines: [
            ...(trace?.lines ?? opening),
            { atMs: elapsedMs, text: msg },
          ],
        }));
      }
      return null;
    } finally {
      for (const timer of stageTimers) {
        window.clearTimeout(timer);
      }
      warmingRef.current = false;
      if (mountedRef.current) {
        setWarming(false);
      }
    }
  }, [pollRuntime, pushToast]);

  const value = useMemo<LocalNotifyContextValue>(
    () => ({
      runtime,
      warming,
      warmupTrace,
      toasts,
      notificationPermission,
      requestDeskAlerts,
      warmup,
      dismissToast,
      dismissAllToasts,
    }),
    [
      runtime,
      warming,
      warmupTrace,
      toasts,
      notificationPermission,
      requestDeskAlerts,
      warmup,
      dismissToast,
      dismissAllToasts,
    ],
  );

  return (
    <LocalNotifyContext.Provider value={value}>
      {children}
    </LocalNotifyContext.Provider>
  );
}

export function useLocalNotify(): LocalNotifyContextValue {
  const ctx = useContext(LocalNotifyContext);
  if (!ctx) {
    throw new Error("useLocalNotify must be used inside LocalNotifyProvider");
  }
  return ctx;
}
