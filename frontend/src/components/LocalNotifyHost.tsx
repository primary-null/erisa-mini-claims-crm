import { useEffect } from "react";
import { X } from "lucide-react";
import { useLocalNotify } from "../context/LocalNotifyContext";

export function LocalNotifyHost() {
  const { toasts, dismissToast, dismissAllToasts } = useLocalNotify();

  useEffect(() => {
    if (toasts.length === 0) {
      return;
    }

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        dismissAllToasts();
      }
    }

    window.addEventListener("keydown", handleKeyDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [toasts.length, dismissAllToasts]);

  if (toasts.length === 0) {
    return null;
  }

  return (
    <div
      aria-label="Local AI notifications"
      className="pointer-events-none fixed right-4 bottom-4 z-40 flex w-80 max-w-[calc(100vw-2rem)] flex-col gap-2"
    >
      {toasts.map((toast) => {
        const toneBorder =
          toast.tone === "ok"
            ? "border-l-2 border-l-ok"
            : toast.tone === "warn"
              ? "border-l-2 border-l-warn"
              : "border-l-2 border-l-accent";

        return (
          <div
            key={toast.id}
            role="status"
            aria-live="polite"
            className={`pointer-events-auto flex items-start justify-between gap-3 border border-line bg-surface px-3 py-2.5 text-[12px] text-ink shadow-sm ${toneBorder}`}
          >
            <span className="leading-snug">{toast.message}</span>
            <button
              type="button"
              onClick={() => dismissToast(toast.id)}
              aria-label="Dismiss notification"
              className="shrink-0 text-dim transition-colors hover:text-ink"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
        );
      })}
    </div>
  );
}
