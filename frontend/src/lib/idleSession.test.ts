import { describe, expect, it } from "vitest";
import { IDLE_TIMING, idlePhaseAt, parseIdlePace, warnRemainingMs } from "./idleSession";

describe("idleSession", () => {
  it("parses pace and uses 30 minutes of quiet before the warning", () => {
    expect(parseIdlePace("test")).toBe("test");
    expect(parseIdlePace("nope")).toBe("work");
    expect(IDLE_TIMING.work.idleMs).toBe(30 * 60 * 1000);
    expect(IDLE_TIMING.test.idleMs).toBe(60 * 1000);
  });

  it("warns after idle, then signs out after the countdown", () => {
    const t = IDLE_TIMING.work;
    const start = 1_000_000;
    expect(idlePhaseAt(start, start + t.idleMs - 1, t)).toBe("ok");
    expect(idlePhaseAt(start, start + t.idleMs, t)).toBe("warn");
    expect(idlePhaseAt(start, start + t.idleMs + t.warnMs - 1, t)).toBe("warn");
    expect(idlePhaseAt(start, start + t.idleMs + t.warnMs, t)).toBe("out");
    expect(warnRemainingMs(start, start + t.idleMs, t)).toBe(t.warnMs);
    expect(warnRemainingMs(start, start + t.idleMs + t.warnMs, t)).toBe(0);
  });

  it("treats a fresh timestamp as ok even when a previous session had already timed out", () => {
    const t = IDLE_TIMING.test;
    const previous = 1_000;
    const now = previous + t.idleMs + t.warnMs + 5_000;
    expect(idlePhaseAt(previous, now, t)).toBe("out");
    expect(idlePhaseAt(now, now, t)).toBe("ok");
  });
});
