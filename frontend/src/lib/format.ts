import type { DataQualityFlag } from "../types/api";

const usdFormatter = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

const usdCompactFormatter = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  notation: "compact",
  maximumFractionDigits: 1,
});

export function formatUsd(cents: number | null | undefined): string {
  if (cents === null || cents === undefined || Number.isNaN(cents)) {
    return "$0.00";
  }
  return usdFormatter.format(cents / 100);
}

export function formatUsdCompact(cents: number | null | undefined): string {
  if (cents === null || cents === undefined || Number.isNaN(cents)) {
    return "$0";
  }
  if (Math.abs(cents) < 100_000) {
    return usdFormatter.format(cents / 100);
  }
  return usdCompactFormatter.format(cents / 100);
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const trimmed = value.trim();
  if (!trimmed) return "—";

  // Handle pure YYYY-MM-DD safely without UTC off-by-one shift
  const isoDateMatch = /^(\d{4})-(\d{2})-(\d{2})$/.exec(trimmed);
  if (isoDateMatch) {
    const [, y, m, d] = isoDateMatch;
    const date = new Date(Number(y), Number(m) - 1, Number(d));
    return date.toLocaleDateString("en-US", {
      month: "short",
      day: "numeric",
      year: "numeric",
    });
  }

  const parsed = new Date(trimmed);
  if (Number.isNaN(parsed.getTime())) return trimmed;
  return parsed.toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

export function formatMonthLabel(monthKey: string): string {
  const match = /^(\d{4})-(\d{2})$/.exec(monthKey.trim());
  if (!match) return monthKey;
  const [, y, m] = match;
  const date = new Date(Number(y), Number(m) - 1, 1);
  return date.toLocaleDateString("en-US", { month: "short", year: "numeric" });
}

export function todayIsoDate(): string {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function computeDaysUntil(
  isoDate: string | null | undefined,
): number | null {
  if (!isoDate) return null;
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(isoDate.trim());
  if (!match) return null;
  const [, y, m, d] = match;
  const target = new Date(Number(y), Number(m) - 1, Number(d));
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const diffMs = target.getTime() - today.getTime();
  return Math.round(diffMs / 86_400_000);
}

const FLAG_LABELS: Record<
  string,
  { label: string; severity: "error" | "warning" | "info" }
> = {
  missing_denial_date: {
    label: "Missing denial received date",
    severity: "warning",
  },
  missing_denial_received_date: {
    label: "Missing denial received date",
    severity: "warning",
  },
  missing_or_invalid_denial_received_date: {
    label: "Missing or invalid denial received date",
    severity: "warning",
  },
  sentinel_denial_date: {
    label: "Placeholder date needs check",
    severity: "warning",
  },
  sentinel_date: { label: "Placeholder date needs check", severity: "warning" },
  invalid_denial_date: { label: "Invalid denial date", severity: "warning" },
  missing_deadline: { label: "Missing appeal deadline", severity: "warning" },
  missing_payer: { label: "Missing payer", severity: "warning" },
  denial_before_service: {
    label: "Denial before service date",
    severity: "error",
  },
  impossible_date_order: {
    label: "Denial date before date of service",
    severity: "error",
  },
  invalid_amount: { label: "Invalid amount", severity: "warning" },
  overpaid: { label: "Paid exceeds expected", severity: "info" },
  expected_exceeds_billed: {
    label: "Expected exceeds billed",
    severity: "warning",
  },
  duplicate_claim: { label: "Duplicate merged", severity: "info" },
  unmatched_payment: { label: "Unmatched payment", severity: "warning" },
  expired_appeal_window: { label: "Appeal window expired", severity: "error" },
  paid_without_status: { label: "Paid balance mismatch", severity: "warning" },
  paid_without_payment: {
    label: "Paid with $0 or less matched cash",
    severity: "warning",
  },
  paid_with_remaining_balance: {
    label: "Paid with remaining owed",
    severity: "warning",
  },
  fully_paid_still_open: {
    label: "Cash posted but still open",
    severity: "warning",
  },
  payment_on_final_denial: {
    label: "Cash on Denied - Final",
    severity: "warning",
  },
  status_mismatch: { label: "Status / payment mismatch", severity: "warning" },
  negative_payment: {
    label: "Negative amount (reversal or recoupment)",
    severity: "warning",
  },
  zero_payment: { label: "$0.00 payment", severity: "warning" },
  invalid_payment_date: {
    label: "Payment date unreadable (import date shown as placeholder)",
    severity: "warning",
  },
  missing_payment_reference: {
    label: "No payment reference",
    severity: "warning",
  },
  payment_reference_conflict: {
    label: "Reference already imported with different details",
    severity: "error",
  },
  ambiguous_payment_correction: {
    label: "May repeat an earlier payment (corrected re-send)",
    severity: "warning",
  },
};

export const NO_MATCHING_CLAIM_REASON =
  "No matching claim found for hospital + normalized claim number";

interface QuarantineKpis {
  unmatched_payments_count: number;
  unmatched_payments_cents: number;
  held_reversal_count: number;
  held_reversal_cents: number;
}

function reversalPhrase(count: number): string {
  return `${count} reversal${count === 1 ? "" : "s"}`;
}

/** Short KPI subtitle for the Quarantined card; mentions held reversals when any exist. */
export function quarantineHint(kpis: QuarantineKpis): string {
  const base = `${kpis.unmatched_payments_count} unmatched held`;
  return kpis.held_reversal_count > 0
    ? `${base} · incl. ${reversalPhrase(kpis.held_reversal_count)}`
    : base;
}

/** Longer KPI detail; the headline is the gross amount held, reversals counted as positive. */
export function quarantineDetail(kpis: QuarantineKpis): string {
  const base = `${formatUsd(kpis.unmatched_payments_cents)} held across ${kpis.unmatched_payments_count} unmatched payments.`;
  if (kpis.held_reversal_count === 0) return base;
  return `${base} Includes ${reversalPhrase(kpis.held_reversal_count)} totaling ${formatUsd(kpis.held_reversal_cents)}, counted as positive amounts so a reversal never lowers the total.`;
}

/** Why a quarantined payment is held: its hold flags, or no matching claim. */
/**
 * Marking a claim Paid needs an explicit acknowledgment when its net verified cash is
 * $0.00 or less. An attached reversal can make the net negative.
 */
export function needsZeroCashAck(paidAmountCents: number | null | undefined): boolean {
  return (paidAmountCents ?? 0) <= 0;
}

/**
 * Whether the 180-day appeal filing deadline still drives a claim's urgency. Once the
 * appeal is filed the deadline is met, so an Appealed claim is never urgent or expired.
 * Mirrors ``deadline_applies`` on the server.
 */
export function deadlineApplies(status: string): boolean {
  return status !== "Appealed";
}

export function heldPaymentReason(flags: readonly string[]): string {
  if (flags.length === 0) return NO_MATCHING_CLAIM_REASON;
  return flags.map((flag) => humanizeFlagCode(flag).label).join("; ");
}

export function humanizeFlagCode(code: string): DataQualityFlag {
  const normalized = code
    .trim()
    .toLowerCase()
    .replace(/[\s-]+/g, "_");
  const mapped = FLAG_LABELS[normalized];
  if (mapped) {
    return {
      code,
      label: mapped.label,
      severity: mapped.severity,
    };
  }
  const readable = code
    .replace(/[_-]+/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
  return {
    code,
    label: readable,
    severity: "warning",
  };
}

export function formatAiUnavailableMessage(
  status: number,
  detail: string,
  keepWorking: string,
): string {
  if (status === 0) return keepWorking;
  const line = detail.trim();
  if (status === 503 || status === 502) {
    if (!line) return keepWorking;
    if (line === keepWorking) return keepWorking;
    return `${line} ${keepWorking}`;
  }
  return line || keepWorking;
}

export function formatRoleLabel(role: string | null | undefined): string {
  if (!role) return "Analyst";
  if (role.toLowerCase() === "admin") return "Admin";
  if (role.toLowerCase() === "lead") return "Lead";
  if (role.toLowerCase() === "analyst") return "Claims Analyst";
  return role.replace(/[_-]+/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}
