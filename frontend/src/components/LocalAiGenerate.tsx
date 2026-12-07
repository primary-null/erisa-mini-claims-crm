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
    !hosted && runtime?.llm_configured && runtime.warmup_recommended,
  );
  const busy = pending || preparing || (!hosted && warming);
  const showTrace = Boolean(
    !hosted && (preparing || warming || warmupTrace?.status === "running"),
  );

  async function prepareRuntime() {
    if (!needsWarmup) return;

    setPreparing(true);
    try {
      await warmup();
    } catch {
      // The generation endpoint reports any errors from the chat server.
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
