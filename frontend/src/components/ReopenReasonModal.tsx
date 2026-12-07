import { useEffect, useState, type FormEvent } from 'react';
import { AlertTriangle, Loader2, X } from 'lucide-react';

interface ReopenReasonModalProps {
  open: boolean;
  targetStatus: string;
  isSubmitting: boolean;
  serverError: string | null;
  requireZeroCashAck?: boolean;
  onCancel: () => void;
  onConfirm: (reason: string) => void;
}

export function ReopenReasonModal({
  open,
  targetStatus,
  isSubmitting,
  serverError,
  requireZeroCashAck = false,
  onCancel,
  onConfirm,
}: ReopenReasonModalProps) {
  const [reason, setReason] = useState('');
  const [zeroCashAck, setZeroCashAck] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setReason('');
      setZeroCashAck(false);
      setLocalError(null);
    }
  }, [open, targetStatus]);

  if (!open) return null;

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const trimmed = reason.trim();
    if (!trimmed) {
      setLocalError('A reopen reason is required when leaving Denied - Final.');
      return;
    }
    if (requireZeroCashAck && !zeroCashAck) {
      setLocalError(
        'Acknowledge that verified matched payments are $0.00 before marking Paid.'
      );
      return;
    }
    setLocalError(null);
    onConfirm(trimmed);
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="reopen-modal-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs"
    >
      <div className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white p-6 shadow-xl">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-amber-50 text-amber-600">
              <AlertTriangle className="h-5 w-5" />
            </div>
            <div>
              <h2
                id="reopen-modal-title"
                className="text-base font-semibold text-slate-900"
              >
                Reopen Denied - Final Claim
              </h2>
              <p className="text-xs text-slate-500">
                Moving status to <span className="font-semibold text-slate-700">{targetStatus}</span>
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onCancel}
            disabled={isSubmitting}
            aria-label="Close modal"
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <p className="mt-4 text-sm leading-relaxed text-slate-600">
          This claim is currently marked <strong>Denied - Final</strong>. Document why it is being reopened for the audit trail (for example, new payer EOB received, clerical coding correction, or escalated ERISA review).
        </p>

        <form onSubmit={handleSubmit} className="mt-4 space-y-4">
          <div>
            <label
              htmlFor="reopen-reason-input"
              className="block text-sm font-medium text-slate-700"
            >
              Reopen reason <span className="text-rose-600">*</span>
            </label>
            <textarea
              id="reopen-reason-input"
              rows={3}
              required
              autoFocus
              value={reason}
              onChange={(e) => {
                setReason(e.target.value);
                if (localError) setLocalError(null);
              }}
              placeholder="Explain why this finalized denial is being reopened…"
              className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20 focus:outline-none"
            />
            {requireZeroCashAck && (
              <label className="mt-3 flex items-start gap-2 text-sm text-slate-700">
                <input
                  type="checkbox"
                  checked={zeroCashAck}
                  onChange={(e) => {
                    setZeroCashAck(e.target.checked);
                    if (localError) setLocalError(null);
                  }}
                  className="mt-1 h-4 w-4 rounded border-slate-300 text-blue-800 focus:ring-blue-600"
                />
                <span>
                  Verified matched payments on this claim are <strong>$0.00</strong>.
                  A claim is paid only when payer money arrives. I still want to mark it Paid.
                </span>
              </label>
            )}
            {(localError || serverError) && (
              <p className="mt-1.5 text-xs font-medium text-rose-700">
                {localError ?? serverError}
              </p>
            )}
          </div>

          <div className="flex items-center justify-end gap-2.5 pt-2">
            <button
              type="button"
              onClick={onCancel}
              disabled={isSubmitting}
              className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSubmitting}
              className="inline-flex items-center gap-2 rounded-lg bg-blue-900 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-60"
            >
              {isSubmitting && <Loader2 className="h-4 w-4 animate-spin" />}
              <span>Confirm Reopen</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
