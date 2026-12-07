import { useEffect, useState } from "react";
import { useLocalNotify } from "../context/LocalNotifyContext";

function formatElapsed(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  if (minutes === 0) {
    return `${seconds}s`;
  }
  return `${minutes}m ${seconds.toString().padStart(2, "0")}s`;
}

export function WarmupTrace() {
  const { warmupTrace } = useLocalNotify();
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (!warmupTrace || warmupTrace.status !== "running") {
      return;
    }
    const id = window.setInterval(() => setNow(Date.now()), 250);
    return () => window.clearInterval(id);
  }, [warmupTrace]);

  if (!warmupTrace) {
    return null;
  }

  const elapsed =
    warmupTrace.status === "running"
      ? now - warmupTrace.startedAt
      : warmupTrace.elapsedMs;

  return (
    <div
      role="log"
      aria-live="polite"
      aria-label="AI startup progress"
      className="w-full border border-line bg-canvas px-3 py-2 font-mono text-[11px] leading-relaxed text-ink-soft"
    >
      <p className="text-[10px] tracking-wide text-dim uppercase">
        {warmupTrace.status === "running"
          ? "Starting"
          : warmupTrace.status === "ok"
            ? "Ready"
            : "Startup failed"}
        {warmupTrace.model ? ` · ${warmupTrace.model}` : ""}
        <span className="ml-2 tabular-nums text-muted">{formatElapsed(elapsed)}</span>
      </p>
      <ol className="mt-1 space-y-0.5">
        {warmupTrace.lines.map((line, index) => (
          <li key={`${line.atMs}-${index}`}>
            <span className="text-dim tabular-nums">
              {formatElapsed(line.atMs)}
            </span>
            <span className="ml-2 text-ink-soft">{line.text}</span>
          </li>
        ))}
      </ol>
    </div>
  );
}
