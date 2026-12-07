import { useLocalNotify } from "../context/LocalNotifyContext";
import { WarmupTrace } from "./WarmupTrace";

type LocalRuntimeChipProps = {
  /** Operations-only. Analysts never see Warm up. */
  manualWarmup?: boolean;
};

/**
 * Local AI status for Settings / admin. Not a header chip.
 * Hardware and cache payloads stay off the screen.
 */
export function LocalRuntimeChip({ manualWarmup = false }: LocalRuntimeChipProps) {
  const { runtime, warming, warmup } = useLocalNotify();

  const configured = Boolean(runtime?.llm_configured);
  const reachable = runtime?.llm_reachable;
  const ollama = Boolean(runtime?.ollama_detected);
  const warmupRecommended = ollama && Boolean(runtime?.warmup_recommended);
  const model = runtime?.llm_model;
  const hosted = runtime?.provider === "zdr";
  const providerLabel = hosted ? "Hosted AI" : "Local AI";

  let toneClass: string;
  let statusLabel: string;

  if (!configured) {
    toneClass = "tone-dim";
    statusLabel = `${providerLabel} off`;
  } else if (reachable == null) {
    toneClass = "tone-dim";
    statusLabel = `${providerLabel} status unknown`;
  } else if (!reachable || warmupRecommended) {
    toneClass = "tone-warn";
    statusLabel = hosted ? "Hosted AI unavailable" : "Local AI idle";
  } else {
    toneClass = "tone-ok";
    statusLabel = model ? `${providerLabel} · ${model}` : `${providerLabel} ready`;
  }

  return (
    <div data-testid="local-runtime-chip" className="flex flex-col items-start gap-2">
      <p className={`stamp mark-hairline ${toneClass}`}>{statusLabel}</p>
      {configured && (!reachable || warmupRecommended) && model && (
        <p className="text-xs text-muted">Model: {model}</p>
      )}

      {configured && manualWarmup && ollama && (
        <div className="flex w-full max-w-xl flex-col items-start gap-2">
          <button
            type="button"
            onClick={() => void warmup()}
            disabled={warming}
            title={`Start ${model ?? "the selected model"} now (may take up to 90 seconds)`}
            className="border border-line bg-canvas px-2 py-1 text-[12px] font-medium text-ink-soft transition-colors hover:bg-lift hover:text-ink disabled:cursor-not-allowed disabled:opacity-50"
          >
            {warming ? "Starting…" : "Start model"}
          </button>
          <WarmupTrace />
        </div>
      )}

      {ollama && <p className="max-w-prose text-[13px] leading-snug text-muted">
        {manualWarmup
          ? "Local AI starts automatically after sign-in. Use this button only for admin testing."
          : "Local AI starts automatically after you sign in. No action is needed."}
      </p>}
    </div>
  );
}
