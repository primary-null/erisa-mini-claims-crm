import { useState, type FormEvent } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  Building2,
  Calendar,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  CreditCard,
  FileText,
  History,
  Loader2,
  Mail,
  MessageSquare,
  Pencil,
  Phone,
  Shield,
  Sparkles,
  StickyNote,
} from 'lucide-react';
import { api, ApiError } from '../lib/api';
import {
  formatDate,
  formatDateTime,
  formatUsd,
  todayIsoDate,
} from '../lib/format';
import {
  ACTIVITY_TYPES,
  CLAIM_STATUSES,
  type ActivityItem,
  type ActivityType,
  type AiSummaryResponse,
} from '../types/api';
import { DeadlineBadge } from '../components/DeadlineBadge';
import { StatusBadge } from '../components/StatusBadge';
import { FlagBadge } from '../components/FlagBadge';
import { ReopenReasonModal } from '../components/ReopenReasonModal';

const ACTIVITY_TYPE_META: Record<
  ActivityType,
  { icon: typeof Phone; badgeClass: string }
> = {
  Call: {
    icon: Phone,
    badgeClass: 'bg-blue-50 text-blue-800 ring-blue-200',
  },
  Email: {
    icon: Mail,
    badgeClass: 'bg-indigo-50 text-indigo-800 ring-indigo-200',
  },
  Chat: {
    icon: MessageSquare,
    badgeClass: 'bg-teal-50 text-teal-800 ring-teal-200',
  },
  Note: {
    icon: StickyNote,
    badgeClass: 'bg-slate-100 text-slate-700 ring-slate-200',
  },
};

export function ClaimDetailPage() {
  const { id } = useParams<{ id: string }>();
  const claimId = id ?? '';
  const queryClient = useQueryClient();

  // Status update + Reopen Reason modal state
  const [pendingReopenStatus, setPendingReopenStatus] = useState<string | null>(
    null
  );
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);

  // New activity composer state
  const [newType, setNewType] = useState<ActivityType>('Call');
  const [newDate, setNewDate] = useState<string>(todayIsoDate());
  const [newNote, setNewNote] = useState('');
  const [composerError, setComposerError] = useState<string | null>(null);

  // AI Summary state
  const [aiSummary, setAiSummary] = useState<AiSummaryResponse | null>(null);
  const [aiError, setAiError] = useState<string | null>(null);

  const claimQuery = useQuery({
    queryKey: ['claim', claimId],
    queryFn: () => api.getClaim(claimId),
    enabled: Boolean(claimId),
  });

  const statusMutation = useMutation({
    mutationFn: ({ status, reason }: { status: string; reason?: string }) =>
      api.updateClaimStatus(claimId, { status, reason }),
    onSuccess: (updated) => {
      setPendingReopenStatus(null);
      setStatusError(null);
      setStatusMessage(`Status updated to ${updated.status}.`);
      void queryClient.invalidateQueries({ queryKey: ['claim', claimId] });
      void queryClient.invalidateQueries({ queryKey: ['claims'] });
      void queryClient.invalidateQueries({ queryKey: ['claims'] });
      void queryClient.invalidateQueries({ queryKey: ['dashboard'] });
    },
    onError: (err) => {
      const msg =
        err instanceof ApiError
          ? err.detail
          : 'Could not update claim status.';
      setStatusError(msg);
      setStatusMessage(null);
    },
  });

  const createActivityMutation = useMutation({
    mutationFn: () =>
      api.createActivity(claimId, {
        type: newType,
        note: newNote.trim(),
        activity_date: newDate || undefined,
      }),
    onSuccess: () => {
      setNewNote('');
      setComposerError(null);
      void queryClient.invalidateQueries({ queryKey: ['claim', claimId] });
    },
    onError: (err) => {
      setComposerError(
        err instanceof ApiError
          ? err.detail
          : 'Could not save activity. Please try again.'
      );
    },
  });

  const aiSummaryMutation = useMutation({
    mutationFn: () => api.generateClaimAiSummary(claimId),
    onSuccess: (res) => {
      setAiSummary(res);
      setAiError(null);
    },
    onError: (err) => {
      if (err instanceof ApiError) {
        setAiError(
          err.status === 503 || err.status === 502 || err.status === 0
            ? 'AI summary service is currently unavailable. You can continue working this claim normally and retry later.'
            : err.detail
        );
      } else {
        setAiError(
          'AI summary service is currently unavailable. Please try again shortly.'
        );
      }
    },
  });

  function handleStatusSelect(nextStatus: string) {
    const current = claimQuery.data?.status;
    if (!current || nextStatus === current) return;
    setStatusError(null);
    setStatusMessage(null);

    if (current === 'Denied - Final' && nextStatus !== 'Denied - Final') {
      setPendingReopenStatus(nextStatus);
      return;
    }

    if (
      nextStatus === 'Paid' &&
      claimQuery.data &&
      claimQuery.data.paid_amount_cents === 0
    ) {
      const confirmed = window.confirm(
        'Verified payments on this claim are $0.00. A claim is paid only when payer money arrives, not when a status or call note says it will. Mark as Paid anyway?'
      );
      if (!confirmed) return;
    }

    statusMutation.mutate({ status: nextStatus });
  }

  function handleConfirmReopen(reason: string) {
    if (!pendingReopenStatus) return;
    statusMutation.mutate({ status: pendingReopenStatus, reason });
  }

  function handleCreateActivity(e: FormEvent) {
    e.preventDefault();
    if (!newNote.trim()) {
      setComposerError('Please enter a brief note describing the activity.');
      return;
    }
    setComposerError(null);
    createActivityMutation.mutate();
  }

  if (claimQuery.isLoading) {
    return (
      <div className="space-y-6">
        <Link
          to="/work-queue"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-600 hover:text-slate-900"
        >
          <ArrowLeft className="h-4 w-4" />
          <span>Back to Work Queue</span>
        </Link>
        <div className="rounded-2xl border border-slate-200 bg-white p-8 shadow-xs">
          <div className="flex items-center gap-3 text-slate-600">
            <Loader2 className="h-5 w-5 animate-spin text-blue-800" />
            <span className="text-sm font-medium">Loading claim details…</span>
          </div>
        </div>
      </div>
    );
  }

  if (claimQuery.isError || !claimQuery.data) {
    return (
      <div className="space-y-6">
        <Link
          to="/work-queue"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-600 hover:text-slate-900"
        >
          <ArrowLeft className="h-4 w-4" />
          <span>Back to Work Queue</span>
        </Link>
        <div className="rounded-2xl border border-rose-200 bg-rose-50 p-6">
          <div className="flex items-start gap-3">
            <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-rose-600" />
            <div>
              <h2 className="text-base font-semibold text-rose-900">
                Unable to load claim
              </h2>
              <p className="mt-1 text-sm text-rose-800">
                {claimQuery.error instanceof ApiError
                  ? claimQuery.error.detail
                  : 'This claim could not be found or the server is unreachable.'}
              </p>
              <button
                type="button"
                onClick={() => void claimQuery.refetch()}
                className="mt-3 rounded-lg bg-rose-700 px-3.5 py-2 text-xs font-semibold text-white hover:bg-rose-800"
              >
                Retry
              </button>
            </div>
          </div>
        </div>
      </div>
    );
  }

  const claim = claimQuery.data;

  return (
    <div className="space-y-6">
      {/* Top Breadcrumb + Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <Link
            to="/work-queue"
            className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500 hover:text-blue-900"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            <span>Back to Work Queue</span>
          </Link>
          <div className="mt-2 flex flex-wrap items-center gap-3">
            <h1 className="text-2xl font-bold tracking-tight text-slate-900">
              Claim #{claim.normalized_claim_number}
            </h1>
            <StatusBadge status={claim.status} />
            {claim.patient_ref && (
              <span className="rounded-md bg-slate-100 px-2 py-0.5 font-mono text-xs text-slate-700">
                {claim.patient_ref}
              </span>
            )}
          </div>
          <div className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-slate-600">
            <span className="inline-flex items-center gap-1.5">
              <Building2 className="h-4 w-4 text-slate-400" />
              <strong className="font-medium text-slate-800">
                {claim.hospital_name}
              </strong>{' '}
              ({claim.account_id})
              {claim.hospital_city && claim.hospital_state
                ? ` · ${claim.hospital_city}, ${claim.hospital_state}`
                : ''}
            </span>
            <span>
              Payer:{' '}
              {claim.payer_name ? (
                <strong className="font-medium text-slate-800">
                  {claim.payer_name}
                </strong>
              ) : (
                <span className="font-medium text-amber-700">Missing payer</span>
              )}
            </span>
          </div>
        </div>

        {/* Status Control */}
        <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-2xs">
          <label
            htmlFor="claim-status-select"
            className="block text-xs font-semibold uppercase tracking-wide text-slate-500"
          >
            Claim Status
          </label>
          <div className="mt-1.5 flex items-center gap-2">
            <select
              id="claim-status-select"
              value={claim.status}
              disabled={statusMutation.isPending}
              onChange={(e) => handleStatusSelect(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-semibold text-slate-900 focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20 focus:outline-none disabled:opacity-60"
            >
              {CLAIM_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
            {statusMutation.isPending && (
              <Loader2 className="h-4 w-4 animate-spin text-blue-800" />
            )}
          </div>
          {claim.status === 'Denied - Final' && (
            <p className="mt-1.5 text-[11px] text-amber-700">
              Reopening requires a written reason.
            </p>
          )}
          {statusMessage && (
            <p className="mt-1.5 flex items-center gap-1 text-xs font-medium text-emerald-700">
              <CheckCircle2 className="h-3.5 w-3.5" />
              <span>{statusMessage}</span>
            </p>
          )}
          {statusError && !pendingReopenStatus && (
            <p className="mt-1.5 text-xs font-medium text-rose-700">
              {statusError}
            </p>
          )}
        </div>
      </div>

      {/* Financial Truth Bar */}
      <section
        aria-label="Financial truth bar"
        className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs"
      >
        <div className="grid divide-y divide-slate-200 sm:grid-cols-2 sm:divide-y-0 sm:divide-x lg:grid-cols-5">
          <div className="p-4">
            <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Billed
            </div>
            <div className="mt-1.5 text-xl font-bold tabular-nums text-slate-900">
              {formatUsd(claim.billed_amount_cents)}
            </div>
            <div className="mt-0.5 text-xs text-slate-500">
              DOS {formatDate(claim.date_of_service)}
            </div>
          </div>

          <div className="p-4">
            <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Expected
            </div>
            <div className="mt-1.5 text-xl font-bold tabular-nums text-slate-900">
              {formatUsd(claim.expected_amount_cents)}
            </div>
            <div className="mt-0.5 text-xs text-slate-500">
              {claim.denial_reason ?? 'Contracted expected recovery'}
            </div>
          </div>

          <div className="p-4">
            <div className="text-xs font-semibold uppercase tracking-wide text-emerald-700">
              Verified Paid
            </div>
            <div className="mt-1.5 text-xl font-bold tabular-nums text-emerald-700">
              {formatUsd(claim.paid_amount_cents)}
            </div>
            <div className="mt-0.5 text-xs text-slate-500">
              Matched payments only ({claim.payments.length})
            </div>
          </div>

          <div className="p-4">
            <div className="text-xs font-semibold uppercase tracking-wide text-blue-900">
              Remaining Owed
            </div>
            <div className="mt-1.5 text-xl font-bold tabular-nums text-slate-900">
              {formatUsd(claim.remaining_owed_cents)}
            </div>
            <div className="mt-0.5 text-xs text-slate-500">
              Expected minus verified paid
            </div>
          </div>

          <div className="p-4">
            <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Appeal Deadline
            </div>
            <div className="mt-1.5">
              <DeadlineBadge
                appealDeadline={claim.appeal_deadline}
                daysUntil={claim.days_until_deadline}
                status={claim.status}
                needsDateCheck={claim.needs_date_check}
              />
            </div>
            <div className="mt-1 text-[11px] text-slate-500">
              Denial rec&apos;d: {formatDate(claim.denial_received_date)}
            </div>
          </div>
        </div>

        {/* Data-Quality Alerts Bar */}
        {claim.flags.length > 0 && (
          <div className="border-t border-amber-200 bg-amber-50/70 px-4 py-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-amber-900">
                <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
                Data-Quality Alerts:
              </span>
              {claim.flags.map((flag) => (
                <FlagBadge key={flag.code} flag={flag} />
              ))}
            </div>
          </div>
        )}
      </section>

      {/* Main Two-Column Content */}
      <div className="grid gap-6 lg:grid-cols-12">
        {/* Left Main Column: Claim Facts + Activity Composer + Timeline */}
        <div className="space-y-6 lg:col-span-8">
          {/* Key Dates Strip */}
          <div className="grid gap-3 rounded-2xl border border-slate-200 bg-white p-4 text-xs shadow-xs sm:grid-cols-4">
            <div>
              <div className="font-medium text-slate-500">Date of Service</div>
              <div className="mt-0.5 font-semibold text-slate-900">
                {formatDate(claim.date_of_service)}
              </div>
            </div>
            <div>
              <div className="font-medium text-slate-500">Denial Date</div>
              <div className="mt-0.5 font-semibold text-slate-900">
                {formatDate(claim.denial_date)}
              </div>
            </div>
            <div>
              <div className="font-medium text-slate-500">Denial Received</div>
              <div className="mt-0.5 font-semibold text-slate-900">
                {formatDate(claim.denial_received_date)}
              </div>
            </div>
            <div>
              <div className="font-medium text-slate-500">Next Follow-up</div>
              <div className="mt-0.5 font-semibold text-slate-900">
                {formatDate(claim.next_follow_up)}
              </div>
            </div>
          </div>

          {/* Activity Composer */}
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
            <h2 className="text-base font-semibold text-slate-900">
              Log Activity
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Record payer calls, hospital emails, chats, or internal notes. Author is automatically stamped from your signed-in account.
            </p>

            <form onSubmit={handleCreateActivity} className="mt-4 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div
                  role="group"
                  aria-label="Activity type"
                  className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-1"
                >
                  {ACTIVITY_TYPES.map((type) => {
                    const Icon = ACTIVITY_TYPE_META[type].icon;
                    const active = newType === type;
                    return (
                      <button
                        key={type}
                        type="button"
                        onClick={() => setNewType(type)}
                        className={[
                          'inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-semibold transition-colors',
                          active
                            ? 'bg-white text-blue-900 shadow-2xs ring-1 ring-slate-200'
                            : 'text-slate-600 hover:text-slate-900',
                        ].join(' ')}
                      >
                        <Icon className="h-3.5 w-3.5" />
                        <span>{type}</span>
                      </button>
                    );
                  })}
                </div>

                <div className="flex items-center gap-2">
                  <label
                    htmlFor="new-activity-date"
                    className="text-xs font-medium text-slate-600"
                  >
                    Date
                  </label>
                  <input
                    id="new-activity-date"
                    type="date"
                    value={newDate}
                    onChange={(e) => setNewDate(e.target.value)}
                    className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20 focus:outline-none"
                  />
                </div>
              </div>

              <div>
                <label htmlFor="new-activity-note" className="sr-only">
                  Activity note
                </label>
                <textarea
                  id="new-activity-note"
                  rows={3}
                  value={newNote}
                  onChange={(e) => {
                    setNewNote(e.target.value);
                    if (composerError) setComposerError(null);
                  }}
                  placeholder={`Add details about this ${newType.toLowerCase()} (rep reference #, next steps, documents sent)…`}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20 focus:outline-none"
                />
              </div>

              {composerError && (
                <div className="flex items-center gap-2 text-xs font-medium text-rose-700">
                  <AlertCircle className="h-4 w-4 shrink-0" />
                  <span>{composerError}</span>
                </div>
              )}

              <div className="flex justify-end">
                <button
                  type="submit"
                  disabled={createActivityMutation.isPending}
                  className="inline-flex items-center gap-2 rounded-lg bg-blue-900 px-4 py-2 text-sm font-semibold text-white shadow-2xs transition-colors hover:bg-blue-800 disabled:opacity-60"
                >
                  {createActivityMutation.isPending && (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  )}
                  <span>Save {newType}</span>
                </button>
              </div>
            </form>
          </section>

          {/* Activity Timeline */}
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold text-slate-900">
                Activity Timeline
              </h2>
              <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-semibold text-slate-700 tabular-nums">
                {claim.activities.length}{' '}
                {claim.activities.length === 1 ? 'entry' : 'entries'}
              </span>
            </div>

            {claim.activities.length === 0 ? (
              <div className="mt-4 rounded-xl border border-dashed border-slate-200 bg-slate-50/70 p-6 text-center text-sm text-slate-500">
                No call logs or notes recorded on this claim yet. Use the form above to log your first touchpoint.
              </div>
            ) : (
              <ol className="mt-4 space-y-3">
                {claim.activities.map((activity) => (
                  <ActivityTimelineItem
                    key={activity.id}
                    activity={activity}
                    claimId={claimId}
                  />
                ))}
              </ol>
            )}
          </section>

          {/* Status Audit History (if present) */}
          {claim.status_history.length > 0 && (
            <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
              <div className="flex items-center gap-2">
                <History className="h-4 w-4 text-slate-500" />
                <h2 className="text-sm font-semibold text-slate-900">
                  Status Change History
                </h2>
              </div>
              <ul className="mt-3 divide-y divide-slate-100 text-xs">
                {claim.status_history.map((entry) => (
                  <li
                    key={entry.id}
                    className="flex flex-wrap items-start justify-between gap-2 py-2.5"
                  >
                    <div>
                      <span className="font-semibold text-slate-800">
                        {entry.from_status ? `${entry.from_status} → ` : ''}
                        {entry.to_status}
                      </span>
                      {entry.reason && (
                        <p className="mt-0.5 text-slate-600">
                          Reason: {entry.reason}
                        </p>
                      )}
                    </div>
                    <div className="text-right text-slate-500">
                      <div>{entry.changed_by}</div>
                      <div>{formatDateTime(entry.changed_at)}</div>
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>

        {/* Right Sidebar: Payments Ledger + AI Summary */}
        <aside className="space-y-6 lg:col-span-4">
          {/* Payments Ledger */}
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <CreditCard className="h-4 w-4 text-emerald-700" />
                <h2 className="text-base font-semibold text-slate-900">
                  Payments Ledger
                </h2>
              </div>
              <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-semibold text-emerald-800">
                Matched Only
              </span>
            </div>

            {claim.payments.length === 0 ? (
              <div className="mt-4 rounded-xl border border-dashed border-slate-200 bg-slate-50/70 p-4 text-center text-xs text-slate-500">
                No verified payments matched to this claim yet.
              </div>
            ) : (
              <div className="mt-4 space-y-2.5">
                {claim.payments.map((pmt) => (
                  <div
                    key={pmt.id}
                    className="flex items-center justify-between gap-3 rounded-xl border border-slate-100 bg-slate-50/80 px-3.5 py-2.5"
                  >
                    <div>
                      <div className="font-mono text-xs font-semibold text-slate-800">
                        {pmt.reference}
                      </div>
                      <div className="mt-0.5 flex items-center gap-1 text-[11px] text-slate-500">
                        <Calendar className="h-3 w-3" />
                        <span>{formatDate(pmt.payment_date)}</span>
                      </div>
                    </div>
                    <div className="text-sm font-bold tabular-nums text-emerald-700">
                      {formatUsd(pmt.amount_cents)}
                    </div>
                  </div>
                ))}
                <div className="flex items-center justify-between border-t border-slate-200 pt-3 text-sm">
                  <span className="font-semibold text-slate-700">
                    Total Verified Paid
                  </span>
                  <span className="font-bold tabular-nums text-emerald-700">
                    {formatUsd(claim.paid_amount_cents)}
                  </span>
                </div>
              </div>
            )}
          </section>

          {/* AI Claim Summary Card */}
          <section className="rounded-2xl border border-blue-200 bg-gradient-to-b from-blue-50/60 to-white p-5 shadow-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Sparkles className="h-4 w-4 text-blue-700" />
                <h2 className="text-base font-semibold text-slate-900">
                  AI Claim Summary
                </h2>
              </div>
              <span className="inline-flex items-center gap-1 rounded-full bg-white px-2.5 py-0.5 text-[11px] font-semibold text-blue-900 ring-1 ring-inset ring-blue-200">
                <Shield className="h-3 w-3 text-blue-700" />
                <span>PHI redacted · Read-only</span>
              </span>
            </div>

            <p className="mt-2 text-xs leading-relaxed text-slate-600">
              Generate a concise brief from claim facts and call notes. Patient identifiers are stripped before analysis and AI never modifies claim data.
            </p>

            <button
              type="button"
              onClick={() => aiSummaryMutation.mutate()}
              disabled={aiSummaryMutation.isPending}
              className="mt-4 inline-flex w-full items-center justify-center gap-2 rounded-lg bg-blue-900 px-4 py-2 text-sm font-semibold text-white shadow-2xs transition-colors hover:bg-blue-800 disabled:opacity-60"
            >
              {aiSummaryMutation.isPending ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  <span>Generating Summary…</span>
                </>
              ) : (
                <>
                  <Sparkles className="h-4 w-4" />
                  <span>
                    {aiSummary ? 'Regenerate Summary' : 'Generate Summary'}
                  </span>
                </>
              )}
            </button>

            {aiError && (
              <div
                role="alert"
                className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-3.5 text-xs text-amber-900"
              >
                <div className="flex items-start gap-2">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                  <div>
                    <div className="font-semibold">AI Summary Unavailable</div>
                    <p className="mt-0.5 leading-relaxed text-amber-800">
                      {aiError}
                    </p>
                  </div>
                </div>
              </div>
            )}

            {aiSummary && !aiSummaryMutation.isPending && (
              <div className="mt-4 space-y-3 rounded-xl border border-slate-200 bg-white p-4 text-sm text-slate-700">
                <div className="rounded-lg border border-emerald-100 bg-emerald-50/70 px-3 py-2 text-xs text-emerald-900">
                  <div className="font-semibold uppercase tracking-wide">
                    Ledger (not the model)
                  </div>
                  <p className="mt-1">
                    Status <strong>{claim.status}</strong>
                    {' · '}
                    verified paid {formatUsd(claim.paid_amount_cents)}
                    {' · '}
                    remaining {formatUsd(claim.remaining_owed_cents)}
                  </p>
                </div>
                {aiSummary.summary && (
                  <p className="leading-relaxed whitespace-pre-line">
                    {aiSummary.summary}
                  </p>
                )}

                {aiSummary.bullets.length > 0 && (
                  <div>
                    <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                      Key Takeaways
                    </div>
                    <ul className="mt-1.5 list-disc space-y-1 pl-4 text-xs leading-relaxed text-slate-700">
                      {aiSummary.bullets.map((bullet, idx) => (
                        <li key={idx}>{bullet}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {aiSummary.next_steps.length > 0 && (
                  <div>
                    <div className="text-xs font-semibold uppercase tracking-wide text-blue-800">
                      Suggested Next Steps
                    </div>
                    <ul className="mt-1.5 list-disc space-y-1 pl-4 text-xs leading-relaxed text-slate-700">
                      {aiSummary.next_steps.map((step, idx) => (
                        <li key={idx}>{step}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {(aiSummary.model || aiSummary.generated_at) && (
                  <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2.5 text-[11px] text-slate-400">
                    {aiSummary.model && <span>Model: {aiSummary.model}</span>}
                    {aiSummary.generated_at && (
                      <span>{formatDateTime(aiSummary.generated_at)}</span>
                    )}
                  </div>
                )}
              </div>
            )}
          </section>
        </aside>
      </div>

      {/* Required Reopen Reason Modal */}
      <ReopenReasonModal
        open={Boolean(pendingReopenStatus)}
        targetStatus={pendingReopenStatus ?? ''}
        isSubmitting={statusMutation.isPending}
        serverError={statusError}
        requireZeroCashAck={
          pendingReopenStatus === 'Paid' && claim.paid_amount_cents === 0
        }
        onCancel={() => {
          setPendingReopenStatus(null);
          setStatusError(null);
        }}
        onConfirm={handleConfirmReopen}
      />
    </div>
  );
}

function ActivityTimelineItem({
  activity,
  claimId,
}: {
  activity: ActivityItem;
  claimId: string;
}) {
  const queryClient = useQueryClient();
  const [isEditing, setIsEditing] = useState(false);
  const [showRevisions, setShowRevisions] = useState(false);
  const [editType, setEditType] = useState<ActivityType>(activity.type);
  const [editDate, setEditDate] = useState(activity.activity_date.slice(0, 10));
  const [editNote, setEditNote] = useState(activity.note);
  const [editReason, setEditReason] = useState('');
  const [editError, setEditError] = useState<string | null>(null);

  const editMutation = useMutation({
    mutationFn: () =>
      api.updateActivity(activity.id, {
        type: editType,
        note: editNote.trim(),
        activity_date: editDate || undefined,
        edit_reason: editReason.trim() || undefined,
      }),
    onSuccess: () => {
      setIsEditing(false);
      setEditReason('');
      setEditError(null);
      void queryClient.invalidateQueries({ queryKey: ['claim', claimId] });
    },
    onError: (err) => {
      setEditError(
        err instanceof ApiError ? err.detail : 'Failed to save changes.'
      );
    },
  });

  function startEdit() {
    setEditType(activity.type);
    setEditDate(activity.activity_date.slice(0, 10));
    setEditNote(activity.note);
    setEditReason('');
    setEditError(null);
    setIsEditing(true);
  }

  function handleSaveEdit(e: FormEvent) {
    e.preventDefault();
    if (!editNote.trim()) {
      setEditError('Activity note cannot be empty.');
      return;
    }
    editMutation.mutate();
  }

  const meta = ACTIVITY_TYPE_META[activity.type] ?? ACTIVITY_TYPE_META.Note;
  const Icon = meta.icon;

  return (
    <li className="rounded-xl border border-slate-200 bg-slate-50/50 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${meta.badgeClass}`}
          >
            <Icon className="h-3 w-3" />
            <span>{activity.type}</span>
          </span>
          <span className="text-xs font-semibold text-slate-800">
            {activity.author_name}
          </span>
          <span className="text-xs text-slate-400">·</span>
          <span className="text-xs text-slate-500">
            {formatDate(activity.activity_date)}
          </span>
          {activity.revisions.length > 0 && (
            <span className="rounded bg-slate-200/80 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-slate-600">
              Edited
            </span>
          )}
        </div>

        <div className="flex items-center gap-2">
          {activity.revisions.length > 0 && (
            <button
              type="button"
              onClick={() => setShowRevisions((prev) => !prev)}
              className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-slate-600 hover:bg-slate-200/60 hover:text-slate-900"
            >
              <History className="h-3.5 w-3.5" />
              <span>History ({activity.revisions.length})</span>
              {showRevisions ? (
                <ChevronUp className="h-3.5 w-3.5" />
              ) : (
                <ChevronDown className="h-3.5 w-3.5" />
              )}
            </button>
          )}
          {!isEditing && (
            <button
              type="button"
              onClick={startEdit}
              className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              <Pencil className="h-3 w-3" />
              <span>Edit</span>
            </button>
          )}
        </div>
      </div>

      {!isEditing ? (
        <p className="mt-2.5 text-sm leading-relaxed whitespace-pre-line text-slate-800">
          {activity.note}
        </p>
      ) : (
        <form
          onSubmit={handleSaveEdit}
          className="mt-3 space-y-3 rounded-xl border border-blue-200 bg-white p-3.5"
        >
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-medium text-slate-600">
                Type
              </label>
              <select
                value={editType}
                onChange={(e) => setEditType(e.target.value as ActivityType)}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-800 focus:border-blue-600 focus:outline-none"
              >
                {ACTIVITY_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600">
                Activity Date
              </label>
              <input
                type="date"
                value={editDate}
                onChange={(e) => setEditDate(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-blue-600 focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-600">
              Note
            </label>
            <textarea
              rows={3}
              value={editNote}
              onChange={(e) => setEditNote(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-blue-600 focus:outline-none"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-600">
              Reason for edit (optional, saved to revision history)
            </label>
            <input
              type="text"
              value={editReason}
              onChange={(e) => setEditReason(e.target.value)}
              placeholder="e.g., Added call reference number"
              className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none"
            />
          </div>

          {editError && (
            <p className="text-xs font-medium text-rose-700">{editError}</p>
          )}

          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={() => setIsEditing(false)}
              disabled={editMutation.isPending}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={editMutation.isPending}
              className="inline-flex items-center gap-1.5 rounded-lg bg-blue-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-800 disabled:opacity-60"
            >
              {editMutation.isPending && (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              )}
              <span>Save Revision</span>
            </button>
          </div>
        </form>
      )}

      {/* Revision History Disclosure */}
      {showRevisions && activity.revisions.length > 0 && (
        <div className="mt-3 rounded-xl border border-slate-200 bg-white p-3.5">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-700">
            <FileText className="h-3.5 w-3.5 text-slate-500" />
            <span>Revision History</span>
          </div>
          <ol className="mt-2.5 space-y-2.5 border-l-2 border-slate-200 pl-3">
            {activity.revisions.map((rev) => (
              <li key={rev.id} className="text-xs">
                <div className="flex flex-wrap items-center justify-between gap-1 text-[11px] text-slate-500">
                  <span>
                    Edited by{' '}
                    <strong className="font-semibold text-slate-700">
                      {rev.edited_by}
                    </strong>
                    {rev.previous_type ? ` · Was ${rev.previous_type}` : ''}
                  </span>
                  <span>{formatDateTime(rev.edited_at)}</span>
                </div>
                <p className="mt-1 rounded bg-slate-50 px-2.5 py-1.5 text-slate-600 line-through decoration-slate-400">
                  {rev.previous_note}
                </p>
                {rev.edit_reason && (
                  <p className="mt-1 text-[11px] text-slate-500">
                    Edit reason: {rev.edit_reason}
                  </p>
                )}
              </li>
            ))}
          </ol>
        </div>
      )}
    </li>
  );
}
