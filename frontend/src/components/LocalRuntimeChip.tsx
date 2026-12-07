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
  const warmupRecommended = Boolean(runtime?.warmup_recommended);
  const model = runtime?.llm_model;
  const hosted = runtime?.provider === "zdr";
  const providerLabel = hosted ? "Hosted ZDR" : "Local AI";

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
    statusLabel = hosted ? "Hosted ZDR unreachable" : "Local AI cold";
  } else {
    toneClass = "tone-ok";
    statusLabel = model ? `${providerLabel} · ${model}` : `${providerLabel} ready`;
  }

  return (
    <div data-testid="local-runtime-chip" className="flex flex-col items-start gap-2">
      <p className={`stamp mark-hairline ${toneClass}`}>{statusLabel}</p>
      {configured && (!reachable || warmupRecommended) && model && (
        <p className="text-xs text-muted">Runtime model {model}</p>
      )}

      {configured && manualWarmup && !hosted && (
        <div className="flex w-full max-w-xl flex-col items-start gap-2">
          <button
            type="button"
            onClick={() => void warmup()}
            disabled={warming}
            title={`Load ${model ?? "the selected model"} into VRAM (can take ~90s on a compact GPU)`}
            className="border border-line bg-canvas px-2 py-1 text-[12px] font-medium text-ink-soft transition-colors hover:bg-lift hover:text-ink disabled:cursor-not-allowed disabled:opacity-50"
          >
            {warming ? "Warming…" : "Warm up"}
          </button>
          <WarmupTrace />
        </div>
      )}

      {!hosted && <p className="max-w-prose text-[13px] leading-snug text-muted">
        {manualWarmup
          ? "Desk users are primed automatically after sign-in. This button is for operations testing."
          : "The desk primes local AI after you sign in. You do not need to warm it up."}
      </p>}
    </div>
  );
}
