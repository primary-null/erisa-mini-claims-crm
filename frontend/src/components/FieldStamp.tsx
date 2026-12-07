import { useState, type ReactNode } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Pin } from "lucide-react";
import { api, ApiError } from "../lib/api";
import type { ClaimDetail, DataQualityFlag } from "../types/api";
import { useHoverMetric } from "./HoverMetric";

/**
 * Desk marks: a data-quality flag is drawn on the field it describes
 * (bracket + short stamp), not as a chip beside the claim number.
 */

export type FlagField =
  | "dates"
  | "deadline"
  | "payer"
  | "paid"
  | "expected"
  | "other";

export type MarkTone = "critical" | "warn" | "hold";

const FLAG_FIELDS: Record<string, { field: FlagField; stamp: string }> = {
  impossible_date_order: { field: "dates", stamp: "date order" },
  denial_before_service: { field: "dates", stamp: "date order" },
  invalid_denial_date: { field: "dates", stamp: "denial date" },

  missing_or_invalid_denial_received_date: { field: "deadline", stamp: "rec'd date" },
  missing_denial_received_date: { field: "deadline", stamp: "rec'd date" },
  missing_denial_date: { field: "deadline", stamp: "rec'd date" },
  sentinel_denial_date: { field: "deadline", stamp: "placeholder" },
  sentinel_date: { field: "deadline", stamp: "placeholder" },
  missing_deadline: { field: "deadline", stamp: "no deadline" },
  expired_appeal_window: { field: "deadline", stamp: "expired" },

  missing_payer: { field: "payer", stamp: "no payer" },

  invalid_amount: { field: "expected", stamp: "amount" },
  expected_exceeds_billed: { field: "expected", stamp: "exp > billed" },

  paid_without_payment: { field: "paid", stamp: "≤$0 cash" },
  paid_with_remaining_balance: { field: "paid", stamp: "balance open" },
  fully_paid_still_open: { field: "paid", stamp: "still open" },
  overpaid: { field: "paid", stamp: "overpaid" },
  paid_without_status: { field: "paid", stamp: "cash / status" },
  status_mismatch: { field: "paid", stamp: "cash / status" },
  payment_on_final_denial: { field: "paid", stamp: "cash on final" },
};

function flagKey(code: string): string {
  return code.trim().toLowerCase().replace(/[\s-]+/g, "_");
}

export function flagField(flag: DataQualityFlag): FlagField {
  return FLAG_FIELDS[flagKey(flag.code)]?.field ?? "other";
}

export function flagStamp(flag: DataQualityFlag): string {
  return FLAG_FIELDS[flagKey(flag.code)]?.stamp ?? flag.label;
}

export type FlagsByField = Record<FlagField, DataQualityFlag[]>;

export function partitionFlags(flags: DataQualityFlag[]): FlagsByField {
  const out: FlagsByField = {
    dates: [],
    deadline: [],
    payer: [],
    paid: [],
    expected: [],
    other: [],
  };
  for (const flag of flags) {
    out[flagField(flag)].push(flag);
  }
  return out;
}

export function flagTone(flags: DataQualityFlag[]): MarkTone {
  if (flags.some((f) => f.severity === "error")) return "critical";
  if (flags.some((f) => f.severity === "warning")) return "warn";
  return "hold";
}

/** Short stamp text for a group: first flag's stamp, plus a count. */
export function stampText(flags: DataQualityFlag[]): string {
  if (flags.length === 0) return "";
  const unique = Array.from(new Set(flags.map(flagStamp)));
  return unique.length > 1 ? `${unique[0]} +${unique.length - 1}` : unique[0];
}

/** Full FLAG_LABELS wording for hover / accessible description. */
export function FlagList({ flags }: { flags: DataQualityFlag[] }) {
  return (
    <ul className="space-y-0.5">
      {flags.map((flag) => (
        <li key={flag.code}>
          <span className="font-semibold">{flag.label}</span>
          {flag.message && flag.message !== flag.label ? (
            <span className="text-muted"> — {flag.message}</span>
          ) : null}
        </li>
      ))}
    </ul>
  );
}

interface FieldStampProps {
  /** Flags that describe this field. Empty renders the children untouched. */
  flags: DataQualityFlag[];
  children: ReactNode;
  /** Override the short stamp text (defaults to the flag group's stamp). */
  label?: string;
  className?: string;
  /**
   * false when the enclosing cell already has a hover that lists these
   * flags; the bracket then draws without a second tooltip.
   */
  describe?: boolean;
}

/**
 * L-brackets the field value in the flag tone and rides a short stamp after
 * it. Hover/focus explains every flag in full.
 */
export function FieldStamp({
  flags,
  children,
  label,
  className = "",
  describe = true,
}: FieldStampProps) {
  const flagged = flags.length > 0;
  const hover = useHoverMetric(
    flagged && describe ? <FlagList flags={flags} /> : null,
  );

  if (!flagged) return <>{children}</>;

  const tone = flagTone(flags);
  return (
    <span
      {...hover.trigger}
      {...hover.description}
      tabIndex={describe ? 0 : undefined}
      data-flags={flags.map((f) => f.code).join(" ")}
      className={`bracket field-bracket tone-${tone} ${className}`}
    >
      {children}
      <span className="field-stamp-label">{label ?? stampText(flags)}</span>
      {hover.popover}
    </span>
  );
}

interface PinButtonProps {
  claimId: string;
  pinned: boolean;
  className?: string;
}

/**
 * Desk pin. Stops click propagation so a work-queue row still opens only
 * when the row (not the pin) is clicked.
 */
export function PinButton({ claimId, pinned, className = "" }: PinButtonProps) {
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);

  const mutation = useMutation({
    mutationFn: (next: boolean) =>
      next ? api.pinClaim(claimId) : api.unpinClaim(claimId),
    onSuccess: (res, next) => {
      setError(null);
      const value = typeof res?.pinned === "boolean" ? res.pinned : next;
      queryClient.setQueryData<ClaimDetail>(["claim", claimId], (old) =>
        old ? { ...old, pinned: value } : old,
      );
      void queryClient.invalidateQueries({ queryKey: ["claims"] });
    },
    onError: (err) => {
      setError(
        err instanceof ApiError ? err.detail : "Could not update the pin.",
      );
    },
  });

  const shown = mutation.isPending ? Boolean(mutation.variables) : pinned;
  const label = shown ? "Unpin claim" : "Pin claim";

  return (
    <span className={`inline-flex items-center gap-1 ${className}`}>
      <button
        type="button"
        aria-label={label}
        title={error ? `${label} — ${error}` : label}
        data-pinned={shown}
        disabled={mutation.isPending}
        onClick={(event) => {
          event.stopPropagation();
          setError(null);
          mutation.mutate(!shown);
        }}
        className="pin-toggle"
      >
        <Pin
          aria-hidden="true"
          className="h-3.5 w-3.5"
          fill={shown ? "currentColor" : "none"}
        />
      </button>
      {error && (
        <span role="alert" title={error} className="stamp tone-critical">
          Pin not saved
        </span>
      )}
    </span>
  );
}
