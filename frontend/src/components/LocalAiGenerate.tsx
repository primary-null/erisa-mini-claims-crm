import { FileText, Loader2 } from "lucide-react";
import { useLocalNotify } from "../context/LocalNotifyContext";

type LocalAiGenerateProps = {
  label: string;
  className: string;
  pending: boolean;
  onGenerate: () => void;
};

export function LocalAiGenerate({
  label,
  className,
  pending,
  onGenerate,
}: LocalAiGenerateProps) {
  const { runtime } = useLocalNotify();

  return (
    <button
      type="button"
      onClick={() => onGenerate()}
      disabled={pending}
      aria-busy={pending}
      title={runtime?.llm_model ? `${label} using ${runtime.llm_model}` : undefined}
      className={className}
    >
      {pending ? (
        <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" />
      ) : (
        <FileText aria-hidden="true" strokeWidth={1.75} className="h-4 w-4" />
      )}
      <span>{pending ? "Generating summary…" : label}</span>
    </button>
  );
}
