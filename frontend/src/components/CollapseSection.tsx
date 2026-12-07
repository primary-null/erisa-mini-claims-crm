import { useEffect, useId, useState, type ReactNode } from "react";

export const COLLAPSE_OPEN_EVENT = "erisa-collapse-open";
import { ChevronDown } from "lucide-react";

const STORAGE_KEY = "erisa-collapse";

function readPreferences(): Record<string, boolean> {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "{}") ?? {};
  } catch {
    return {};
  }
}

export function CollapseSection({
  id,
  title,
  defaultOpen = false,
  openOn,
  action,
  className = "",
  children,
}: {
  id: string;
  title: ReactNode;
  defaultOpen?: boolean;
  openOn?: object | number | null;
  action?: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  const headerId = useId();
  const regionId = useId();
  const [choice, setChoice] = useState(() => ({
    open: readPreferences()[id],
    generation: openOn,
  }));
  const open = Boolean(openOn && openOn !== choice.generation) ||
    (typeof choice.open === "boolean" ? choice.open : defaultOpen);

  useEffect(() => {
    function onOpen(event: Event) {
      const detail = (event as CustomEvent<{ id?: string }>).detail;
      if (detail?.id !== id) return;
      setChoice({ open: true, generation: openOn });
      try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify({ ...readPreferences(), [id]: true }));
      } catch {
        /* ignore */
      }
    }
    window.addEventListener(COLLAPSE_OPEN_EVENT, onOpen);
    return () => window.removeEventListener(COLLAPSE_OPEN_EVENT, onOpen);
  }, [id, openOn]);

  function toggle() {
    setChoice({ open: !open, generation: openOn });
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify({ ...readPreferences(), [id]: !open }));
    } catch {
      // The current section still works when storage is unavailable.
    }
  }

  return (
    <section className={className}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <h2 className="min-w-0 flex-1">
          <button
            type="button"
            id={headerId}
            aria-expanded={open}
            aria-controls={regionId}
            onClick={toggle}
            className="flex w-full items-center justify-between gap-2 text-left text-sm font-semibold text-ink hover:text-accent-fg"
          >
            <span className="flex flex-wrap items-center gap-2">{title}</span>
            <ChevronDown
              aria-hidden="true"
              className={`h-4 w-4 shrink-0 text-muted transition-transform duration-150 ${open ? "rotate-180" : ""}`}
            />
          </button>
        </h2>
        {action}
      </div>
      <div id={regionId} role="region" aria-labelledby={headerId} hidden={!open} className="pt-3">
        {open && children}
      </div>
    </section>
  );
}
