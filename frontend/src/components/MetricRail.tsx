import type { ReactNode } from "react";
import { ChevronRight } from "lucide-react";
import { mergeHoverTrigger, useHoverMetric } from "./HoverMetric";

interface MetricRailItem {
  id: string;
  label: string;
  value: ReactNode;
  hint?: string;
  detail?: ReactNode;
  tone?: "default" | "critical" | "warn" | "ok" | "hold";
  emphasis?: "hero";
  onClick?: () => void;
}

function MetricCell({ item }: { item: MetricRailItem }) {
  const Tag = item.onClick ? "button" : "div";
  const hover = useHoverMetric(item.detail);
  return (
    <Tag
      type={item.onClick ? "button" : undefined}
      tabIndex={!item.onClick && item.detail ? 0 : undefined}
      className={`metric-cell metric-${item.tone ?? "default"} ${item.emphasis === "hero" ? "metric-hero" : ""} ${item.onClick ? "group metric-click" : ""}`}
      {...mergeHoverTrigger(hover.trigger, { onClick: item.onClick })}
      {...hover.description}
    >
      <div className="metric-label flex items-center justify-between gap-1">
        <span>{item.label}</span>
        {item.onClick ? (
          <ChevronRight
            aria-hidden="true"
            className="h-3.5 w-3.5 shrink-0 text-dim transition-transform group-hover:translate-x-0.5 group-hover:text-ink"
          />
        ) : null}
      </div>
      <div className="metric-value">{item.value}</div>
      {item.hint ? <div className="metric-hint">{item.hint}</div> : null}
      {hover.popover}
    </Tag>
  );
}

export function MetricRail({
  pairs,
  label,
  help,
  tourId,
  variant,
}: {
  pairs: { label: string; items: [MetricRailItem, MetricRailItem] }[];
  label: string;
  /** A "?" HelpTip shown in the rail's top-right corner. */
  help?: ReactNode;
  tourId?: string;
  variant?: "open";
}) {
  return (
    <section
      aria-label={label}
      className={`metric-rail ${variant === "open" ? "metric-rail--open" : ""}`}
      data-tour={tourId}
    >
      {help ? <div className="metric-rail-help">{help}</div> : null}
      {pairs.map((pair) => (
        <div key={pair.label} role="group" aria-label={pair.label} className="metric-pair">
          <div className="metric-pair-label kicker" aria-hidden="true">{pair.label}</div>
          {pair.items.map((item) => <MetricCell key={item.id} item={item} />)}
        </div>
      ))}
    </section>
  );
}
