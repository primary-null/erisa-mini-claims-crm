import type { DataQualityFlag } from "../types/api";
import { useHoverMetric } from "./HoverMetric";

interface FlagBadgeProps {
  flag: DataQualityFlag;
}

/**
 * Fallback for flags that have no field on screen to sit on. Drawn as an
 * unfilled stamp with a top-left corner bracket, never a rounded chip.
 */
export function FlagBadge({ flag }: FlagBadgeProps) {
  const message = flag.message === flag.label ? null : flag.message;
  const hover = useHoverMetric(message);
  const tone =
    flag.severity === "error"
      ? "tone-critical"
      : flag.severity === "info"
        ? "tone-hold"
        : "tone-warn";

  return (
    <span
      {...hover.trigger}
      {...hover.description}
      tabIndex={message ? 0 : undefined}
      data-flag={flag.code}
      className={`stamp stamp-plain bracket bracket-tl ${tone}`}
    >
      {flag.label}
      {hover.popover}
    </span>
  );
}
