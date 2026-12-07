interface StatusBadgeProps {
  status: string;
}

const STATUS_STYLES: Record<string, string> = {
  New: 'bg-sky-50 text-sky-800 ring-sky-200',
  'In Review': 'bg-indigo-50 text-indigo-800 ring-indigo-200',
  Appealed: 'bg-violet-50 text-violet-800 ring-violet-200',
  Paid: 'bg-emerald-50 text-emerald-800 ring-emerald-200',
  'Denied - Final': 'bg-rose-50 text-rose-800 ring-rose-200',
};

export function StatusBadge({ status }: StatusBadgeProps) {
  const classes =
    STATUS_STYLES[status] ?? 'bg-slate-100 text-slate-700 ring-slate-200';
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${classes}`}
    >
      {status}
    </span>
  );
}
