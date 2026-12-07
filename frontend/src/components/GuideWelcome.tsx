import { useEffect, useRef } from "react";
import { Compass } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { useGuide } from "../context/GuideContext";

/** First sign-in: offer the tour. "Not now" asks again next sign-in; "Skip" doesn't. */
export function GuideWelcome() {
  const guide = useGuide();
  const { user } = useAuth();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const startRef = useRef<HTMLButtonElement>(null);
  const open = guide?.welcomeOpen ?? false;
  const askedBefore = guide?.guide?.tour === "later";

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!open || !dialog) return;
    dialog.showModal();
    startRef.current?.focus();
    return () => dialog.close();
  }, [open]);

  if (!open || !guide) return null;
  const name = user?.name?.trim() ?? "";

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="guide-welcome-title"
      aria-describedby="guide-welcome-body"
      onCancel={(event) => {
        event.preventDefault();
        guide.postponeTour();
      }}
      className="desk-dialog guide-welcome m-auto w-[calc(100%-2rem)] max-w-md border border-line bg-surface p-0 text-ink shadow-xl backdrop:bg-ink/50"
    >
      <div className="guide-welcome-band" aria-hidden="true">
        <Compass strokeWidth={1.5} className="h-7 w-7" />
      </div>
      <div className="p-6 pt-5">
        <p className="kicker text-accent-fg">{askedBefore ? "Welcome back" : "First time on the desk"}</p>
        <h2 id="guide-welcome-title" className="mt-1 text-lg font-semibold tracking-tight text-ink">
          {name ? `Hi ${name}, want the quick tour?` : "Want the quick tour?"}
        </h2>
        <p id="guide-welcome-body" className="mt-2 text-sm leading-relaxed text-muted">
          About two minutes: the work queue, one claim, the dashboard and imports.
          Skip it if you'd rather explore. The tour stays in the{" "}
          <span className="font-medium text-ink-soft">Help</span> menu, and{" "}
          <span className="font-medium text-ink-soft">?</span> icons explain things as you go.
        </p>
        <div className="mt-5 flex flex-wrap items-center justify-end gap-2">
          <button
            type="button"
            onClick={guide.skipTour}
            className="mr-auto text-xs font-medium text-muted underline-offset-2 hover:text-ink hover:underline"
          >
            Skip, I'll explore
          </button>
          <button
            type="button"
            onClick={guide.postponeTour}
            className="border border-line px-3 py-2 text-sm font-medium text-ink-soft hover:bg-lift"
          >
            Not now
          </button>
          <button
            ref={startRef}
            type="button"
            onClick={guide.startTour}
            className="bg-accent px-3.5 py-2 text-sm font-semibold text-on-accent hover:bg-accent-hover"
          >
            Start the tour
          </button>
        </div>
      </div>
    </dialog>
  );
}
