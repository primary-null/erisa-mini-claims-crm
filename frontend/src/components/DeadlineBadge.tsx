import { CheckCircle2 } from "lucide-react";
import { deadlineApplies, formatDate } from "../lib/format";
import type { DataQualityFlag } from "../types/api";
import { FlagList, flagTone } from "./FieldStamp";
import { useHoverMetric } from "./HoverMetric";

interface DeadlineBadgeProps {
  appealDeadline: string | null;
  daysUntil: number | null;
  status: string;
  needsDateCheck: boolean;
  showDate?: boolean;
  remainingOwedCents?: number;
  paidAmountCents?: number;
  /** Denial-received / deadline flags. Marked on this cell, not as chips. */
  flags?: DataQualityFlag[];
}

export function DeadlineBadge({
  appealDeadline,
  daysUntil,
  status,
  needsDateCheck,
  showDate = true,
  remainingOwedCents = 0,
  paidAmountCents = 0,
  flags = [],
}: DeadlineBadgeProps) {
  const flagged = flags.length > 0;
  const hover = useHoverMetric(flagged ? <FlagList flags={flags} /> : null);
  // A flagged deadline gets a top-left corner bracket in the flag tone and
  // explains itself on hover/focus.
  const flagMark = flagged
    ? `bracket bracket-tl bracket-${flagTone(flags)}`
    : "";
  const markProps = {
    ...hover.trigger,
    ...hover.description,
    tabIndex: flagged ? 0 : undefined,
    "data-flags": flagged ? flags.map((f) => f.code).join(" ") : undefined,
  };

  const isPaidClosed =
    status === "Paid" && paidAmountCents > 0 && remainingOwedCents === 0;
  if (status === "Denied - Final" || isPaidClosed) {
    return (
      <span
        {...markProps}
        className={`inline-flex items-center gap-1 py-0.5 pr-1 text-[11px] font-medium text-muted ${flagMark} ${flagged ? "pl-2" : ""}`}
      >
        <CheckCircle2 aria-hidden="true" className="h-3.5 w-3.5 text-dim" />
        <span>Closed</span>
        {hover.popover}
      </span>
    );
  }

  if (!deadlineApplies(status)) {
    return (
      <div className="inline-flex flex-col items-start gap-0.5">
        <span
          {...markProps}
          className={`mark-hairline py-px text-[11px] font-semibold tone-ok text-ok ${flagMark}`}
        >
          Appeal filed
          {hover.popover}
        </span>
        {showDate && appealDeadline && (
          <span className="pl-2 font-mono text-[10px] text-dim">
            Filing deadline {formatDate(appealDeadline)}
          </span>
        )}
      </div>
    );
  }

  if (needsDateCheck || !appealDeadline || daysUntil === null) {
    return (
      <span {...markProps} className="stamp bracket tone-warn">
        Needs Date Check
        {hover.popover}
      </span>
    );
  }

  let tone: string;
  let text: string;
  if (daysUntil < 0) {
    tone = "tone-critical text-critical";
    text = `Expired ${Math.abs(daysUntil)}d ago`;
  } else if (daysUntil <= 14) {
    tone = "tone-critical text-critical";
    text = daysUntil === 0 ? "Due today" : `${daysUntil}d left · Critical`;
  } else if (daysUntil <= 30) {
    tone = "tone-warn text-warn";
    text = `${daysUntil}d left · Urgent`;
  } else {
    tone = "tone-ok text-ok";
    text = `${daysUntil}d left`;
  }

  return (
    <div className="inline-flex flex-col items-start gap-0.5">
      <span
        {...markProps}
        className={`mark-hairline py-px text-[11px] font-semibold tabular-nums ${tone} ${flagMark}`}
      >
        {text}
        {hover.popover}
      </span>
      {showDate && (
        <span className="pl-2 font-mono text-[10px] text-dim">
          Due {formatDate(appealDeadline)}
        </span>
      )}
    </div>
  );
}
