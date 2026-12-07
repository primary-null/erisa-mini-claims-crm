/** Last desk location so a sign-in can return to the same claim or queue view.

Stores path + search only. Claim ids in the URL are operational, not a patient
name. Never stores notes, emails, or query-cache PHI.
*/

export const SESSION_PLACE_KEY = "erisa-session-place";

export interface SessionPlace {
  userKey: string;
  path: string;
  search: string;
}

const ALLOWED_EXACT = new Set([
  "/work-queue",
  "/dashboard",
  "/import",
  "/settings",
  "/admin",
]);

export function isAllowedDeskPath(path: string): boolean {
  if (!path.startsWith("/") || path.includes("//") || path.includes("\\")) {
    return false;
  }
  const bare = path.split("?")[0]?.replace(/\/+$/, "") || "/";
  if (ALLOWED_EXACT.has(bare)) return true;
  return /^\/claims\/[A-Za-z0-9_-]+$/.test(bare);
}

export function userPlaceKey(user: { id?: number | string; email?: string } | null): string {
  if (!user) return "";
  if (user.email) return user.email.trim().toLowerCase();
  return String(user.id ?? "");
}

function asRecord(raw: unknown): Record<string, unknown> | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  return raw as Record<string, unknown>;
}

export function parseSessionPlace(raw: unknown): SessionPlace | null {
  const rec = asRecord(raw);
  if (!rec) return null;
  const userKey = typeof rec.userKey === "string" ? rec.userKey : "";
  const path = typeof rec.path === "string" ? rec.path : "";
  const search = typeof rec.search === "string" ? rec.search : "";
  if (!userKey || !isAllowedDeskPath(path)) return null;
  if (search && !search.startsWith("?")) return null;
  return { userKey, path, search };
}

export function placeHref(place: SessionPlace): string {
  return `${place.path}${place.search}`;
}

export function saveSessionPlace(
  userKey: string,
  path: string,
  search = "",
  storage: Storage | null = typeof localStorage === "undefined" ? null : localStorage,
): void {
  if (!storage || !userKey || !isAllowedDeskPath(path)) return;
  const next: SessionPlace = {
    userKey,
    path,
    search: search.startsWith("?") ? search : "",
  };
  try {
    storage.setItem(SESSION_PLACE_KEY, JSON.stringify(next));
  } catch {
    /* quota / private mode */
  }
}

export function forgetSessionPlaceIfPath(
  path: string,
  storage: Storage | null = typeof localStorage === "undefined" ? null : localStorage,
): void {
  if (!storage || !path) return;
  try {
    const parsed = parseSessionPlace(JSON.parse(storage.getItem(SESSION_PLACE_KEY) ?? "null"));
    if (!parsed || parsed.path !== path) return;
    saveSessionPlace(parsed.userKey, "/work-queue", "", storage);
  } catch {
    /* ignore */
  }
}

export function readSessionPlace(
  userKey: string,
  storage: Storage | null = typeof localStorage === "undefined" ? null : localStorage,
): SessionPlace | null {
  if (!storage || !userKey) return null;
  try {
    const parsed = parseSessionPlace(JSON.parse(storage.getItem(SESSION_PLACE_KEY) ?? "null"));
    if (!parsed || parsed.userKey !== userKey) return null;
    return parsed;
  } catch {
    return null;
  }
}

/** Where to send someone after a successful sign-in. Admins still open the portal. */
export function destinationAfterAuth(args: {
  user: { id?: number | string; email?: string; role?: string };
  from?: string | null;
}): string {
  const from = args.from ?? "";
  const fromPath = from.split("?")[0] || "";
  const fromSearch = from.includes("?") ? from.slice(from.indexOf("?")) : "";
  const admin = args.user.role === "admin";

  if (admin) {
    if (isAllowedDeskPath(fromPath) && fromPath.startsWith("/admin")) {
      return `${fromPath}${fromSearch}`;
    }
    return "/admin";
  }

  if (isAllowedDeskPath(fromPath) && !fromPath.startsWith("/admin")) {
    return `${fromPath}${fromSearch}`;
  }

  const saved = readSessionPlace(userPlaceKey(args.user));
  if (saved && !saved.path.startsWith("/admin")) {
    return placeHref(saved);
  }
  return "/work-queue";
}
