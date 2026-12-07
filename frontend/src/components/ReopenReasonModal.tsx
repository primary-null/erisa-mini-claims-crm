import { useEffect, useRef, useState, type FormEvent } from "react";
import { AlertTriangle, Loader2, X } from "lucide-react";

interface ReopenReasonModalProps {
  open: boolean;
  targetStatus: string;
  isSubmitting: boolean;
  serverError: string | null;
  requireZeroCashAck?: boolean;
  onCancel: () => void;
  onConfirm: (reason: string) => void;
}

export function ReopenReasonModal({
  open,
  targetStatus,
  isSubmitting,
  serverError,
  requireZeroCashAck = false,
  onCancel,
  onConfirm,
}: ReopenReasonModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const reasonRef = useRef<HTMLTextAreaElement>(null);
  const [reason, setReason] = useState("");
  const [zeroCashAck, setZeroCashAck] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setReason("");
      setZeroCashAck(false);
      setLocalError(null);
    }
  }, [open, targetStatus]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!open || !dialog) return;
    const trigger = document.activeElement;
    dialog.showModal();
    reasonRef.current?.focus();
    return () => {
      dialog.close();
      if (trigger instanceof HTMLElement) trigger.focus();
    };
  }, [open]);

  if (!open) return null;

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const trimmed = reason.trim();
    if (!trimmed) {
      setLocalError("A reopen reason is required when leaving Denied - Final.");
      return;
    }
    if (requireZeroCashAck && !zeroCashAck) {
      setLocalError(
        "Acknowledge that verified matched payments total $0.00 or less before marking Paid.",
      );
      return;
    }
    setLocalError(null);
    onConfirm(trimmed);
  }

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="reopen-modal-title"
      onKeyDown={(event) => {
        event.stopPropagation();
        if (event.key === "Escape") {
          event.preventDefault();
          if (!isSubmitting) onCancel();
        }
      }}
      onCancel={(event) => {
        event.preventDefault();
        if (!isSubmitting) onCancel();
      }}
      className="desk-dialog m-auto max-h-[90dvh] w-[calc(100%-2rem)] max-w-lg overflow-y-auto border border-line bg-surface p-6 text-ink shadow-xl backdrop:bg-ink/50 backdrop:backdrop-blur-xs"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center bg-warn-soft text-warn">
            <AlertTriangle aria-hidden="true" className="h-5 w-5" />
          </div>
          <div>
            <h2
              id="reopen-modal-title"
              className="text-base font-semibold text-ink"
            >
              Reopen Denied - Final Claim
            </h2>
            <p className="text-xs text-dim">
              Moving status to{" "}
              <span className="font-semibold text-ink-soft">
                {targetStatus}
              </span>
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={onCancel}
          disabled={isSubmitting}
          aria-label="Close modal"
          className=" p-1 text-dim hover:bg-lift hover:text-ink-soft"
        >
          <X aria-hidden="true" className="h-5 w-5" />
        </button>
      </div>

      <p className="mt-4 text-sm leading-relaxed text-muted">
        This claim is currently marked <strong>Denied - Final</strong>.
        Document why it is being reopened for the audit trail (for example,
        new payer EOB received, clerical coding correction, or escalated ERISA
        review).
      </p>

      <form onSubmit={handleSubmit} className="mt-4 space-y-4">
        <div>
          <label
            htmlFor="reopen-reason-input"
            className="block text-sm font-medium text-ink-soft"
          >
            Reopen reason <span className="text-critical">*</span>
          </label>
          <textarea
            id="reopen-reason-input"
            rows={3}
            required
            ref={reasonRef}
            value={reason}
            onChange={(e) => {
              setReason(e.target.value);
              if (localError) setLocalError(null);
            }}
            placeholder="Explain why this finalized denial is being reopened…"
            className="mt-1.5 w-full border border-line-strong bg-surface px-3 py-2 text-sm text-ink placeholder:text-dim focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none"
          />
          {requireZeroCashAck && (
            <label className="mt-3 flex items-start gap-2 text-sm text-ink-soft">
              <input
                type="checkbox"
                checked={zeroCashAck}
                onChange={(e) => {
                  setZeroCashAck(e.target.checked);
                  if (localError) setLocalError(null);
                }}
                className="mt-1 h-4 w-4 rounded border-line-strong text-accent-fg focus:ring-accent"
              />
              <span>
                Verified matched payments on this claim total{" "}
                <strong>$0.00 or less</strong>. A claim is paid only when payer money
                arrives. I still want to mark it Paid.
              </span>
            </label>
          )}
          {(localError || serverError) && (
            <p className="mt-1.5 text-xs font-medium text-critical">
              {localError ?? serverError}
            </p>
          )}
        </div>

        <div className="flex items-center justify-end gap-2.5 pt-2">
          <button
            type="button"
            onClick={onCancel}
            disabled={isSubmitting}
            className=" border border-line-strong bg-surface px-4 py-2 text-sm font-medium text-ink-soft hover:bg-lift disabled:opacity-60"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={isSubmitting}
            className="inline-flex items-center gap-2 bg-accent px-4 py-2 text-sm font-semibold text-on-accent hover:bg-accent-hover disabled:opacity-60"
          >
            {isSubmitting && <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" />}
            <span>Confirm Reopen</span>
          </button>
        </div>
      </form>
    </dialog>
  );
}
