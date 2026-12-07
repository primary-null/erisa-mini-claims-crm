import { useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  BarChart3,
  Columns2,
  FileUp,
  ListTodo,
  Settings,
  Stamp,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { LocalNotifyProvider } from "../context/LocalNotifyContext";
import {
  DESK_SURFACE_PATH,
  parseDeskLayout,
  pathToSurface,
  resolveDeskLayout,
  setDeskLayout,
  setSplitDeskEnabled,
  splitDeskEnabled,
  type DeskLayout,
  type DeskSurface,
} from "../lib/deskPrefs";
import { CommandPalette } from "./CommandPalette";
import { GuideProvider } from "../context/GuideContext";
import { GuideTour } from "./GuideTour";
import { GuideWelcome } from "./GuideWelcome";
import { HelpMenu } from "./HelpMenu";
import { IdleSessionHost } from "./IdleSessionHost";
import { LocalNotifyHost } from "./LocalNotifyHost";
import { SessionPlaceTracker } from "./SessionPlaceTracker";
import { SplitDesk } from "./SplitDesk";
import { UserMenu } from "./UserMenu";

const NAV_ITEMS: { to: string; surface: DeskSurface; label: string; icon: typeof ListTodo; keys: string }[] = [
  { to: "/work-queue", surface: "work-queue", label: "Work Queue", icon: ListTodo, keys: "g q" },
  { to: "/dashboard", surface: "dashboard", label: "Dashboard", icon: BarChart3, keys: "g d" },
  { to: "/import", surface: "import", label: "Import", icon: FileUp, keys: "g i" },
];

function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) {
    return false;
  }
  if (target.isContentEditable) {
    return true;
  }
  return Boolean(
    target.closest(
      'input, textarea, select, [contenteditable=""], [contenteditable="true"]',
    ),
  );
}

function layoutFromUser(user: { desk_layout?: unknown } | null): DeskLayout {
  return resolveDeskLayout(parseDeskLayout(user?.desk_layout));
}

export function AppLayout() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [splitOn, setSplitOn] = useState(() => splitDeskEnabled());
  const [layout, setLayout] = useState<DeskLayout>(() => layoutFromUser(user));
  const splitOnRef = useRef(splitOn);
  const layoutRef = useRef(layout);
  splitOnRef.current = splitOn;
  layoutRef.current = layout;

  useEffect(() => {
    setLayout(layoutFromUser(user));
  }, [user]);

  useEffect(() => {
    function onPrefs() {
      setSplitOn(splitDeskEnabled());
      setLayout(layoutFromUser(user));
    }
    window.addEventListener("erisa-desk-prefs", onPrefs);
    return () => window.removeEventListener("erisa-desk-prefs", onPrefs);
  }, [user]);

  const deskRoute = pathToSurface(location.pathname);
  const showSplit = splitOn && deskRoute !== null;

  function toggleSplit() {
    const next = !splitOn;
    setSplitOn(next);
    setSplitDeskEnabled(next);
    window.dispatchEvent(new Event("erisa-desk-prefs"));
    if (next && !deskRoute) {
      navigate(DESK_SURFACE_PATH[layout.left]);
    }
  }

  function goToSurface(surface: DeskSurface) {
    const split = splitOnRef.current;
    const current = layoutRef.current;
    if (!split) {
      navigate(DESK_SURFACE_PATH[surface]);
      return;
    }
    if (current.right === surface) {
      const swapped = { left: current.right, right: current.left };
      setLayout(swapped);
      setDeskLayout(swapped);
      window.dispatchEvent(new Event("erisa-desk-prefs"));
      navigate(DESK_SURFACE_PATH[swapped.left]);
      return;
    }
    if (current.left !== surface) {
      const next = {
        left: surface,
        right: current.right === surface ? current.left : current.right,
      };
      if (next.left === next.right) {
        next.right = current.left;
      }
      setLayout(next);
      setDeskLayout(next);
      window.dispatchEvent(new Event("erisa-desk-prefs"));
    }
    navigate(DESK_SURFACE_PATH[surface]);
  }

  useEffect(() => {
    let pendingG = false;
    let timerId: number | undefined;

    function clearPendingG() {
      pendingG = false;
      if (timerId !== undefined) {
        window.clearTimeout(timerId);
        timerId = undefined;
      }
    }

    function handleKeyDown(event: KeyboardEvent) {
      const key = event.key.toLowerCase();

      if (
        (event.ctrlKey || event.metaKey) &&
        !event.altKey &&
        !event.shiftKey &&
        key === "k"
      ) {
        if (isEditableTarget(event.target)) {
          return;
        }
        event.preventDefault();
        if (!event.repeat) {
          setPaletteOpen(true);
        }
        return;
      }

      if (event.ctrlKey || event.metaKey || event.altKey || event.repeat) {
        return;
      }
      if (isEditableTarget(event.target)) {
        return;
      }

      if (event.key === "/") {
        clearPendingG();
        const searchEl =
          document.getElementById("work-queue-search") ??
          document.querySelector('main input[type="search"]:not([hidden])');
        const visible =
          searchEl instanceof HTMLElement &&
          !searchEl.closest("[hidden]") &&
          searchEl.getClientRects().length > 0;
        if (visible) {
          event.preventDefault();
          searchEl.focus();
          return;
        }
        event.preventDefault();
        window.dispatchEvent(
          new CustomEvent("erisa-collapse-open", { detail: { id: "work-queue-filters" } }),
        );
        window.setTimeout(() => {
          const next =
            document.getElementById("work-queue-search") ??
            document.querySelector('main input[type="search"]');
          if (next instanceof HTMLElement) next.focus();
        }, 0);
        return;
      }

      if (pendingG) {
        clearPendingG();
        if (!event.shiftKey && key === "q") {
          event.preventDefault();
          goToSurface("work-queue");
          return;
        }
        if (!event.shiftKey && key === "d") {
          event.preventDefault();
          goToSurface("dashboard");
          return;
        }
        if (!event.shiftKey && key === "i") {
          event.preventDefault();
          goToSurface("import");
          return;
        }
        if (!event.shiftKey && key === "s") {
          event.preventDefault();
          navigate("/settings");
          return;
        }
      }

      if (!event.shiftKey && key === "g") {
        clearPendingG();
        pendingG = true;
        timerId = window.setTimeout(() => {
          pendingG = false;
          timerId = undefined;
        }, 800);
      }
    }

    window.addEventListener("keydown", handleKeyDown);
    return () => {
      clearPendingG();
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [navigate]);

  return (
    <LocalNotifyProvider enabled={Boolean(user)}>
      <GuideProvider>
      <div className="min-h-screen bg-canvas text-ink">
        <header className="sticky top-0 z-30 border-b border-line bg-canvas/95 backdrop-blur">
          <div className="mx-auto flex max-w-[1400px] flex-wrap items-center justify-between gap-3 px-4 py-1 sm:px-6">
            <div className="flex min-w-0 items-center gap-4">
              <NavLink
                to="/work-queue"
                title="Work Queue (g q)"
                className="flex items-center gap-2 text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
              >
                <div className="flex h-7 w-7 items-center justify-center border border-line text-accent">
                  <Stamp aria-hidden="true" strokeWidth={1.75} className="h-4 w-4" />
                </div>
                <div className="leading-tight">
                  <div className="text-[13px] font-semibold tracking-tight text-ink">
                    ERISA Recovery
                  </div>
                  <div className="kicker">Claims desk</div>
                </div>
              </NavLink>

              <nav aria-label="Primary navigation" className="flex items-center">
                {NAV_ITEMS.map(({ to, surface, label, icon: Icon, keys }) => (
                  <NavLink
                    key={to}
                    to={to}
                    title={`${label} (${keys})${to === "/work-queue" ? " · / to search" : ""}`}
                    onClick={(event) => {
                      if (!splitOn) return;
                      event.preventDefault();
                      goToSurface(surface);
                    }}
                    className={({ isActive }) => {
                      const paired =
                        showSplit &&
                        (layout.left === surface || layout.right === surface);
                      const on = isActive || paired;
                      return [
                        "inline-flex items-center gap-1.5 border-b-2 px-2.5 py-2 text-[13px] font-medium transition-colors",
                        on
                          ? "border-accent text-ink"
                          : "border-transparent text-muted hover:border-line-strong hover:text-ink",
                      ].join(" ");
                    }}
                  >
                    <Icon aria-hidden="true" strokeWidth={1.75} className="h-3.5 w-3.5" />
                    <span>{label}</span>
                  </NavLink>
                ))}
              </nav>
            </div>

            <div className="relative z-20 ml-auto flex shrink-0 items-center gap-1">
              <button
                type="button"
                data-tour="nav-split"
                aria-pressed={splitOn}
                aria-label="Split view"
                title="Show two pages side by side (Work Queue, Dashboard, or Import)"
                onClick={toggleSplit}
                className={[
                  "inline-flex min-h-11 min-w-11 items-center justify-center gap-1 px-2 text-muted transition-colors hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent",
                  splitOn ? "text-ink" : "",
                ].join(" ")}
              >
                <Columns2 aria-hidden="true" strokeWidth={1.75} className="h-4 w-4" />
                <span className="split-label text-[12px] font-medium">Split</span>
              </button>
              <HelpMenu />
              <NavLink
                to="/settings"
                title="Settings (g s)"
                aria-label="Settings"
                data-testid="settings-link"
                className={({ isActive }) =>
                  [
                    "relative z-30 inline-flex min-h-11 min-w-11 items-center justify-center gap-1 px-2 transition-colors hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent",
                    isActive ? "text-ink" : "text-muted",
                  ].join(" ")
                }
              >
                <Settings aria-hidden="true" strokeWidth={1.75} className="h-4 w-4" />
                <span className="settings-label text-[12px] font-medium">Settings</span>
              </NavLink>
              <UserMenu />
            </div>
          </div>
        </header>

        <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} />
        <GuideWelcome />
        <GuideTour />
        <LocalNotifyHost />
        <IdleSessionHost />
        <SessionPlaceTracker />

        <main
          className={[
            "mx-auto px-4 py-5 sm:px-6",
            showSplit ? "max-w-[1600px]" : "max-w-[1400px]",
          ].join(" ")}
        >
          {showSplit ? <SplitDesk layout={layout} /> : <Outlet />}
        </main>
      </div>
      </GuideProvider>
    </LocalNotifyProvider>
  );
}
