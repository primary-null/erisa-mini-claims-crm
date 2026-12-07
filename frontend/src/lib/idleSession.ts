/** Client-side idle sign-out. JWT can still last a work day; this logs out after
a quiet desk so an unlocked browser does not keep a claims session open.

Idle Detection API is Chrome-only and needs a permission prompt — we do not use
it. Firefox has no page-level Split View API either; idle uses pointer/key/touch.
*/

export const IDLE_PACE_KEY = "erisa-idle-pace";
export const IDLE_AT_KEY = "erisa-idle-at";
export const IDLE_CHANNEL = "erisa-idle";

export type IdlePace = "work" | "test";
export type IdlePhase = "ok" | "warn" | "out";

export interface IdleTiming {
  idleMs: number;
  warnMs: number;
  label: string;
}

export const IDLE_TIMING: Record<IdlePace, IdleTiming> = {
  work: {
    idleMs: 30 * 60 * 1000,
    warnMs: 60 * 1000,
    label: "30 minutes",
  },
  test: {
    idleMs: 60 * 1000,
    warnMs: 15 * 1000,
    label: "1 minute (desk test)",
  },
};

export const IDLE_ACTIVITY_EVENTS = [
  "pointerdown",
  "keydown",
  "scroll",
  "touchstart",
] as const;

export function parseIdlePace(raw: unknown): IdlePace {
  return raw === "test" ? "test" : "work";
}

export function readIdlePace(
  storage: Storage | null = typeof localStorage === "undefined" ? null : localStorage,
): IdlePace {
  if (!storage) return "work";
  try {
    return parseIdlePace(storage.getItem(IDLE_PACE_KEY));
  } catch {
    return "work";
  }
}

export function writeIdlePace(
  pace: IdlePace,
  storage: Storage | null = typeof localStorage === "undefined" ? null : localStorage,
): void {
  if (!storage) return;
  try {
    storage.setItem(IDLE_PACE_KEY, pace);
  } catch {
    /* ignore */
  }
}

export function readLastActivity(
  storage: Storage | null = typeof localStorage === "undefined" ? null : localStorage,
  fallback = Date.now(),
): number {
  if (!storage) return fallback;
  try {
    const n = Number(storage.getItem(IDLE_AT_KEY));
    return Number.isFinite(n) && n > 0 ? n : fallback;
  } catch {
    return fallback;
  }
}

export function writeLastActivity(
  at: number,
  storage: Storage | null = typeof localStorage === "undefined" ? null : localStorage,
): void {
  if (!storage) return;
  try {
    storage.setItem(IDLE_AT_KEY, String(at));
  } catch {
    /* ignore */
  }
}

export function clearLastActivity(
  storage: Storage | null = typeof localStorage === "undefined" ? null : localStorage,
): void {
  if (!storage) return;
  try {
    storage.removeItem(IDLE_AT_KEY);
  } catch {
    /* ignore */
  }
}

/** warn starts after idleMs of quiet; sign-out after idleMs + warnMs. */
export function idlePhaseAt(
  lastActivity: number,
  now: number,
  timing: IdleTiming,
): IdlePhase {
  const quiet = now - lastActivity;
  if (quiet >= timing.idleMs + timing.warnMs) return "out";
  if (quiet >= timing.idleMs) return "warn";
  return "ok";
}

export function warnRemainingMs(
  lastActivity: number,
  now: number,
  timing: IdleTiming,
): number {
  return Math.max(0, lastActivity + timing.idleMs + timing.warnMs - now);
}
