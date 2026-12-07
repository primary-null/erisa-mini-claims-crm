export const DESK_PREFS_STORAGE_KEY = "erisa-desk-prefs";

export const DESK_SURFACES = ["work-queue", "dashboard", "import"] as const;
export type DeskSurface = (typeof DESK_SURFACES)[number];

export const DESK_SURFACE_LABELS: Record<DeskSurface, string> = {
  "work-queue": "Work Queue",
  dashboard: "Dashboard",
  import: "Import",
};

export const DESK_SURFACE_PATH: Record<DeskSurface, string> = {
  "work-queue": "/work-queue",
  dashboard: "/dashboard",
  import: "/import",
};

export const DEFAULT_SPLIT = {
  left: "work-queue" as DeskSurface,
  right: "dashboard" as DeskSurface,
};

export interface DeskLayout {
  left: DeskSurface;
  right: DeskSurface;
}

export interface DeskPrefs {
  desktopAlerts?: boolean;
  splitOn?: boolean;
  splitLeft?: DeskSurface;
  splitRight?: DeskSurface;
}

function emptyPrefs(): DeskPrefs {
  return {};
}

export function isDeskSurface(value: unknown): value is DeskSurface {
  return value === "work-queue" || value === "dashboard" || value === "import";
}

export function parseDeskLayout(raw: unknown): DeskLayout | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    return null;
  }
  const record = raw as Record<string, unknown>;
  if (!isDeskSurface(record.left) || !isDeskSurface(record.right)) {
    return null;
  }
  if (record.left === record.right) {
    return null;
  }
  return { left: record.left, right: record.right };
}

export function pathToSurface(pathname: string): DeskSurface | null {
  if (pathname.startsWith("/work-queue")) return "work-queue";
  if (pathname.startsWith("/dashboard")) return "dashboard";
  if (pathname.startsWith("/import")) return "import";
  return null;
}

export function readDeskPrefs(): DeskPrefs {
  try {
    if (typeof localStorage === "undefined") {
      return emptyPrefs();
    }
    const raw = localStorage.getItem(DESK_PREFS_STORAGE_KEY);
    if (!raw) {
      return emptyPrefs();
    }
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return emptyPrefs();
    }
    const record = parsed as Record<string, unknown>;
    const prefs: DeskPrefs = {};
    if (typeof record.desktopAlerts === "boolean") {
      prefs.desktopAlerts = record.desktopAlerts;
    }
    if (typeof record.splitOn === "boolean") {
      prefs.splitOn = record.splitOn;
    }
    if (isDeskSurface(record.splitLeft)) {
      prefs.splitLeft = record.splitLeft;
    }
    if (isDeskSurface(record.splitRight)) {
      prefs.splitRight = record.splitRight;
    }
    return prefs;
  } catch {
    return emptyPrefs();
  }
}

export function writeDeskPrefs(prefs: DeskPrefs): void {
  try {
    if (typeof localStorage === "undefined") {
      return;
    }
    const payload: DeskPrefs = {};
    if (typeof prefs.desktopAlerts === "boolean") {
      payload.desktopAlerts = prefs.desktopAlerts;
    }
    if (typeof prefs.splitOn === "boolean") {
      payload.splitOn = prefs.splitOn;
    }
    if (isDeskSurface(prefs.splitLeft)) {
      payload.splitLeft = prefs.splitLeft;
    }
    if (isDeskSurface(prefs.splitRight)) {
      payload.splitRight = prefs.splitRight;
    }
    localStorage.setItem(DESK_PREFS_STORAGE_KEY, JSON.stringify(payload));
  } catch {
    // Swallow quota, privacy-mode, and serialization errors.
  }
}

/** Desktop alerts are off unless the operator explicitly stored true. */
export function desktopAlertsEnabled(): boolean {
  return readDeskPrefs().desktopAlerts === true;
}

export function setDesktopAlerts(enabled: boolean): void {
  writeDeskPrefs({ ...readDeskPrefs(), desktopAlerts: enabled });
}

export function resolveDeskLayout(seed?: DeskLayout | null): DeskLayout {
  const prefs = readDeskPrefs();
  const fromPrefs = parseDeskLayout({
    left: prefs.splitLeft,
    right: prefs.splitRight,
  });
  return fromPrefs ?? seed ?? DEFAULT_SPLIT;
}

export function splitDeskEnabled(): boolean {
  return readDeskPrefs().splitOn === true;
}

export function setSplitDeskEnabled(enabled: boolean): void {
  writeDeskPrefs({ ...readDeskPrefs(), splitOn: enabled });
}

export function setDeskLayout(layout: DeskLayout): void {
  writeDeskPrefs({
    ...readDeskPrefs(),
    splitLeft: layout.left,
    splitRight: layout.right,
  });
}
