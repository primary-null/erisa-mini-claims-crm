import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { formatRoleLabel } from "../lib/format";
import { isAdmin } from "../types/api";

export function UserMenu() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) {
      return;
    }

    const items = () => Array.from(
      rootRef.current?.querySelectorAll<HTMLElement>('[role="menuitem"]:not(:disabled)') ?? [],
    );
    items()[0]?.focus();

    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        setOpen(false);
        triggerRef.current?.focus();
        return;
      }
      if (!rootRef.current?.contains(document.activeElement)) return;
      const options = items();
      const index = options.indexOf(document.activeElement as HTMLElement);
      if (!options.length) return;
      let next: number;
      switch (event.key) {
        case "ArrowDown": next = (index + 1) % options.length; break;
        case "ArrowUp": next = index <= 0 ? options.length - 1 : index - 1; break;
        case "Home": next = 0; break;
        case "End": next = options.length - 1; break;
        default: return;
      }
      event.preventDefault();
      options[next]?.focus();
    }

    function onPointer(event: MouseEvent) {
      if (!rootRef.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    }

    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onPointer);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onPointer);
    };
  }, [open]);

  if (!user) {
    return null;
  }

  async function handleSignOut() {
    setSigningOut(true);
    try {
      await logout();
      setOpen(false);
      navigate("/login", { replace: true });
    } finally {
      setSigningOut(false);
    }
  }

  const admin = isAdmin(user);

  return (
    <div
      ref={rootRef}
      className="relative"
      onBlur={(event) => {
        if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) {
          setOpen(false);
        }
      }}
    >
      <button
        ref={triggerRef}
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`${user.name}, ${formatRoleLabel(user.role)}`}
        onClick={() => setOpen((value) => !value)}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown" && !open) {
            event.preventDefault();
            setOpen(true);
          }
        }}
        className="group relative z-10 min-h-11 px-2 py-1 text-right focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
      >
        <div className="text-[13px] font-medium text-ink group-hover:text-accent">{user.name}</div>
        <div className="font-mono text-[10px] tracking-wide text-dim uppercase">
          {formatRoleLabel(user.role)}
        </div>
      </button>
      {open && (
        <div
          role="menu"
          aria-label="Account"
          className="absolute right-0 z-40 mt-1 min-w-40 border border-line bg-surface py-1 shadow-sm"
        >
          {admin && (
            <Link
              role="menuitem"
              tabIndex={-1}
              to="/admin"
              onClick={() => setOpen(false)}
              className="block px-3 py-1.5 text-[13px] text-ink-soft no-underline hover:bg-lift hover:text-ink"
            >
              Admin portal
            </Link>
          )}
          <Link
            role="menuitem"
            tabIndex={-1}
            to="/settings"
            onClick={() => setOpen(false)}
            className="block px-3 py-1.5 text-[13px] text-ink-soft no-underline hover:bg-lift hover:text-ink"
          >
            Settings
          </Link>
          <button
            type="button"
            role="menuitem"
            tabIndex={-1}
            onClick={() => void handleSignOut()}
            disabled={signingOut}
            className="block w-full px-3 py-1.5 text-left text-[13px] text-muted hover:bg-lift hover:text-ink disabled:opacity-60"
          >
            {signingOut ? "Signing out…" : "Sign out"}
          </button>
        </div>
      )}
    </div>
  );
}
