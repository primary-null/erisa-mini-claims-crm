import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  DESK_PREFS_STORAGE_KEY,
  desktopAlertsEnabled,
  parseDeskLayout,
  readDeskPrefs,
  resolveDeskLayout,
  setDeskLayout,
  setDesktopAlerts,
  setSplitDeskEnabled,
  splitDeskEnabled,
  writeDeskPrefs,
} from "./deskPrefs";

describe("deskPrefs", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it("defaults desktop alerts to off when nothing is stored", () => {
    expect(readDeskPrefs()).toEqual({});
    expect(desktopAlertsEnabled()).toBe(false);
  });

  it("round-trips a boolean desktopAlerts flag under erisa-desk-prefs", () => {
    setDesktopAlerts(true);
    expect(readDeskPrefs()).toEqual({ desktopAlerts: true });
    expect(desktopAlertsEnabled()).toBe(true);
    expect(JSON.parse(localStorage.getItem(DESK_PREFS_STORAGE_KEY) ?? "")).toEqual({
      desktopAlerts: true,
    });

    setDesktopAlerts(false);
    expect(desktopAlertsEnabled()).toBe(false);
    expect(readDeskPrefs()).toEqual({ desktopAlerts: false });
  });

  it("ignores invalid JSON and non-boolean desktopAlerts", () => {
    localStorage.setItem(DESK_PREFS_STORAGE_KEY, "{");
    expect(readDeskPrefs()).toEqual({});

    localStorage.setItem(
      DESK_PREFS_STORAGE_KEY,
      JSON.stringify({ desktopAlerts: "yes", hardware: { gpu: "Example GPU 8GB" } }),
    );
    expect(readDeskPrefs()).toEqual({});
    expect(desktopAlertsEnabled()).toBe(false);
  });

  it("swallows storage read and write errors", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    expect(readDeskPrefs()).toEqual({});
    expect(desktopAlertsEnabled()).toBe(false);

    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("quota");
    });
    expect(() => writeDeskPrefs({ desktopAlerts: true })).not.toThrow();
    expect(() => setDesktopAlerts(true)).not.toThrow();
    vi.restoreAllMocks();
  });

  it("stores a split pairing without dropping desktopAlerts", () => {
    setDesktopAlerts(true);
    setDeskLayout({ left: "work-queue", right: "import" });
    setSplitDeskEnabled(true);
    expect(splitDeskEnabled()).toBe(true);
    expect(resolveDeskLayout()).toEqual({ left: "work-queue", right: "import" });
    expect(readDeskPrefs().desktopAlerts).toBe(true);
    expect(parseDeskLayout({ left: "dashboard", right: "dashboard" })).toBeNull();
  });
});
