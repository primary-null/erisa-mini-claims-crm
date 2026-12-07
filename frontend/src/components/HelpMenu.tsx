import { useEffect, useRef, useState } from "react";
import { HelpCircle, Lightbulb, X } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { useGuide } from "../context/GuideContext";
import { GUIDE_AREA_LABELS, tipOfTheDay, visibleTips, type TipTrick } from "../lib/guide";
import { isAdmin } from "../types/api";

function Keys({ keys }: { keys: string[] }) {
  return (
    <span className="flex shrink-0 items-center gap-1">
      {keys.map((key) => (
        <kbd key={key} className="guide-kbd">
          {key}
        </kbd>
      ))}
    </span>
  );
}

function TipsDialog({ tips, onClose }: { tips: TipTrick[]; onClose: () => void }) {
  const dialogRef = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    const trigger = document.activeElement;
    dialog.showModal();
    return () => {
      dialog.close();
      if (trigger instanceof HTMLElement) trigger.focus();
    };
  }, []);

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="tips-title"
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      className="desk-dialog m-auto max-h-[85dvh] w-[calc(100%-2rem)] max-w-lg overflow-y-auto border border-line bg-surface p-6 text-ink shadow-xl backdrop:bg-ink/50"
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="kicker text-accent-fg">Work faster</p>
          <h2 id="tips-title" className="mt-0.5 text-lg font-semibold tracking-tight text-ink">
            Tips &amp; tricks
          </h2>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close tips"
          className="p-1 text-muted hover:bg-lift hover:text-ink"
        >
          <X aria-hidden="true" className="h-5 w-5" />
        </button>
      </div>
      <ol className="guide-tips mt-4">
        {tips.map((tip) => (
          <li key={tip.id}>
            <div className="min-w-0">
              <p className="text-sm font-semibold text-ink">{tip.title}</p>
              <p className="mt-0.5 text-[13px] leading-relaxed text-muted">{tip.body}</p>
            </div>
            {tip.keys && <Keys keys={tip.keys} />}
          </li>
        ))}
      </ol>
    </dialog>
  );
}

/** Header "Help" menu: replay the tour, reopen this page's tip, browse tips & tricks. */
export function HelpMenu() {
  const guide = useGuide();
  const { user } = useAuth();
  const [open, setOpen] = useState(false);
  const [tipsOpen, setTipsOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const tips = visibleTips(isAdmin(user));
  const today = tipOfTheDay(tips);

  useEffect(() => {
    if (!open) return;
    const items = () =>
      Array.from(rootRef.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? []);
    items()[0]?.focus();

    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        setOpen(false);
        triggerRef.current?.focus();
        return;
      }
      if (!rootRef.current?.contains(document.activeElement)) return;
      const options = items();
      const index = options.indexOf(document.activeElement as HTMLElement);
      let next: number;
      switch (event.key) {
        case "ArrowDown": next = (index + 1) % options.length; break;
        case "ArrowUp": next = index <= 0 ? options.length - 1 : index - 1; break;
        case "Home": next = 0; break;
        case "End": next = options.length - 1; break;
        default: return;
      }
      event.preventDefault();
      options[next]?.focus();
    }

    function onPointer(event: MouseEvent) {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    }

    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onPointer);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onPointer);
    };
  }, [open]);

  if (!guide) return null;

  function choose(action: () => void) {
    setOpen(false);
    action();
  }

  const itemClass =
    "block w-full px-3 py-1.5 text-left text-[13px] text-ink-soft hover:bg-lift hover:text-ink focus-visible:bg-lift focus-visible:outline-none";

  return (
    <div
      ref={rootRef}
      className="relative"
      onBlur={(event) => {
        if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) {
          setOpen(false);
        }
      }}
    >
      <button
        ref={triggerRef}
        type="button"
        data-tour="nav-help"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label="Help"
        title="Help, tour and tips"
        onClick={() => setOpen((value) => !value)}
        className={[
          "inline-flex min-h-11 min-w-11 items-center justify-center gap-1 px-2 transition-colors hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent",
          open ? "text-ink" : "text-muted",
        ].join(" ")}
      >
        <HelpCircle aria-hidden="true" strokeWidth={1.75} className="h-4 w-4" />
        <span className="help-label text-[12px] font-medium">Help</span>
      </button>
      {open && (
        <div
          role="menu"
          aria-label="Help"
          className="absolute right-0 z-40 mt-1 w-72 border border-line bg-surface py-1 shadow-sm"
        >
          <button type="button" role="menuitem" className={itemClass} onClick={() => choose(guide.startTour)}>
            {guide.guide?.tour === "done" ? "Replay the tour" : "Take the tour"}
          </button>
          {guide.area && (
            <button type="button" role="menuitem" className={itemClass} onClick={() => choose(guide.showAreaTip)}>
              Show the {GUIDE_AREA_LABELS[guide.area]} tip
            </button>
          )}
          <button type="button" role="menuitem" className={itemClass} onClick={() => choose(() => setTipsOpen(true))}>
            Tips &amp; tricks
          </button>
          {today && (
            <div className="mt-1 border-t border-line px-3 pt-2 pb-1.5">
              <p className="kicker flex items-center gap-1 text-accent-fg">
                <Lightbulb aria-hidden="true" className="h-3 w-3" />
                Tip of the day
              </p>
              <p className="mt-1 text-xs font-semibold text-ink">{today.title}</p>
              <p className="mt-0.5 text-xs leading-relaxed text-muted">{today.body}</p>
            </div>
          )}
        </div>
      )}
      {tipsOpen && <TipsDialog tips={tips} onClose={() => setTipsOpen(false)} />}
    </div>
  );
}
