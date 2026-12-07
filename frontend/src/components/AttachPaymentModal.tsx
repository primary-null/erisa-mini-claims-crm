import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api, ApiError } from "../lib/api";
import { formatUsd, heldPaymentReason } from "../lib/format";
import type { AttachPaymentPayload, UnmatchedPayment } from "../types/api";

async function searchClaims(q: string) {
  const views = ["today", "exceptions", "closed", "expired"] as const;
  const results = await Promise.all(views.map((view) => api.listClaims({ view, q })));
  return [...new Map(results.flatMap((result) => result.items).map((claim) => [claim.id, claim])).values()];
}

/** Hold flags the analyst may attach past after an explicit confirmation. */
const CONFIRMABLE_HOLD_FLAGS = [
  "NEGATIVE_PAYMENT",
  "ZERO_PAYMENT",
  "MISSING_PAYMENT_REFERENCE",
  "AMBIGUOUS_PAYMENT_CORRECTION",
];
const DATE_HOLD_FLAG = "INVALID_PAYMENT_DATE";
const CONFLICT_HOLD_FLAG = "PAYMENT_REFERENCE_CONFLICT";
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

export function AttachPaymentModal({
  payment,
  onClose,
  onAttached,
}: {
  payment: UnmatchedPayment;
  onClose: () => void;
  onAttached: (claimId: number) => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [search, setSearch] = useState(payment.claim_number);
  const [query, setQuery] = useState(search.trim());
  const [selectedClaimId, setSelectedClaimId] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [confirmHeld, setConfirmHeld] = useState(false);
  const [realPaymentDate, setRealPaymentDate] = useState("");
  const currentSearch = search.trim();
  const holdFlags = payment.hold_flags;
  const isConflict = holdFlags.includes(CONFLICT_HOLD_FLAG);
  const confirmFlags = holdFlags.filter((flag) =>
    CONFIRMABLE_HOLD_FLAGS.includes(flag),
  );
  const needsDate = holdFlags.includes(DATE_HOLD_FLAG);
  const holdSatisfied =
    !isConflict &&
    (confirmFlags.length === 0 || confirmHeld) &&
    (!needsDate || ISO_DATE.test(realPaymentDate));

  useEffect(() => {
    const dialog = dialogRef.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(currentSearch), 250);
    return () => window.clearTimeout(timer);
  }, [currentSearch]);

  const claimsQuery = useQuery({
    queryKey: ["claims", "attach-payment", query],
    queryFn: () => searchClaims(query),
    enabled: query.length > 0 && query === currentSearch,
  });
  const attachMutation = useMutation({
    mutationFn: (payload: AttachPaymentPayload) =>
      api.attachPayment(payment.id, payload),
    onSuccess: (attached) => onAttached(attached.claim_id),
  });
  const claims = claimsQuery.data ?? [];
  const isSearching = currentSearch !== query || claimsQuery.isPending;
  const selectedClaim = claims.find((claim) => claim.id === selectedClaimId);
  const claimId = selectedClaim ? Number(selectedClaim.id) : null;
  const trimmedReason = reason.trim();
  const canAttach =
    claimId !== null &&
    Number.isSafeInteger(claimId) &&
    claimId > 0 &&
    trimmedReason.length > 0 &&
    holdSatisfied &&
    !isSearching &&
    !attachMutation.isPending;

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="attach-payment-title"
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
      <h2 id="attach-payment-title" className="text-lg font-semibold">
        Attach payment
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
          <dt className="text-muted">Claim #</dt>
          <dd>{payment.claim_number}</dd>
        </div>
        <div>
          <dt className="text-muted">Amount</dt>
          <dd>{formatUsd(payment.amount_cents)}</dd>
        </div>
      </dl>
      {holdFlags.length > 0 && (
        <div
          role="note"
          aria-label="Why this payment is held"
          className="mb-4 border border-warn bg-warn-soft px-3 py-2 text-sm"
        >
          <p className="font-medium">Held for review:</p>
          <ul className="list-disc pl-5">
            {holdFlags.map((flag) => (
              <li key={flag}>{heldPaymentReason([flag])}</li>
            ))}
          </ul>
          {isConflict && (
            <p className="mt-2">
              This reference was already imported with different details
              (hospital, claim, amount, or date), so this row cannot be
              attached. If it repeats the first payment, dismiss it as a
              duplicate. If it is a separate payment, dismiss this row and have
              the payer re-send it under its own reference. Re-sending the same
              reference does not clear this hold.
            </p>
          )}
        </div>
      )}
      <p className="mb-4 text-sm text-muted">
        This remittance may not match the claim's hospital. That is allowed.
        Pick the claim that should receive the cash.
      </p>
      <form
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          if (canAttach && claimId !== null) {
            attachMutation.mutate({
              claim_id: claimId,
              reason: trimmedReason,
              ...(confirmFlags.length > 0 ? { confirm_held: true } : {}),
              ...(needsDate ? { payment_date: realPaymentDate } : {}),
            });
          }
        }}
      >
        <fieldset disabled={attachMutation.isPending} className="min-w-0 space-y-2">
          <legend className="sr-only">Select a claim</legend>
          <label htmlFor="attach-claim-search" className="block text-sm font-medium">
            Search claims
          </label>
          <input
            id="attach-claim-search"
            type="search"
            value={search}
            onChange={(event) => {
              setSearch(event.target.value);
              setSelectedClaimId(null);
            }}
            className="w-full border border-line-strong bg-canvas px-3 py-2 text-sm focus-visible:outline-accent"
          />
          {!currentSearch ? (
            <p className="text-sm text-muted">Enter a claim number to search.</p>
          ) : isSearching ? (
            <p role="status" className="text-sm text-muted">Searching claims…</p>
          ) : claimsQuery.isError ? (
            <p role="alert" className="text-sm text-critical">
              Could not search claims.{" "}
              <button
                type="button"
                className="underline"
                onClick={() => void claimsQuery.refetch()}
              >
                Retry
              </button>
            </p>
          ) : claims.length === 0 ? (
            <p role="status" className="text-sm text-muted">No claims found.</p>
          ) : (
            <ul className="max-h-52 divide-y divide-line overflow-y-auto border border-line">
              {claims.map((claim) => (
                <li key={claim.id}>
                  <label className="flex cursor-pointer items-start gap-3 px-3 py-2 text-sm hover:bg-lift has-checked:bg-accent-soft">
                    <input
                      type="radio"
                      name="attach-claim"
                      checked={selectedClaimId === claim.id}
                      onChange={() => setSelectedClaimId(claim.id)}
                      className="mt-1 accent-accent"
                    />
                    <span>
                      <span className="block font-medium">
                        {claim.hospital_name} ({claim.account_id}) · #{claim.claim_number}
                      </span>
                      <span className="block text-muted">
                        {claim.status} · {formatUsd(claim.remaining_owed_cents)} remaining
                      </span>
                    </span>
                  </label>
                </li>
              ))}
            </ul>
          )}
        </fieldset>
        <label className="block text-sm font-medium">
          Reason (required)
          <textarea
            required
            rows={3}
            maxLength={512}
            value={reason}
            disabled={attachMutation.isPending}
            onChange={(event) => setReason(event.target.value)}
            className="mt-1 block w-full border border-line-strong bg-canvas px-3 py-2 focus-visible:outline-accent"
          />
        </label>
        {needsDate && (
          <label className="block text-sm font-medium">
            Real payment date (required)
            <input
              type="date"
              required
              value={realPaymentDate}
              disabled={attachMutation.isPending}
              onChange={(event) => setRealPaymentDate(event.target.value)}
              className="mt-1 block w-full border border-line-strong bg-canvas px-3 py-2 focus-visible:outline-accent"
            />
            <span className="mt-1 block text-xs font-normal text-muted">
              The file's date could not be read. The import date is only a
              placeholder; enter the date on the remittance.
            </span>
          </label>
        )}
        {confirmFlags.length > 0 && (
          <label className="flex items-start gap-2 text-sm">
            <input
              type="checkbox"
              checked={confirmHeld}
              disabled={attachMutation.isPending}
              onChange={(event) => setConfirmHeld(event.target.checked)}
              className="mt-1 accent-accent"
            />
            <span>
              I reviewed this held payment ({heldPaymentReason(confirmFlags)})
              and confirm it should count as verified cash on the chosen claim.
            </span>
          </label>
        )}
        {attachMutation.isError && (
          <p role="alert" className="text-sm text-critical">
            {attachMutation.error instanceof ApiError
              ? attachMutation.error.detail
              : "Could not attach the payment. Try again."}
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
            disabled={!canAttach}
            className="bg-accent px-3 py-2 text-sm font-semibold text-on-accent hover:bg-accent-hover disabled:opacity-50"
          >
            {attachMutation.isPending ? "Attaching…" : "Attach payment"}
          </button>
        </div>
      </form>
    </dialog>
  );
}
