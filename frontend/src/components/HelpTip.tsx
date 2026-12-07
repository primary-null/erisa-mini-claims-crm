import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { HelpCircle, X } from "lucide-react";
import { useGuide } from "../context/GuideContext";
import {
  GUIDE_AREA_LABELS,
  HELP_TOPICS,
  helpBody,
  type HelpTopicId,
  type HelpVars,
} from "../lib/guide";

/**
 * A "?" button that explains the thing next to it. Closed until clicked,
 * except for each area's first-visit tip, which opens itself once.
 */
export function HelpTip({
  topic,
  vars,
  className = "",
}: {
  topic: HelpTopicId;
  vars?: HelpVars;
  className?: string;
}) {
  const guide = useGuide();
  const instanceId = useId();
  const buttonRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const titleId = `${instanceId}-title`;
  const entry = HELP_TOPICS[topic];
  const open = guide?.openTip === instanceId;
  const firstVisit = open && guide?.autoTipInstance === instanceId;
  const claimAutoTip = guide?.claimAutoTip;
  const [otherTips, setOtherTips] = useState(0);

  useLayoutEffect(() => {
    if (firstVisit) setOtherTips(Math.max(0, document.querySelectorAll(".help-tip").length - 1));
  }, [firstVisit]);

  useEffect(() => {
    claimAutoTip?.(topic, instanceId);
  }, [claimAutoTip, topic, instanceId]);

  function close(returnFocus: boolean) {
    if (guide?.openTip === instanceId) guide.setOpenTip(null);
    if (returnFocus) buttonRef.current?.focus();
  }

  useLayoutEffect(() => {
    const panel = panelRef.current;
    const button = buttonRef.current;
    if (!open || !panel || !button) return;
    const host = button;
    const tip = panel;

    function place() {
      const rect = host.getBoundingClientRect();
      const { width, height } = tip.getBoundingClientRect();
      const left = Math.max(8, Math.min(rect.left - 12, window.innerWidth - width - 8));
      const below = rect.bottom + 8;
      const top =
        below + height + 8 <= window.innerHeight || rect.top - height - 8 < 8
          ? below
          : rect.top - height - 8;
      tip.style.left = `${left}px`;
      tip.style.top = `${top}px`;
    }

    function onPointerDown(event: PointerEvent) {
      const node = event.target;
      if (node instanceof Node && (host.contains(node) || tip.contains(node))) return;
      close(false);
    }

    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.stopPropagation();
        close(tip.contains(document.activeElement));
      }
    }

    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKey, true);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKey, true);
    };
    // close() only reads the latest guide state.
  }, [open]);

  // Outside the signed-in desk there is nothing to coordinate with.
  if (!guide) return null;

  return (
    <>
      <button
        ref={buttonRef}
        type="button"
        aria-label={`Help: ${entry.title}`}
        aria-expanded={open}
        aria-controls={open ? instanceId : undefined}
        data-first-visit={firstVisit || undefined}
        onClick={(event) => {
          event.stopPropagation();
          guide.setOpenTip(open ? null : instanceId);
          if (!open) window.setTimeout(() => panelRef.current?.focus(), 0);
        }}
        className={`help-tip ${className}`}
      >
        <HelpCircle aria-hidden="true" strokeWidth={2} className="h-3.5 w-3.5" />
      </button>
      {open &&
        createPortal(
          <div
            ref={panelRef}
            id={instanceId}
            role="dialog"
            aria-labelledby={titleId}
            tabIndex={-1}
            className="help-panel"
            data-first-visit={firstVisit || undefined}
            onClick={(event) => event.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <p className="kicker help-kicker">
                  {firstVisit ? `New here · ${GUIDE_AREA_LABELS[entry.area]}` : GUIDE_AREA_LABELS[entry.area]}
                </p>
                <h2 id={titleId} className="mt-0.5 text-sm font-semibold text-ink">
                  {entry.title}
                </h2>
              </div>
              <button
                type="button"
                aria-label="Close help"
                onClick={() => close(true)}
                className="-mt-1 -mr-1 p-1 text-muted hover:bg-lift hover:text-ink"
              >
                <X aria-hidden="true" className="h-4 w-4" />
              </button>
            </div>
            <p className="mt-2 text-[13px] leading-relaxed text-ink-soft">{helpBody(topic, vars)}</p>
            {firstVisit && (
              <div className="mt-3 flex items-center justify-between gap-3 border-t border-line pt-2.5">
                <p className="text-xs text-muted">
                  {otherTips > 0 ? (
                    <>
                      Other <span aria-hidden="true">?</span>
                      <span className="sr-only">help</span> icons on this page explain the rest.
                    </>
                  ) : (
                    "The Help menu has the tour and more tips."
                  )}
                </p>
                <button
                  type="button"
                  onClick={() => close(true)}
                  className="shrink-0 bg-accent px-2.5 py-1 text-xs font-semibold text-on-accent hover:bg-accent-hover"
                >
                  Got it
                </button>
              </div>
            )}
          </div>,
          document.body,
        )}
    </>
  );
}
