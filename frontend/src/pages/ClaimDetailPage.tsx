import { CollapseSection } from "../components/CollapseSection";
import { LocalAiGenerate } from "../components/LocalAiGenerate";
import { useHoverMetric } from "../components/HoverMetric";
import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  FileDiff,
  FileText,
  History,
  Hospital,
  Loader2,
  Mail,
  MessageSquare,
  OctagonAlert,
  Pencil,
  Phone,
  ReceiptText,
  ShieldCheck,
  StickyNote,
} from "lucide-react";
import { api, ApiError } from "../lib/api";
import {
  formatAiUnavailableMessage,
  formatDate,
  formatDateTime,
  formatUsd,
  needsZeroCashAck,
  todayIsoDate,
} from "../lib/format";
import {
  ACTIVITY_TYPES,
  CLAIM_STATUSES,
  type ActivityItem,
  type ActivityType,
  type AiSummaryResponse,
  type ClaimDetail,
  type DataQualityFlag,
  isPinned,
} from "../types/api";
import { DeadlineBadge } from "../components/DeadlineBadge";
import { StatusBadge } from "../components/StatusBadge";
import { FlagBadge } from "../components/FlagBadge";
import {
  FieldStamp,
  FlagList,
  PinButton,
  partitionFlags,
} from "../components/FieldStamp";
import { ReopenReasonModal } from "../components/ReopenReasonModal";
import { ReachPayer } from "../components/ReachPayer";
import { HelpTip } from "../components/HelpTip";
import { forgetSessionPlaceIfPath } from "../lib/sessionPlace";

const ACTIVITY_TYPE_META: Record<
  ActivityType,
  { icon: typeof Phone; badgeClass: string }
> = {
  Call: {
    icon: Phone,
    badgeClass: "bg-accent-soft text-accent-fg ring-accent/30",
  },
  Email: {
    icon: Mail,
    badgeClass: "bg-hold-soft text-ink ring-line",
  },
  Chat: {
    icon: MessageSquare,
    badgeClass: "bg-ok-soft text-ok ring-ok/30",
  },
  Note: {
    icon: StickyNote,
    badgeClass: "bg-lift text-ink-soft ring-line",
  },
};

export function ClaimDetailPage() {
  const { id } = useParams<{ id: string }>();
  const claimId = id ?? "";
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  // Status update + Reopen Reason modal state
  const [pendingReopenStatus, setPendingReopenStatus] = useState<string | null>(
    null,
  );
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);

  // New activity composer state
  const [newType, setNewType] = useState<ActivityType>("Call");
  const [newDate, setNewDate] = useState<string>(todayIsoDate());
  const [newNote, setNewNote] = useState("");
  const [composerError, setComposerError] = useState<string | null>(null);

  // AI Summary state
  const [aiSummary, setAiSummary] = useState<AiSummaryResponse | null>(null);
  const [aiError, setAiError] = useState<string | null>(null);

  const claimQuery = useQuery({
    queryKey: ["claim", claimId],
    queryFn: () => api.getClaim(claimId),
    enabled: Boolean(claimId),
  });

  useEffect(() => {
    const err = claimQuery.error;
    if (!(err instanceof ApiError) || err.status !== 404 || !claimId) return;
    forgetSessionPlaceIfPath(`/claims/${claimId}`);
    navigate("/work-queue", { replace: true });
  }, [claimQuery.error, claimId, navigate]);

  const statusMutation = useMutation({
    mutationFn: ({
      status,
      reason,
      confirm_zero_cash,
    }: {
      status: string;
      reason?: string;
      confirm_zero_cash?: boolean;
    }) =>
      api.updateClaimStatus(claimId, {
        status,
        reason,
        confirm_zero_cash,
        expected_version: claimQuery.data?.version,
      }),
    onSuccess: (updated) => {
      setPendingReopenStatus(null);
      setStatusError(null);
      setStatusMessage(`Status updated to ${updated.status}.`);
      void queryClient.invalidateQueries({ queryKey: ["claim", claimId] });
      void queryClient.invalidateQueries({ queryKey: ["claims"] });
      void queryClient.invalidateQueries({ queryKey: ["dashboard"] });
    },
    onError: (err) => {
      const msg =
        err instanceof ApiError ? err.detail : "Could not update claim status.";
      setStatusError(msg);
      setStatusMessage(null);
      if (err instanceof ApiError && err.status === 409) {
        void queryClient.invalidateQueries({ queryKey: ["claim", claimId] });
      }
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
      setNewNote("");
      setComposerError(null);
      void queryClient.invalidateQueries({ queryKey: ["claim", claimId] });
    },
    onError: (err) => {
      setComposerError(
        err instanceof ApiError
          ? err.detail
          : "Could not save activity. Please try again.",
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
      const keepWorking =
        "You can keep working this claim and try the summary again later.";
      if (err instanceof ApiError) {
        setAiError(
          formatAiUnavailableMessage(err.status, err.detail, keepWorking),
        );
      } else {
        setAiError(keepWorking);
      }
    },
  });

  function handleStatusSelect(nextStatus: string) {
    const current = claimQuery.data?.status;
    if (!current || nextStatus === current) return;
    setStatusError(null);
    setStatusMessage(null);

    const zeroCash =
      nextStatus === "Paid" && needsZeroCashAck(claimQuery.data?.paid_amount_cents);
    if (zeroCash) {
      const confirmed = window.confirm(
        "Verified payments on this claim total $0.00 or less. A claim is paid only when payer money arrives, not when a status or call note says it will. Mark as Paid anyway?",
      );
      if (!confirmed) return;
    }

    if (current === "Denied - Final") {
      setPendingReopenStatus(nextStatus);
      return;
    }

    statusMutation.mutate({
      status: nextStatus,
      confirm_zero_cash: zeroCash,
    });
  }

  function handleConfirmReopen(reason: string) {
    if (!pendingReopenStatus) return;
    const zeroCash =
      pendingReopenStatus === "Paid" &&
      needsZeroCashAck(claimQuery.data?.paid_amount_cents);
    statusMutation.mutate({
      status: pendingReopenStatus,
      reason,
      confirm_zero_cash: zeroCash,
    });
  }

  function handleCreateActivity(e: FormEvent) {
    e.preventDefault();
    if (!newNote.trim()) {
      setComposerError("Please enter a brief note describing the activity.");
      return;
    }
    setComposerError(null);
    createActivityMutation.mutate();
  }

  const claim = claimQuery.data;
  const marks = partitionFlags(claim?.flags ?? []);
  const paidHover = useHoverMetric(claim && (
    <>
      <div>
        {`${claim.payments.length} matched ${claim.payments.length === 1 ? "payment" : "payments"} totaling ${formatUsd(claim.paid_amount_cents)} verified paid.`}
      </div>
      {marks.paid.length > 0 && (
        <div className="mt-1.5 border-t border-line pt-1.5">
          <FlagList flags={marks.paid} />
        </div>
      )}
    </>
  ));
  const remainingHover = useHoverMetric(claim && (
    `Expected recovery (${formatUsd(claim.expected_amount_cents)}) minus verified paid (${formatUsd(claim.paid_amount_cents)}), with a minimum balance of zero.`
  ));

  if (claimQuery.isLoading) {
    return (
      <div className="space-y-6">
        <Link
          to="/work-queue"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-muted hover:text-ink"
        >
          <ChevronLeft aria-hidden="true" className="h-4 w-4" />
          <span>Back to Work Queue</span>
        </Link>
        <div className=" border border-line bg-surface p-8 ">
          <div className="flex items-center gap-3 text-muted">
            <Loader2 aria-hidden="true" className="h-5 w-5 animate-spin text-accent-fg" />
            <span className="text-sm font-medium">Loading claim details…</span>
          </div>
        </div>
      </div>
    );
  }

  if (claimQuery.isError || !claim) {
    return (
      <div className="space-y-6">
        <Link
          to="/work-queue"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-muted hover:text-ink"
        >
          <ChevronLeft aria-hidden="true" className="h-4 w-4" />
          <span>Back to Work Queue</span>
        </Link>
        <div className=" border border-critical/30 bg-critical-soft p-6">
          <div className="flex items-start gap-3">
            <OctagonAlert aria-hidden="true" className="mt-0.5 h-5 w-5 shrink-0 text-critical" />
            <div>
              <h2 className="text-base font-semibold text-critical">
                Unable to load claim
              </h2>
              <p className="mt-1 text-sm text-critical">
                {claimQuery.error instanceof ApiError
                  ? claimQuery.error.detail
                  : "This claim could not be found or the server is unreachable."}
              </p>
              <button
                type="button"
                onClick={() => void claimQuery.refetch()}
                className="mt-3 bg-critical px-3.5 py-2 text-xs font-semibold text-on-accent hover:bg-critical"
              >
                Retry
              </button>
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Top Breadcrumb + Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <Link
            to="/work-queue"
            className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-dim hover:text-accent-fg"
          >
            <ChevronLeft aria-hidden="true" className="h-3.5 w-3.5" />
            <span>Back to Work Queue</span>
          </Link>
          <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1">
            <PinButton
              claimId={claimId}
              pinned={isPinned(claim)}
              className="-ml-1"
            />
            <h1 className="text-2xl font-bold tracking-tight text-ink">
              Claim #{claim.normalized_claim_number}
            </h1>
            <StatusBadge status={claim.status} />
            {claim.patient_ref && (
              <span className="font-mono text-xs text-dim">
                {claim.patient_ref}
              </span>
            )}
          </div>
          <div className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-muted">
            <span className="inline-flex items-center gap-1.5">
              <Hospital aria-hidden="true" className="h-4 w-4 text-dim" />
              <strong className="font-medium text-ink-soft">
                {claim.hospital_name}
              </strong>{" "}
              ({claim.account_id})
              {claim.hospital_city && claim.hospital_state
                ? ` · ${claim.hospital_city}, ${claim.hospital_state}`
                : ""}
            </span>
            <span>
              Payer:{" "}
              {claim.payer_name ? (
                <strong className="font-medium text-ink-soft">
                  {claim.payer_name}
                </strong>
              ) : (
                <span className="font-medium text-warn">Missing payer</span>
              )}
            </span>
          </div>
        </div>

        {/* Status Control */}
        <div className=" border border-line bg-surface p-3.5 " data-tour="claim-status">
          <div className="flex items-center justify-between gap-2">
            <label
              htmlFor="claim-status-select"
              className="block text-xs font-semibold uppercase tracking-wide text-dim"
            >
              Claim Status
            </label>
            <HelpTip topic="claim.status" className="-my-1" />
          </div>
          <div className="mt-1.5 flex items-center gap-2">
            <select
              id="claim-status-select"
              value={claim.status}
              disabled={statusMutation.isPending}
              onChange={(e) => handleStatusSelect(e.target.value)}
              className=" border border-line-strong bg-surface px-3 py-1.5 text-sm font-semibold text-ink focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none disabled:opacity-60"
            >
              {CLAIM_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
            {statusMutation.isPending && (
              <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin text-accent-fg" />
            )}
          </div>
          {claim.status === "Denied - Final" && (
            <p className="mt-1.5 text-[11px] text-warn">
              Reopening requires a written reason.
            </p>
          )}
          {statusMessage && (
            <p className="mt-1.5 flex items-center gap-1 text-xs font-medium text-ok">
              <CheckCircle2 aria-hidden="true" className="h-3.5 w-3.5" />
              <span>{statusMessage}</span>
            </p>
          )}
          {statusError && !pendingReopenStatus && (
            <p className="mt-1.5 text-xs font-medium text-critical">
              {statusError}
            </p>
          )}
        </div>
      </div>

      {/* Financial Truth Bar */}
      <section
        aria-label="Claim financial summary"
        data-tour="claim-money"
        className="relative overflow-hidden border border-line bg-surface "
      >
        <div className="absolute top-1.5 right-1.5 z-[1]">
          <HelpTip topic="claim.money" />
        </div>
        <div className="grid divide-y divide-line sm:grid-cols-2 sm:divide-y-0 sm:divide-x lg:grid-cols-[1fr_1fr_1fr_1.5fr_1.1fr]">
          <div className="p-4">
            <div className="text-xs font-semibold uppercase tracking-wide text-dim">
              Billed
            </div>
            <div className="mt-1.5 text-base font-semibold tabular-nums text-ink-soft">
              {formatUsd(claim.billed_amount_cents)}
            </div>
            <div className="mt-0.5 text-xs text-dim">
              DOS {formatDate(claim.date_of_service)}
            </div>
          </div>

          <div className="p-4">
            <div className="text-xs font-semibold uppercase tracking-wide text-dim">
              Expected
            </div>
            <div className="mt-1.5 text-lg font-semibold tabular-nums text-ink">
              <FieldStamp flags={marks.expected} className="-ml-2">
                {formatUsd(claim.expected_amount_cents)}
              </FieldStamp>
            </div>
            <div className="mt-0.5 text-xs text-dim">
              {claim.denial_reason ?? "Contracted expected recovery"}
            </div>
          </div>

          <div className="ledger-op p-4" data-op="−" tabIndex={0} {...paidHover.trigger} {...paidHover.description}>
            {paidHover.popover}
            <div className="text-xs font-semibold uppercase tracking-wide text-ok">
              Verified Paid
            </div>
            <div className="mt-1.5 text-lg font-semibold tabular-nums text-ok">
              <FieldStamp flags={marks.paid} describe={false} className="-ml-2">
                {formatUsd(claim.paid_amount_cents)}
              </FieldStamp>
            </div>
            <div className="mt-0.5 text-xs text-dim">
              Matched payments only ({claim.payments.length})
            </div>
          </div>

          <div className="ledger-op bg-accent-soft/60 p-4" data-op="=" tabIndex={0} {...remainingHover.trigger} {...remainingHover.description}>
            {remainingHover.popover}
            <div className="text-xs font-semibold uppercase tracking-wide text-accent-fg">
              Remaining Owed
            </div>
            <div className="mt-1.5 w-fit border-t-[3px] border-double border-line-strong pt-1 text-3xl font-semibold tracking-tight tabular-nums text-ink">
              {formatUsd(claim.remaining_owed_cents)}
            </div>
            <div className="mt-0.5 text-xs text-dim">
              Expected minus verified paid
            </div>
          </div>

          <div className="bg-canvas p-4">
            <div className="text-xs font-semibold uppercase tracking-wide text-dim">
              Appeal Deadline
            </div>
            <div className="mt-1.5">
              <DeadlineBadge
                appealDeadline={claim.appeal_deadline}
                daysUntil={claim.days_until_deadline}
                status={claim.status}
                needsDateCheck={claim.needs_date_check}
                remainingOwedCents={claim.remaining_owed_cents}
                paidAmountCents={claim.paid_amount_cents}
                flags={marks.deadline}
              />
            </div>
            <div className="mt-1 text-[11px] text-dim">
              Denial rec&apos;d: {formatDate(claim.denial_received_date)}
            </div>
          </div>
        </div>

        {/* Flags with no field on this page; field flags sit on their field. */}
        {marks.other.length > 0 && (
          <div className="flex items-center gap-2 overflow-hidden border-t border-line px-4 py-1.5 whitespace-nowrap">
            <span className="kicker">Also flagged</span>
            {marks.other.map((flag) => (
              <FlagBadge key={flag.code} flag={flag} />
            ))}
          </div>
        )}
      </section>

      {/* Main Two-Column Content */}
      <div className="grid gap-6 lg:grid-cols-12">
        {/* Left Main Column: Claim Facts + Activity Composer + Timeline */}
        <div className="space-y-6 lg:col-span-8">
          {/* Key Dates Strip */}
          <div className="grid gap-3 border border-line bg-surface p-4 text-xs sm:grid-cols-4">
            <ServiceDenialDates claim={claim} flags={marks.dates} />
            <div>
              <div className="font-medium text-dim">Denial Received</div>
              <div className="mt-0.5 font-semibold text-ink">
                {formatDate(claim.denial_received_date)}
              </div>
            </div>
            <div>
              <div className="font-medium text-dim">Next Follow-up</div>
              <div className="mt-0.5 font-semibold text-ink">
                {formatDate(claim.next_follow_up)}
              </div>
            </div>
          </div>

          <ReachPayer
            data-tour="claim-reach"
            key={claimId}
            claimId={claimId}
            claimNumber={claim.claim_number}
            payerName={claim.payer_name}
          />

          {/* Activity Composer */}
          <section className=" border border-line bg-surface p-5 ">
            <div className="flex items-center gap-1.5">
              <h2 className="text-base font-semibold text-ink">Log Activity</h2>
              <HelpTip topic="claim.activity" />
            </div>
            <p className="mt-0.5 text-xs text-dim">
              Record payer calls, hospital emails, chats, or internal notes.
              Your name is recorded automatically.
            </p>

            <form onSubmit={handleCreateActivity} className="mt-4 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div
                  role="group"
                  aria-label="Activity type"
                  className="inline-flex border border-line bg-canvas p-1"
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
                          "inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-semibold transition-colors",
                          active
                            ? "bg-surface text-accent-fg ring-1 ring-line"
                            : "text-muted hover:text-ink",
                        ].join(" ")}
                      >
                        <Icon aria-hidden="true" className="h-3.5 w-3.5" />
                        <span>{type}</span>
                      </button>
                    );
                  })}
                </div>

                <div className="flex items-center gap-2">
                  <label
                    htmlFor="new-activity-date"
                    className="text-xs font-medium text-muted"
                  >
                    Date
                  </label>
                  <input
                    id="new-activity-date"
                    type="date"
                    value={newDate}
                    onChange={(e) => setNewDate(e.target.value)}
                    className=" border border-line-strong bg-surface px-2.5 py-1.5 text-xs text-ink-soft focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none"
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
                  className="w-full border border-line-strong bg-surface px-3.5 py-2.5 text-sm text-ink placeholder:text-dim focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none"
                />
              </div>

              {composerError && (
                <div className="flex items-center gap-2 text-xs font-medium text-critical">
                  <OctagonAlert aria-hidden="true" className="h-4 w-4 shrink-0" />
                  <span>{composerError}</span>
                </div>
              )}

              <div className="flex justify-end">
                <button
                  type="submit"
                  disabled={createActivityMutation.isPending}
                  className="inline-flex items-center gap-2 bg-accent px-4 py-2 text-sm font-semibold text-on-accent transition-colors hover:bg-accent-hover disabled:opacity-60"
                >
                  {createActivityMutation.isPending && (
                    <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" />
                  )}
                  <span>Save {newType}</span>
                </button>
              </div>
            </form>
          </section>

          {/* Activity Timeline */}
          <section className=" border border-line bg-surface p-5 ">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold text-ink">
                Activity Timeline
              </h2>
              <span className="rounded-full bg-lift px-2.5 py-0.5 text-xs font-semibold text-ink-soft tabular-nums">
                {claim.activities.length}{" "}
                {claim.activities.length === 1 ? "entry" : "entries"}
              </span>
            </div>

            {claim.activities.length === 0 ? (
              <div className="mt-4 border border-dashed border-line bg-lift/80 p-6 text-center text-sm text-dim">
                No call logs or notes recorded on this claim yet. Use the form
                above to log your first touchpoint.
              </div>
            ) : (
              <ol className="mt-4 ml-1 border-l-2 border-line">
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
            <CollapseSection
              id="claim-status-history"
              title="Status Change History"
              defaultOpen={claim.status_history.length > 1 || claim.status_history[0]?.changed_by !== "CSV Import"}
              className="border border-line bg-surface p-5"
            >
              <ul className="mt-3 divide-y divide-line text-xs">
                {claim.status_history.map((entry) => (
                  <li
                    key={entry.id}
                    className="flex flex-wrap items-start justify-between gap-2 py-2.5"
                  >
                    <div>
                      <span className="font-semibold text-ink-soft">
                        {entry.from_status ? `${entry.from_status} → ` : ""}
                        {entry.to_status}
                      </span>
                      {entry.reason && (
                        <p className="mt-0.5 text-muted">
                          Reason: {entry.reason}
                        </p>
                      )}
                    </div>
                    <div className="text-right text-dim">
                      <div>{entry.changed_by}</div>
                      <div>{formatDateTime(entry.changed_at)}</div>
                    </div>
                  </li>
                ))}
              </ul>
            </CollapseSection>
          )}
        </div>

        {/* Right Sidebar: Payments Ledger + AI Summary */}
        <aside className="space-y-6 lg:col-span-4">
          {/* Payments Ledger */}
          <section className=" border border-line bg-surface p-5 ">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <ReceiptText aria-hidden="true" className="h-4 w-4 text-ok" />
                <h2 className="text-base font-semibold text-ink">
                  Verified Payments
                </h2>
              </div>
              <span className="stamp stamp-frame tone-ok">
                Matched Only
              </span>
            </div>

            {claim.payments.length === 0 ? (
              <div className="mt-4 border border-dashed border-line bg-lift/80 p-4 text-center text-xs text-dim">
                No verified payments matched to this claim yet.
              </div>
            ) : (
              <div className="mt-4 space-y-2">
                {claim.payments.map((pmt) => (
                  <div
                    key={pmt.id}
                    className="flex items-baseline gap-2 font-mono text-xs"
                  >
                    <span className="font-semibold text-ink-soft">
                      {pmt.reference}
                    </span>
                    <span className="text-muted">{formatDate(pmt.payment_date)}</span>
                    <span
                      aria-hidden="true"
                      className="min-w-3 flex-1 border-b border-dotted border-line-strong"
                    />
                    <span className="text-sm font-bold tabular-nums text-ok">
                      {formatUsd(pmt.amount_cents)}
                    </span>
                  </div>
                ))}
                <div className="flex items-center justify-between border-t-2 border-ink pt-2 text-sm">
                  <span className="font-semibold text-ink-soft">
                    Total Verified Paid
                  </span>
                  <span className="font-bold tabular-nums text-ok">
                    {formatUsd(claim.paid_amount_cents)}
                  </span>
                </div>
              </div>
            )}
          </section>

          {/* AI Claim Summary Card */}
          <div data-tour="claim-ai">
          <CollapseSection
            id="claim-ai-summary"
            action={<HelpTip topic="claim.ai" />}
            defaultOpen
            title={
              <>
                <FileText aria-hidden="true" className="h-4 w-4 text-accent-fg" />
                AI Claim Summary
                <span className="inline-flex items-center gap-1 rounded-full bg-surface px-2.5 py-0.5 text-[11px] font-semibold text-accent-fg ring-1 ring-inset ring-accent/30">
                  <ShieldCheck aria-hidden="true" className="h-3.5 w-3.5" />
                  PHI redacted / Read-only
                </span>
              </>
            }
            openOn={aiSummary}
            className="border border-line bg-surface p-5"
          >
            <p className="mt-2 text-xs leading-relaxed text-muted">
              Get a quick recap of this claim and suggested next steps. Status,
              verified payments, and remaining owed come from the claim record
              and stay available if AI is down.
            </p>

            <LocalAiGenerate
              label={aiSummary ? "Regenerate Summary" : "Generate Summary"}
              pending={aiSummaryMutation.isPending}
              onGenerate={aiSummaryMutation.mutate}
              className="mt-4 inline-flex w-full items-center justify-center gap-2 bg-accent px-4 py-2 text-sm font-semibold text-on-accent transition-colors hover:bg-accent-hover disabled:opacity-60"
            />

            {aiError && (
              <div
                role="alert"
                className="mt-4 border border-warn/30 bg-warn-soft p-3.5 text-xs text-warn"
              >
                <div className="flex items-start gap-2">
                  <AlertTriangle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-warn" />
                  <div>
                    <div className="font-semibold">AI Summary Unavailable</div>
                    <p className="mt-0.5 leading-relaxed text-warn">
                      {aiError}
                    </p>
                  </div>
                </div>
              </div>
            )}

            {aiSummary && !aiSummaryMutation.isPending && (
              <div className="mt-4 space-y-3 border border-line bg-surface p-4 text-sm text-ink-soft">
                <div className=" border border-ok/30 bg-ok-soft/70 px-3 py-2 text-xs text-ok">
                  <div className="font-semibold uppercase tracking-wide">
                    Verified claim record
                  </div>
                  <p className="mt-1">
                    Status <strong>{claim.status}</strong>
                    {" · "}
                    verified paid {formatUsd(claim.paid_amount_cents)}
                    {" · "}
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
                    <div className="text-xs font-semibold uppercase tracking-wide text-dim">
                      Key Takeaways
                    </div>
                    <ul className="mt-1.5 list-disc space-y-1 pl-4 text-xs leading-relaxed text-ink-soft">
                      {aiSummary.bullets.map((bullet, idx) => (
                        <li key={idx}>{bullet}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {aiSummary.next_steps.length > 0 && (
                  <div>
                    <div className="text-xs font-semibold uppercase tracking-wide text-accent-fg">
                      Suggested Next Steps
                    </div>
                    <ul className="mt-1.5 list-disc space-y-1 pl-4 text-xs leading-relaxed text-ink-soft">
                      {aiSummary.next_steps.map((step, idx) => (
                        <li key={idx}>{step}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {aiSummary.generated_at && (
                  <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line pt-2.5 text-[11px] text-dim">
                    <span>
                      Generated {formatDateTime(aiSummary.generated_at)}
                    </span>
                  </div>
                )}
              </div>
            )}
          </CollapseSection>
          </div>
        </aside>
      </div>

      {/* Required Reopen Reason Modal */}
      <ReopenReasonModal
        open={Boolean(pendingReopenStatus)}
        targetStatus={pendingReopenStatus ?? ""}
        isSubmitting={statusMutation.isPending}
        serverError={statusError}
        requireZeroCashAck={
          pendingReopenStatus === "Paid" && needsZeroCashAck(claim.paid_amount_cents)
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

/** Date of Service + Denial Date; bracketed together when their order is flagged. */
function ServiceDenialDates({
  claim,
  flags,
}: {
  claim: ClaimDetail;
  flags: DataQualityFlag[];
}) {
  const service = (
    <span className="block">
      <span className="block font-medium text-dim">Date of Service</span>
      <span className="mt-0.5 block font-semibold text-ink">
        {formatDate(claim.date_of_service)}
      </span>
    </span>
  );
  const denial = (
    <span className="block">
      <span className="block font-medium text-dim">Denial Date</span>
      <span className="mt-0.5 block font-semibold text-ink">
        {formatDate(claim.denial_date)}
      </span>
    </span>
  );

  if (flags.length === 0) {
    return (
      <>
        <div>{service}</div>
        <div>{denial}</div>
      </>
    );
  }

  return (
    <div className="-mt-1 -ml-2 sm:col-span-2">
      <FieldStamp
        flags={flags}
        className="grid w-full grid-cols-[1fr_1fr_auto] items-start gap-x-3"
      >
        {service}
        {denial}
      </FieldStamp>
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
  const [editReason, setEditReason] = useState("");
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
      setEditReason("");
      setEditError(null);
      void queryClient.invalidateQueries({ queryKey: ["claim", claimId] });
    },
    onError: (err) => {
      setEditError(
        err instanceof ApiError ? err.detail : "Failed to save changes.",
      );
    },
  });

  function startEdit() {
    setEditType(activity.type);
    setEditDate(activity.activity_date.slice(0, 10));
    setEditNote(activity.note);
    setEditReason("");
    setEditError(null);
    setIsEditing(true);
  }

  function handleSaveEdit(e: FormEvent) {
    e.preventDefault();
    if (!editNote.trim()) {
      setEditError("Activity note cannot be empty.");
      return;
    }
    editMutation.mutate();
  }

  const meta = ACTIVITY_TYPE_META[activity.type] ?? ACTIVITY_TYPE_META.Note;
  const Icon = meta.icon;

  return (
    <li className="relative py-3 pl-5 before:absolute before:top-[1.15rem] before:-left-[5px] before:h-2 before:w-2 before:bg-line-strong">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${meta.badgeClass}`}
          >
            <Icon aria-hidden="true" className="h-3.5 w-3.5" />
            <span>{activity.type}</span>
          </span>
          <span className="text-xs font-semibold text-ink-soft">
            {activity.author_name}
          </span>
          <span className="text-xs text-dim">·</span>
          <span className="text-xs text-dim">
            {formatDate(activity.activity_date)}
          </span>
          {activity.revisions.length > 0 && (
            <span className="rounded bg-lift px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-muted">
              Edited
            </span>
          )}
        </div>

        <div className="flex items-center gap-2">
          {activity.revisions.length > 0 && (
            <button
              type="button"
              onClick={() => setShowRevisions((prev) => !prev)}
              className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-muted hover:bg-lift hover:text-ink"
            >
              <History aria-hidden="true" className="h-3.5 w-3.5" />
              <span>History ({activity.revisions.length})</span>
              <ChevronDown
                aria-hidden="true"
                className={`h-3.5 w-3.5 transition-transform duration-150 ${showRevisions ? "rotate-180" : ""}`}
              />
            </button>
          )}
          {!isEditing && (
            <button
              type="button"
              onClick={startEdit}
              className="inline-flex items-center gap-1 rounded-md border border-line bg-surface px-2.5 py-1 text-xs font-medium text-ink-soft hover:bg-lift"
            >
              <Pencil aria-hidden="true" className="h-3.5 w-3.5" />
              <span>Edit</span>
            </button>
          )}
        </div>
      </div>

      {!isEditing ? (
        <p className="mt-2.5 text-sm leading-relaxed whitespace-pre-line text-ink-soft">
          {activity.note}
        </p>
      ) : (
        <form
          onSubmit={handleSaveEdit}
          className="mt-3 space-y-3 border border-accent/40 bg-surface p-3.5"
        >
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-medium text-muted">
                Type
              </label>
              <select
                value={editType}
                onChange={(e) => setEditType(e.target.value as ActivityType)}
                className="mt-1 w-full border border-line-strong bg-surface px-2.5 py-1.5 text-xs font-medium text-ink-soft focus:border-accent focus:outline-none"
              >
                {ACTIVITY_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-muted">
                Activity Date
              </label>
              <input
                type="date"
                value={editDate}
                onChange={(e) => setEditDate(e.target.value)}
                className="mt-1 w-full border border-line-strong bg-surface px-2.5 py-1.5 text-xs text-ink-soft focus:border-accent focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-muted">Note</label>
            <textarea
              rows={3}
              value={editNote}
              onChange={(e) => setEditNote(e.target.value)}
              className="mt-1 w-full border border-line-strong bg-surface px-3 py-2 text-sm text-ink focus:border-accent focus:outline-none"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-muted">
              Reason for edit (optional, saved to revision history)
            </label>
            <input
              type="text"
              value={editReason}
              onChange={(e) => setEditReason(e.target.value)}
              placeholder="e.g., Added call reference number"
              className="mt-1 w-full border border-line-strong bg-surface px-3 py-1.5 text-xs text-ink placeholder:text-dim focus:border-accent focus:outline-none"
            />
          </div>

          {editError && (
            <p className="text-xs font-medium text-critical">{editError}</p>
          )}

          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={() => setIsEditing(false)}
              disabled={editMutation.isPending}
              className=" border border-line-strong bg-surface px-3 py-1.5 text-xs font-semibold text-ink-soft hover:bg-lift"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={editMutation.isPending}
              className="inline-flex items-center gap-1.5 bg-accent px-3 py-1.5 text-xs font-semibold text-on-accent hover:bg-accent-hover disabled:opacity-60"
            >
              {editMutation.isPending && (
                <Loader2 aria-hidden="true" className="h-3.5 w-3.5 animate-spin" />
              )}
              <span>Save Revision</span>
            </button>
          </div>
        </form>
      )}

      {/* Revision History Disclosure */}
      {showRevisions && activity.revisions.length > 0 && (
        <div className="mt-3 border border-line bg-surface p-3.5">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-ink-soft">
            <FileDiff aria-hidden="true" className="h-3.5 w-3.5 text-dim" />
            <span>Revision History</span>
          </div>
          <ol className="mt-2.5 space-y-2.5 border-l-2 border-line pl-3">
            {activity.revisions.map((rev) => (
              <li key={rev.id} className="text-xs">
                <div className="flex flex-wrap items-center justify-between gap-1 text-[11px] text-dim">
                  <span>
                    Edited by{" "}
                    <strong className="font-semibold text-ink-soft">
                      {rev.edited_by}
                    </strong>
                    {rev.previous_type ? ` · Was ${rev.previous_type}` : ""}
                  </span>
                  <span>{formatDateTime(rev.edited_at)}</span>
                </div>
                <p className="mt-1 rounded bg-canvas px-2.5 py-1.5 text-muted line-through decoration-dim">
                  {rev.previous_note}
                </p>
                {rev.edit_reason && (
                  <p className="mt-1 text-[11px] text-dim">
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
