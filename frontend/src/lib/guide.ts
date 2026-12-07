/**
 * In-app guide: "?" help topics, the first-login tour, and tips & tricks.
 *
 * Everything the guide says lives here so the copy stays in one place. Topics
 * can take live values from the page (`vars`) and some steps or tips only
 * apply to admins. Progress is stored per user on the server (`users.guide`).
 */

export type GuideArea = "work-queue" | "claim" | "dashboard" | "import" | "settings";

export const GUIDE_AREA_LABELS: Record<GuideArea, string> = {
  "work-queue": "Work Queue",
  claim: "Claim",
  dashboard: "Dashboard",
  import: "Import",
  settings: "Settings",
};

export type TourStatus = "unseen" | "later" | "done" | "skipped";

export interface GuideState {
  tour: TourStatus;
  seen: string[];
}

export const FRESH_GUIDE: GuideState = { tour: "unseen", seen: [] };

export type HelpVars = Record<string, string | number | null | undefined>;

export interface HelpTopic {
  area: GuideArea;
  title: string;
  /** Plain text, or built from live page values when the page passes `vars`. */
  body: string | ((vars: HelpVars) => string);
}

const count = (value: HelpVars[string], one: string, many: string) =>
  typeof value === "number" ? `${value.toLocaleString()} ${value === 1 ? one : many}` : null;

export const HELP_TOPICS = {
  "queue.views": {
    area: "work-queue",
    title: "Four queues, one list",
    body: (v) => {
      const today = count(v.today, "claim", "claims");
      return [
        "Work Today is your call list: open claims with the most urgent appeal deadlines first, then claims missing dates, then standard timelines, then filed appeals by balance.",
        "Data Exceptions holds claims with questionable data, Expired Window is past the 180-day appeal deadline, and Closed / Resolved is paid in full or finally denied.",
        today ? `${today} on Work Today right now.` : "",
      ]
        .filter(Boolean)
        .join(" ");
    },
  },
  "queue.summary": {
    area: "work-queue",
    title: "Counts you can click",
    body: "Critical ≤14d, Needs date check and Data alerts filter the list when you click them. Open balance is remaining owed on claims still inside their appeal window. Hover any number for the detail behind it.",
  },
  "queue.search": {
    area: "work-queue",
    title: "Find a claim fast",
    body: "Search by claim number, hospital or payer, then narrow by status, payer or hospital. Press / from anywhere on the queue to jump here.",
  },
  "queue.table": {
    area: "work-queue",
    title: "Reading a row",
    body: "Appeal Deadline is 180 days after the denial was received. Paid / Expected counts only payments matched to the claim. Click a row to open it, or the pin to keep it at hand.",
  },
  "claim.status": {
    area: "claim",
    title: "Changing status",
    body: "Every status change is saved to the claim's history with your name. Moving a claim out of Denied - Final asks for a written reason, and marking Paid with $0.00 matched asks you to confirm.",
  },
  "claim.money": {
    area: "claim",
    title: "Where these numbers come from",
    body: "Verified Paid counts only payments matched to this claim. Remaining Owed is Expected minus Verified Paid. Once an appeal is filed, the deadline shows Appeal filed instead of counting down.",
  },
  "claim.reach": {
    area: "claim",
    title: "Reach the payer",
    body: "Call, text or email straight from the claim. Texts go out through the desk's SMS line when it is set up, and replies land on the claim when only one claim texted that number recently.",
  },
  "claim.activity": {
    area: "claim",
    title: "Log every touch",
    body: "Record calls, emails, chats and notes as you go. Your name and the date are added automatically, and edits keep the earlier version.",
  },
  "claim.ai": {
    area: "claim",
    title: "AI summary, read-only",
    body: "The summary sees only redacted claim facts: no notes, claim numbers or dates. It can suggest next steps but never changes the claim, and status and cash always come from the record.",
  },
  "dashboard.kpis": {
    area: "dashboard",
    title: "Posted cash vs. still out",
    body: (v) =>
      [
        "Verified recovered is matched cash across all time. The second number follows the month you pick. Open pipeline is what is still owed on open claims, and Quarantined is cash that arrived without a claim to match.",
        typeof v.quarantined === "number" && v.quarantined > 0
          ? `${count(v.quarantined, "payment is", "payments are")} waiting on Import.`
          : "",
      ]
        .filter(Boolean)
        .join(" "),
  },
  "dashboard.month": {
    area: "dashboard",
    title: "Pick a month",
    body: "Switch between all time and a single month. Recovered cash and the charts follow your pick; Open pipeline always shows the full balance still owed.",
  },
  "import.drop": {
    area: "import",
    title: "Drop in the CSVs",
    body: "Upload accounts, claims, payments and activities together or one at a time; they are processed in that order. Messy money, odd dates and duplicates are cleaned up, a re-sent claim keeps its stored values where the new row is blank, and the newest version of a row wins.",
  },
  "import.quarantine": {
    area: "import",
    title: "Quarantined payments",
    body: "Payments that match no claim, or need a second look, wait here and are never counted as recovered. Attach one to the right claim with a reason, or dismiss it as a duplicate.",
  },
  "settings.desk": {
    area: "settings",
    title: "Make the desk yours",
    body: "Theme, the split-view pairing, desktop alerts and idle sign-out live here. Your split pairing follows you to any computer.",
  },
} satisfies Record<string, HelpTopic>;

export type HelpTopicId = keyof typeof HELP_TOPICS;

export function helpBody(id: HelpTopicId, vars: HelpVars = {}): string {
  const topic: HelpTopic = HELP_TOPICS[id];
  return typeof topic.body === "function" ? topic.body(vars) : topic.body;
}

/** The one tip that opens by itself the first time you visit an area. */
export const AREA_FIRST_TIP: Record<GuideArea, HelpTopicId> = {
  "work-queue": "queue.views",
  claim: "claim.money",
  dashboard: "dashboard.kpis",
  import: "import.drop",
  settings: "settings.desk",
};

export function areaForPath(pathname: string): GuideArea | null {
  if (pathname.startsWith("/work-queue")) return "work-queue";
  if (pathname.startsWith("/claims/")) return "claim";
  if (pathname.startsWith("/dashboard")) return "dashboard";
  if (pathname.startsWith("/import")) return "import";
  if (pathname.startsWith("/settings")) return "settings";
  return null;
}

/** "First claim" means whichever claim currently tops the Work Queue. */
export const FIRST_CLAIM = "first-claim";

export interface TourStep {
  id: string;
  /** Route to open first, or FIRST_CLAIM. Omitted: stay where you are. */
  route?: string;
  /** `data-tour` value to spotlight. Omitted: a centered card. Missing on screen: step is skipped. */
  target?: string;
  title: string;
  body: string;
  adminOnly?: boolean;
}

export const TOUR_STEPS: TourStep[] = [
  {
    id: "welcome",
    title: "Your claims desk in two minutes",
    body: "We'll walk through the queue, one claim, the dashboard and imports. Use the arrow keys or the buttons; Esc leaves the tour at any point.",
  },
  {
    id: "queue-views",
    route: "/work-queue",
    target: "queue-views",
    title: "Start each day on Work Today",
    body: "Open claims ranked by how soon the appeal window closes. The other tabs hold data exceptions, expired windows and closed claims.",
  },
  {
    id: "queue-summary",
    route: "/work-queue",
    target: "queue-summary",
    title: "Counts are shortcuts",
    body: "Click Critical, Needs date check or Data alerts to filter the list. Hover a number to see what's behind it.",
  },
  {
    id: "queue-search",
    route: "/work-queue",
    target: "queue-search",
    title: "Search and filter",
    body: "Press / to search by claim number, hospital or payer. Narrow by status, payer or hospital below.",
  },
  {
    id: "queue-table",
    route: "/work-queue",
    target: "queue-table",
    title: "Open a claim",
    body: "Click any row to work it. The pin keeps a claim handy while you move around.",
  },
  {
    id: "claim-money",
    route: FIRST_CLAIM,
    target: "claim-money",
    title: "The claim's ledger",
    body: "Expected minus verified paid is what's still owed. Only matched payments count, so the number you see is cash you can stand behind.",
  },
  {
    id: "claim-status",
    route: FIRST_CLAIM,
    target: "claim-status",
    title: "Move it forward",
    body: "Change status as the claim progresses. Reopening a final denial asks for a reason so the audit trail stays complete.",
  },
  {
    id: "claim-reach",
    route: FIRST_CLAIM,
    target: "claim-reach",
    title: "Call, text or email the payer",
    body: "Reach the payer without leaving the claim, then log what happened right below.",
  },
  {
    id: "claim-ai",
    route: FIRST_CLAIM,
    target: "claim-ai",
    title: "Get a quick recap",
    body: "The AI summary reads redacted facts only and never edits the claim.",
  },
  {
    id: "dashboard",
    route: "/dashboard",
    target: "dashboard-kpis",
    title: "See what's recovered",
    body: "Verified cash, what's still out and what's waiting in quarantine. Pick a month at the top right.",
  },
  {
    id: "import",
    route: "/import",
    target: "import-drop",
    title: "Bring in new files",
    body: "Drop the payer and hospital CSVs here. Payments that don't match a claim wait in quarantine until someone attaches them.",
  },
  {
    id: "split",
    target: "nav-split",
    title: "Two pages side by side",
    body: "Split view puts the queue next to the dashboard or import. Pick your default pairing in Settings.",
  },
  {
    id: "help",
    target: "nav-help",
    title: "Help is always here",
    body: "Replay this tour, browse tips & tricks, or reopen a page's tip from this menu. Look for the ? icons next to anything that needs explaining.",
  },
];

export interface TipTrick {
  id: string;
  title: string;
  body: string;
  keys?: string[];
  adminOnly?: boolean;
}

export const TIPS_AND_TRICKS: TipTrick[] = [
  {
    id: "palette",
    title: "Jump anywhere",
    body: "Open the command palette to find a claim or page by typing.",
    keys: ["Ctrl", "K"],
  },
  {
    id: "goto",
    title: "Go-to keys",
    body: "Press g then q, d, i or s for Work Queue, Dashboard, Import or Settings.",
    keys: ["g", "q"],
  },
  {
    id: "search",
    title: "Search from the queue",
    body: "Press / to put the cursor in the Work Queue search box.",
    keys: ["/"],
  },
  {
    id: "pins",
    title: "Pin what you're chasing",
    body: "Pin a claim from its row or header, then show pinned claims only from the queue filters.",
  },
  {
    id: "split",
    title: "Split the desk",
    body: "Turn on Split to work the queue beside the dashboard or import. Clicking a page in the nav swaps it into the left pane.",
  },
  {
    id: "hover",
    title: "Hover for the math",
    body: "Hover or focus a number to see how it was worked out, such as days left or matched payments.",
  },
  {
    id: "collapse",
    title: "Fold away what you don't use",
    body: "Collapsible sections remember whether you left them open or closed.",
  },
  {
    id: "reopen",
    title: "Final denials are protected",
    body: "A claim marked Denied - Final stays final through re-imports. Reopening it by hand asks for a reason.",
  },
  {
    id: "import-dir",
    title: "Reload the sample data",
    body: "Admins can load the bundled sample CSVs in one click with Import Sample Data on the Import page.",
    adminOnly: true,
  },
];

export function visibleTips(isAdminUser: boolean): TipTrick[] {
  return TIPS_AND_TRICKS.filter((tip) => !tip.adminOnly || isAdminUser);
}

/** A different tip each day, so the help menu has something new to say. */
export function tipOfTheDay(tips: TipTrick[], now: Date = new Date()): TipTrick | null {
  if (tips.length === 0) return null;
  const day = Math.floor(
    Date.UTC(now.getFullYear(), now.getMonth(), now.getDate()) / 86_400_000,
  );
  return tips[day % tips.length];
}

export function parseGuide(raw: unknown): GuideState | undefined {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return undefined;
  const record = raw as Record<string, unknown>;
  const tour = record.tour;
  const seen = Array.isArray(record.seen)
    ? record.seen.filter((item): item is string => typeof item === "string")
    : [];
  return {
    tour: tour === "later" || tour === "done" || tour === "skipped" ? tour : "unseen",
    seen,
  };
}

export function markSeen(guide: GuideState, areas: string[]): GuideState {
  const missing = areas.filter((area) => !guide.seen.includes(area));
  return missing.length ? { ...guide, seen: [...guide.seen, ...missing] } : guide;
}

/** Tour areas a full run covers, so their first-visit tips don't repeat it. */
export const TOUR_AREAS: GuideArea[] = ["work-queue", "claim", "dashboard", "import"];

const OFFER_KEY = "erisa-guide-offered";

/** The welcome prompt shows at most once per sign-in. */
export function tourOfferedThisSignIn(userId: string | number): boolean {
  try {
    return sessionStorage.getItem(OFFER_KEY) === String(userId);
  } catch {
    return false;
  }
}

export function noteTourOffered(userId: string | number): void {
  try {
    sessionStorage.setItem(OFFER_KEY, String(userId));
  } catch {
    // Storage may be unavailable; the prompt can show again.
  }
}

export function clearTourOffer(): void {
  try {
    sessionStorage.removeItem(OFFER_KEY);
  } catch {
    // Storage may be unavailable.
  }
}

export function shouldOfferTour(
  guide: GuideState | undefined,
  userId: string | number,
): boolean {
  if (!guide) return false;
  if (guide.tour !== "unseen" && guide.tour !== "later") return false;
  return !tourOfferedThisSignIn(userId);
}
