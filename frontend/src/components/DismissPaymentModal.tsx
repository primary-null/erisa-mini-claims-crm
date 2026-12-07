import { useEffect, useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { api, ApiError } from "../lib/api";
import { formatDate, formatUsd, heldPaymentReason } from "../lib/format";
import type { DismissPaymentPayload, UnmatchedPayment } from "../types/api";

/**
 * Dismiss a quarantined payment as a confirmed duplicate. The row leaves the quarantine
 * list and totals and never counts as cash; the reason is kept in the audit log.
 */
export function DismissPaymentModal({
  payment,
  onClose,
  onDismissed,
}: {
  payment: UnmatchedPayment;
  onClose: () => void;
  onDismissed: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [reason, setReason] = useState("");
  const trimmedReason = reason.trim();

  useEffect(() => {
    const dialog = dialogRef.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);

  const dismissMutation = useMutation({
    mutationFn: (payload: DismissPaymentPayload) =>
      api.dismissPayment(payment.id, payload),
    onSuccess: () => onDismissed(),
  });
  const canDismiss = trimmedReason.length > 0 && !dismissMutation.isPending;

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="dismiss-payment-title"
      onKeyDown={(event) => {
        event.stopPropagation();
        if (event.key === "Escape") {
          event.preventDefault();
          onClose();
        }
      }}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      className="desk-dialog m-auto max-h-[90dvh] w-[calc(100%-2rem)] max-w-xl overflow-y-auto border border-line bg-surface p-5 text-ink shadow-xl backdrop:bg-canvas/80"
    >
      <h2 id="dismiss-payment-title" className="text-lg font-semibold">
        Dismiss as duplicate
      </h2>
      <dl className="my-4 grid grid-cols-2 gap-3 border-y border-line py-3 text-sm sm:grid-cols-4">
        <div>
          <dt className="text-muted">Reference</dt>
          <dd className="break-all">{payment.reference}</dd>
        </div>
        <div>
          <dt className="text-muted">Hospital ID</dt>
          <dd>{payment.account_id}</dd>
        </div>
        <div>
          <dt className="text-muted">Payment date</dt>
          <dd>{formatDate(payment.payment_date)}</dd>
        </div>
        <div>
          <dt className="text-muted">Amount</dt>
          <dd>{formatUsd(payment.amount_cents)}</dd>
        </div>
      </dl>
      <p className="mb-4 text-sm text-muted">
        Held because: {heldPaymentReason(payment.hold_flags)}. Dismiss it only
        if you confirmed it repeats a payment that is already recorded. It
        leaves the quarantine list and totals and never counts as cash. This is
        audited and cannot be undone here.
      </p>
      <form
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          if (canDismiss) dismissMutation.mutate({ reason: trimmedReason });
        }}
      >
        <label className="block text-sm font-medium">
          Reason (required)
          <textarea
            required
            rows={3}
            maxLength={512}
            value={reason}
            disabled={dismissMutation.isPending}
            placeholder="Which payment it repeats and how you confirmed it"
            onChange={(event) => setReason(event.target.value)}
            className="mt-1 block w-full border border-line-strong bg-canvas px-3 py-2 focus-visible:outline-accent"
          />
        </label>
        {dismissMutation.isError && (
          <p role="alert" className="text-sm text-critical">
            {dismissMutation.error instanceof ApiError
              ? dismissMutation.error.detail
              : "Could not dismiss the payment. Try again."}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            className="border border-line-strong px-3 py-2 text-sm hover:bg-lift"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={!canDismiss}
            className="border border-critical px-3 py-2 text-sm font-semibold text-critical hover:bg-critical-soft disabled:opacity-50"
          >
            {dismissMutation.isPending ? "Dismissing…" : "Dismiss payment"}
          </button>
        </div>
      </form>
    </dialog>
  );
}
