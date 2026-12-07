import { AlertCircle, AlertTriangle, Info } from 'lucide-react';
import type { DataQualityFlag } from '../types/api';

interface FlagBadgeProps {
  flag: DataQualityFlag;
}

export function FlagBadge({ flag }: FlagBadgeProps) {
  const styles =
    flag.severity === 'error'
      ? 'bg-rose-50 text-rose-800 ring-rose-200'
      : flag.severity === 'info'
        ? 'bg-sky-50 text-sky-800 ring-sky-200'
        : 'bg-amber-50 text-amber-800 ring-amber-200';

  const Icon =
    flag.severity === 'error'
      ? AlertCircle
      : flag.severity === 'info'
        ? Info
        : AlertTriangle;

  return (
    <span
      title={flag.message ?? flag.label}
      className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${styles}`}
    >
      <Icon className="h-3 w-3 shrink-0" />
      <span>{flag.label}</span>
    </span>
  );
}
