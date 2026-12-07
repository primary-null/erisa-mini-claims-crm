interface StatusBadgeProps {
  status: string;
  className?: string;
}

/**
 * Status as a desk mark, not a filled pill. The visible word is the status
 * itself, so screen readers hear it unchanged.
 *  - New: dim kicker with an ink top-left corner bracket.
 *  - In Review: quiet text on a muted left hairline.
 *  - Appealed: hold-tone corner brackets.
 *  - Paid: ok underline stamp.
 *  - Denied - Final: unfilled square critical stamp.
 */
const STATUS_MARKS: Record<string, string> = {
  New: "stamp bracket bracket-tl bracket-ink tone-dim",
  "In Review": "stamp mark-hairline tone-muted",
  Appealed: "stamp bracket tone-hold",
  Paid: "stamp stamp-rule tone-ok",
  "Denied - Final": "stamp stamp-frame tone-critical",
};

export function StatusBadge({ status, className = "" }: StatusBadgeProps) {
  const classes = STATUS_MARKS[status] ?? "stamp tone-muted";
  return (
    <span data-status={status} className={`${classes} ${className}`}>
      {status}
    </span>
  );
}
