import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useLocation, useNavigate } from "react-router-dom";
import { ArrowLeft, ArrowRight, X } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { useGuide } from "../context/GuideContext";
import { FIRST_CLAIM, TOUR_STEPS, areaForPath, type GuideArea, type TourStep } from "../lib/guide";
import { isAdmin } from "../types/api";

const FIND_TIMEOUT_MS = 4000;

function findTarget(name: string): HTMLElement | null {
  const element = document.querySelector<HTMLElement>(`[data-tour="${name}"]`);
  return element && element.getClientRects().length > 0 ? element : null;
}

function firstQueueClaimId(): string | null {
  const row = document.querySelector<HTMLElement>('[data-tour="queue-table"] [data-claim-id]');
  return row?.dataset.claimId ?? null;
}

function onRoute(step: TourStep, pathname: string): boolean {
  if (!step.route) return true;
  if (step.route === FIRST_CLAIM) return pathname.startsWith("/claims/");
  return pathname === step.route;
}

type Placed = { spot: DOMRect | null; card: { top: number; left: number } };

/** Walks the desk one spotlighted element at a time. Steps whose element isn't on screen are skipped. */
export function GuideTour() {
  const guide = useGuide();
  const { user } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const steps = TOUR_STEPS.filter((step) => !step.adminOnly || isAdmin(user));
  const [index, setIndex] = useState(0);
  const [direction, setDirection] = useState<1 | -1>(1);
  const [target, setTarget] = useState<HTMLElement | null>(null);
  const [ready, setReady] = useState(false);
  const [placed, setPlaced] = useState<Placed | null>(null);
  const cardRef = useRef<HTMLDivElement>(null);
  const claimId = useRef<string | null>(null);
  const visited = useRef(new Set<GuideArea>());
  const running = guide?.tourRunning ?? false;
  const step = steps[index];

  const finish = useCallback(
    (completed: boolean) => {
      guide?.finishTour(completed, [...visited.current]);
    },
    [guide],
  );

  useEffect(() => {
    if (!running) return;
    setIndex(0);
    setDirection(1);
    claimId.current = null;
    visited.current = new Set();
  }, [running]);

  // Go to the step's page, then wait for its element (or skip the step).
  useEffect(() => {
    if (!running || !step) return;
    setReady(false);
    setTarget(null);
    if (!onRoute(step, location.pathname)) {
      if (step.route === FIRST_CLAIM) {
        const id = claimId.current ?? firstQueueClaimId();
        if (id) {
          claimId.current = id;
          navigate(`/claims/${id}`);
        } else if (location.pathname !== "/work-queue") {
          navigate("/work-queue");
        }
      } else if (step.route) {
        navigate(step.route);
      }
      if (step.route !== FIRST_CLAIM || claimId.current) return;
    }

    let cancelled = false;
    const started = Date.now();
    const timer = window.setInterval(() => {
      if (cancelled) return;
      if (step.route === FIRST_CLAIM && !location.pathname.startsWith("/claims/")) {
        const id = firstQueueClaimId();
        if (id) {
          claimId.current = id;
          window.clearInterval(timer);
          navigate(`/claims/${id}`);
          return;
        }
      } else {
        const element = step.target ? findTarget(step.target) : null;
        if (!step.target || element) {
          window.clearInterval(timer);
          if (location.pathname.startsWith("/work-queue")) {
            claimId.current ??= firstQueueClaimId();
          }
          const area = areaForPath(location.pathname);
          if (area && step.route) visited.current.add(area);
          element?.scrollIntoView({ block: "center", behavior: "auto" });
          setTarget(element);
          setReady(true);
          return;
        }
      }
      if (Date.now() - started > FIND_TIMEOUT_MS) {
        window.clearInterval(timer);
        // Nothing to point at here (no claims, no access): move on.
        const next = index + direction;
        if (next < 0 || next >= steps.length) finish(next >= steps.length);
        else setIndex(next);
      }
    }, 80);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
    // Re-run when the step or the page changes.
  }, [running, index, location.pathname]);

  useLayoutEffect(() => {
    if (!running || !ready) return;
    const card = cardRef.current;
    if (!card) return;
    const cardEl = card;

    function place() {
      const { width, height } = cardEl.getBoundingClientRect();
      const vw = window.innerWidth;
      const vh = window.innerHeight;
      if (!target) {
        setPlaced({ spot: null, card: { top: Math.max(16, (vh - height) / 2), left: Math.max(16, (vw - width) / 2) } });
        return;
      }
      const spot = target.getBoundingClientRect();
      const left = Math.max(16, Math.min(spot.left, vw - width - 16));
      let top = spot.bottom + 14;
      if (top + height > vh - 16) top = spot.top - height - 14;
      if (top < 16) top = Math.min(vh - height - 16, Math.max(16, spot.top + 16));
      setPlaced({ spot, card: { top, left } });
    }

    place();
    cardEl.focus({ preventScroll: true });
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [running, ready, target]);

  function go(delta: 1 | -1) {
    const next = index + delta;
    if (next >= steps.length) {
      finish(true);
      return;
    }
    if (next < 0) return;
    setDirection(delta);
    setIndex(next);
  }

  useEffect(() => {
    if (!running) return;
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopImmediatePropagation();
        finish(false);
      } else if (event.key === "ArrowRight") {
        event.preventDefault();
        event.stopImmediatePropagation();
        go(1);
      } else if (event.key === "ArrowLeft") {
        event.preventDefault();
        event.stopImmediatePropagation();
        go(-1);
      }
    }
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  });

  if (!running || !step) return null;

  const last = index === steps.length - 1;
  const spot = placed?.spot;
  const pad = 6;

  return createPortal(
    <div className="guide-tour" data-testid="guide-tour">
      <div className="guide-scrim" aria-hidden="true" data-centered={!spot || undefined} />
      {spot && (
        <div
          aria-hidden="true"
          className="guide-spot"
          style={{
            top: spot.top - pad,
            left: spot.left - pad,
            width: spot.width + pad * 2,
            height: spot.height + pad * 2,
          }}
        />
      )}
      <div
        ref={cardRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="guide-tour-title"
        aria-describedby="guide-tour-body"
        tabIndex={-1}
        className="guide-card"
        style={
          ready && placed
            ? { top: placed.card.top, left: placed.card.left }
            : { top: "50%", left: "50%", transform: "translate(-50%, -50%)", visibility: ready ? undefined : "hidden" }
        }
      >
        <div className="flex items-start justify-between gap-3">
          <p className="kicker guide-count">
            Tour · {index + 1} of {steps.length}
          </p>
          <button
            type="button"
            onClick={() => finish(false)}
            aria-label="Exit tour"
            className="-mt-1 -mr-1 p-1 text-muted hover:bg-lift hover:text-ink"
          >
            <X aria-hidden="true" className="h-4 w-4" />
          </button>
        </div>
        <h2 id="guide-tour-title" className="mt-1 text-base font-semibold tracking-tight text-ink">
          {step.title}
        </h2>
        <p id="guide-tour-body" className="mt-1.5 text-[13px] leading-relaxed text-ink-soft">
          {step.body}
        </p>
        <div className="guide-progress" aria-hidden="true">
          {steps.map((s, i) => (
            <span key={s.id} data-on={i <= index || undefined} />
          ))}
        </div>
        <div className="mt-3 flex items-center justify-between gap-2">
          <button
            type="button"
            onClick={() => finish(false)}
            className="text-xs font-medium text-muted underline-offset-2 hover:text-ink hover:underline"
          >
            Skip tour
          </button>
          <div className="flex items-center gap-1.5">
            {index > 0 && (
              <button
                type="button"
                onClick={() => go(-1)}
                className="inline-flex items-center gap-1 border border-line px-2.5 py-1.5 text-xs font-medium text-ink-soft hover:bg-lift"
              >
                <ArrowLeft aria-hidden="true" className="h-3.5 w-3.5" />
                Back
              </button>
            )}
            <button
              type="button"
              onClick={() => go(1)}
              className="inline-flex items-center gap-1 bg-accent px-3 py-1.5 text-xs font-semibold text-on-accent hover:bg-accent-hover"
            >
              {last ? "Finish" : "Next"}
              {!last && <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />}
            </button>
          </div>
        </div>
      </div>
    </div>,
    document.body,
  );
}
