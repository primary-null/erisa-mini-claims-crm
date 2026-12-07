interface IdleTimeoutModalProps {
  open: boolean;
  remainingMs: number;
  idleLabel: string;
  onStay: () => void;
  onSignOut: () => void;
}

export function IdleTimeoutModal({
  open,
  remainingMs,
  idleLabel,
  onStay,
  onSignOut,
}: IdleTimeoutModalProps) {
  if (!open) return null;
  const seconds = Math.max(0, Math.ceil(remainingMs / 1000));

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-shade/40 px-4 desk-scrim"
      role="presentation"
    >
      <div
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="idle-timeout-title"
        aria-describedby="idle-timeout-copy"
        className="w-full max-w-md border border-line-strong bg-surface p-5 shadow-[0_24px_48px_var(--hover-shadow)] desk-rise"
      >
        <h2 id="idle-timeout-title" className="text-lg font-semibold text-ink">
          Are you still there?
        </h2>
        <p id="idle-timeout-copy" className="mt-2 text-sm text-muted">
          No activity for {idleLabel}. Signing out in{" "}
          <span className="font-mono tabular-nums text-ink">{seconds}s</span> so
          this claims session does not stay open on an idle browser.
        </p>
        <div className="mt-4 flex flex-wrap justify-end gap-2">
          <button
            type="button"
            onClick={onSignOut}
            className="border border-line bg-canvas px-3 py-1.5 text-sm text-ink-soft hover:bg-lift"
          >
            Sign out
          </button>
          <button
            type="button"
            onClick={onStay}
            className="border border-line-strong bg-accent px-3 py-1.5 text-sm font-medium text-on-accent hover:bg-accent-hover"
          >
            Stay signed in
          </button>
        </div>
      </div>
    </div>
  );
}
