import { DashboardPage } from "../pages/DashboardPage";
import { ImportPage } from "../pages/ImportPage";
import { WorkQueuePage } from "../pages/WorkQueuePage";
import {
  DESK_SURFACE_LABELS,
  type DeskLayout,
  type DeskSurface,
} from "../lib/deskPrefs";

function DeskPane({ surface }: { surface: DeskSurface }) {
  switch (surface) {
    case "dashboard":
      return <DashboardPage />;
    case "import":
      return <ImportPage />;
    default:
      return <WorkQueuePage />;
  }
}

export function SplitDesk({ layout }: { layout: DeskLayout }) {
  return (
    <div className="desk-split">
      {( ["left", "right"] as const).map((side) => {
        const surface = layout[side];
        return (
          <section
            key={side}
            aria-label={`${DESK_SURFACE_LABELS[surface]} pane`}
            className="desk-pane"
          >
            <p className="mb-3 stamp mark-hairline tone-muted">
              {side === "left" ? "Left" : "Right"} · {DESK_SURFACE_LABELS[surface]}
            </p>
            <DeskPane surface={surface} />
          </section>
        );
      })}
    </div>
  );
}
