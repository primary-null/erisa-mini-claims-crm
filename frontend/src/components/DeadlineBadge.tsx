import { AlertTriangle, CalendarClock, CheckCircle2, Clock } from 'lucide-react';
import { formatDate } from '../lib/format';

interface DeadlineBadgeProps {
  appealDeadline: string | null;
  daysUntil: number | null;
  status: string;
  needsDateCheck: boolean;
  showDate?: boolean;
}

export function DeadlineBadge({
  appealDeadline,
  daysUntil,
  status,
  needsDateCheck,
  showDate = true,
}: DeadlineBadgeProps) {
  if (status === 'Paid' || status === 'Denied - Final') {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-600">
        <CheckCircle2 className="h-3.5 w-3.5 text-slate-500" />
        <span>Closed</span>
      </span>
    );
  }

  if (needsDateCheck || !appealDeadline || daysUntil === null) {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full bg-amber-50 px-2.5 py-1 text-xs font-semibold text-amber-800 ring-1 ring-inset ring-amber-200">
        <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
        <span>Needs Date Check</span>
      </span>
    );
  }

  if (daysUntil < 0) {
    return (
      <div className="inline-flex flex-col items-start gap-0.5">
        <span className="inline-flex items-center gap-1.5 rounded-full bg-rose-100 px-2.5 py-1 text-xs font-semibold text-rose-900 ring-1 ring-inset ring-rose-300">
          <Clock className="h-3.5 w-3.5 text-rose-700" />
          <span className="tabular-nums">Expired {Math.abs(daysUntil)}d ago</span>
        </span>
        {showDate && (
          <span className="pl-1 text-[11px] text-slate-500">
            Due {formatDate(appealDeadline)}
          </span>
        )}
      </div>
    );
  }

  if (daysUntil <= 14) {
    return (
      <div className="inline-flex flex-col items-start gap-0.5">
        <span className="inline-flex items-center gap-1.5 rounded-full bg-rose-50 px-2.5 py-1 text-xs font-semibold text-rose-800 ring-1 ring-inset ring-rose-200">
          <Clock className="h-3.5 w-3.5 text-rose-600" />
          <span className="tabular-nums">
            {daysUntil === 0 ? 'Due today' : `${daysUntil}d left · Critical`}
          </span>
        </span>
        {showDate && (
          <span className="pl-1 text-[11px] text-slate-500">
            Due {formatDate(appealDeadline)}
          </span>
        )}
      </div>
    );
  }

  if (daysUntil <= 30) {
    return (
      <div className="inline-flex flex-col items-start gap-0.5">
        <span className="inline-flex items-center gap-1.5 rounded-full bg-amber-50 px-2.5 py-1 text-xs font-semibold text-amber-800 ring-1 ring-inset ring-amber-200">
          <CalendarClock className="h-3.5 w-3.5 text-amber-600" />
          <span className="tabular-nums">{daysUntil}d left · Urgent</span>
        </span>
        {showDate && (
          <span className="pl-1 text-[11px] text-slate-500">
            Due {formatDate(appealDeadline)}
          </span>
        )}
      </div>
    );
  }

  return (
    <div className="inline-flex flex-col items-start gap-0.5">
      <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-800 ring-1 ring-inset ring-emerald-200">
        <CalendarClock className="h-3.5 w-3.5 text-emerald-600" />
        <span className="tabular-nums">{daysUntil}d left</span>
      </span>
      {showDate && (
        <span className="pl-1 text-[11px] text-slate-500">
          Due {formatDate(appealDeadline)}
        </span>
      )}
    </div>
  );
}
