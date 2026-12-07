import { useEffect, useMemo, useState, type KeyboardEvent } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { isAdmin } from "../types/api";

interface Destination {
  to: string;
  label: string;
  hint: string;
}

const DESK_DESTINATIONS: Destination[] = [
  { to: "/work-queue", label: "Work Queue", hint: "g q" },
  { to: "/dashboard", label: "Dashboard", hint: "g d" },
  { to: "/import", label: "Import", hint: "g i" },
  { to: "/settings", label: "Settings", hint: "g s" },
];

const ADMIN_DESTINATION: Destination = {
  to: "/admin",
  label: "Admin portal",
  hint: "",
};

export function CommandPalette({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const navigate = useNavigate();
  const { user } = useAuth();
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);

  const destinations = useMemo(() => {
    if (!isAdmin(user)) {
      return DESK_DESTINATIONS;
    }
    return [
      DESK_DESTINATIONS[0],
      DESK_DESTINATIONS[1],
      DESK_DESTINATIONS[2],
      ADMIN_DESTINATION,
      DESK_DESTINATIONS[3],
    ];
  }, [user]);

  const items = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) {
      return destinations;
    }
    return destinations.filter((item) => item.label.toLowerCase().includes(needle));
  }, [destinations, query]);

  useEffect(() => {
    if (!open) {
      return;
    }
    setQuery("");
    setActive(0);
  }, [open]);

  useEffect(() => {
    if (active > 0 && active >= items.length) {
      setActive(0);
    }
  }, [active, items.length]);

  if (!open) {
    return null;
  }

  function go(to: string) {
    onClose();
    navigate(to);
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      onClose();
      return;
    }
    if (event.key === "ArrowDown") {
      event.preventDefault();
      if (items.length === 0) {
        return;
      }
      setActive((index) => (index + 1) % items.length);
      return;
    }
    if (event.key === "ArrowUp") {
      event.preventDefault();
      if (items.length === 0) {
        return;
      }
      setActive((index) => (index - 1 + items.length) % items.length);
      return;
    }
    if (event.key === "Enter") {
      event.preventDefault();
      const item = items[active];
      if (item) {
        go(item.to);
      }
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-ink/40 px-4 pt-[12vh]"
      onMouseDown={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Command palette"
        className="w-full max-w-md border border-line bg-surface shadow-sm"
        onMouseDown={(event) => event.stopPropagation()}
        onKeyDown={onKeyDown}
      >
        <input
          autoFocus
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
            setActive(0);
          }}
          placeholder="Go to…"
          aria-label="Search destinations"
          aria-controls="command-palette-list"
          aria-activedescendant={
            items[active] ? `command-palette-item-${active}` : undefined
          }
          className="w-full border-b border-line bg-transparent px-3 py-2.5 text-[13px] text-ink outline-none placeholder:text-dim"
        />
        <div className="px-3 pt-2 pb-1">
          <div className="kicker">Go to</div>
        </div>
        <ul id="command-palette-list" role="listbox" aria-label="Go to" className="pb-2">
          {items.length === 0 ? (
            <li className="px-3 py-2 text-[13px] text-muted">No matches</li>
          ) : (
            items.map((item, index) => (
              <li key={item.to}>
                <button
                  id={`command-palette-item-${index}`}
                  type="button"
                  role="option"
                  aria-selected={index === active}
                  onMouseEnter={() => setActive(index)}
                  onClick={() => go(item.to)}
                  className={[
                    "flex w-full items-center justify-between px-3 py-1.5 text-left text-[13px]",
                    index === active ? "bg-lift text-ink" : "text-ink-soft",
                  ].join(" ")}
                >
                  <span>{item.label}</span>
                  {item.hint ? (
                    <span className="font-mono text-[10px] tracking-wide text-dim uppercase">
                      {item.hint}
                    </span>
                  ) : null}
                </button>
              </li>
            ))
          )}
        </ul>
      </div>
    </div>
  );
}
