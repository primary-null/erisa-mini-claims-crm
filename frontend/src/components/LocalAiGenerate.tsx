import { useState } from "react";
import { FileText, Loader2 } from "lucide-react";
import { useLocalNotify } from "../context/LocalNotifyContext";
import { WarmupTrace } from "./WarmupTrace";

type LocalAiGenerateProps = {
  label: string;
  className: string;
  pending: boolean;
  onGenerate: (prepareRuntime: () => Promise<void>) => void;
};

export function LocalAiGenerate({
  label,
  className,
  pending,
  onGenerate,
}: LocalAiGenerateProps) {
  const { runtime, warming, warmup, warmupTrace } = useLocalNotify();
  const [preparing, setPreparing] = useState(false);
  const hosted = runtime?.provider === "zdr";
  const needsWarmup = Boolean(
    !hosted && runtime?.llm_configured &&
      (!runtime.llm_reachable || runtime.warmup_recommended),
  );
  const busy = pending || preparing || (!hosted && warming);
  const showTrace = Boolean(
    !hosted && (preparing || warming || warmupTrace?.status === "running"),
  );

  async function prepareRuntime() {
    if (runtime?.llm_configured === false) {
      throw new Error(hosted ? "Hosted ZDR is unconfigured." : "Local AI is unconfigured.");
    }
    if (!needsWarmup) return;

    setPreparing(true);
    try {
      const result = await warmup();
      if (!result?.ok || !result.warm) {
        throw new Error("Local AI warm-up did not complete.");
      }
    } finally {
      setPreparing(false);
    }
  }

  return (
    <div className="flex min-w-0 flex-col items-stretch gap-2">
      <button
        type="button"
        onClick={() => onGenerate(prepareRuntime)}
        disabled={busy}
        aria-busy={busy}
        title={runtime?.llm_model ? `${label} using ${runtime.llm_model}` : undefined}
        className={className}
      >
        {busy ? (
          <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" />
        ) : (
          <FileText aria-hidden="true" strokeWidth={1.75} className="h-4 w-4" />
        )}
        <span>
          {preparing || (!hosted && warming)
            ? "Preparing summary…"
            : pending
              ? "Generating summary…"
              : label}
        </span>
      </button>
      {showTrace ? <WarmupTrace /> : null}
    </div>
  );
}
