import { useEffect, useEffectEvent, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  ChevronLeft,
  ChevronRight,
  FileUp,
  FilterX,
  Inbox,
  OctagonAlert,
  PinOff,
  RotateCw,
  Search,
  SearchX,
} from "lucide-react";
import { api, ApiError } from "../lib/api";
import { deadlineApplies, formatDate, formatUsd } from "../lib/format";
import {
  CLAIM_STATUSES,
  isPinned,
  parsePinnedParam,
  type ClaimSummaryItem,
  type ClaimView,
} from "../types/api";
import { DeadlineBadge } from "../components/DeadlineBadge";
import { StatusBadge } from "../components/StatusBadge";
import { FlagBadge } from "../components/FlagBadge";
import {
  FieldStamp,
  PinButton,
  partitionFlags,
} from "../components/FieldStamp";
import { MetricRail } from "../components/MetricRail";
import { CollapseSection } from "../components/CollapseSection";
import { mergeHoverTrigger, useHoverMetric } from "../components/HoverMetric";
import { HelpTip } from "../components/HelpTip";

const TABS: { id: ClaimView; label: string; description: string }[] = [
  {
    id: "today",
    label: "Work Today",
    description:
      "Active open claims prioritized by urgent deadlines (0–30 days), missing dates by balance, standard timelines, then filed appeals by balance.",
  },
  {
    id: "exceptions",
    label: "Data Exceptions",
    description:
      "Check claims with missing or questionable dates, missing payers, or balances that need review.",
  },
  {
    id: "expired",
    label: "Expired Window",
    description: "Review open claims past the 180-day appeal deadline.",
  },
  {
    id: "closed",
    label: "Closed / Resolved",
    description: "Review fully paid claims and final denials.",
  },
];

const PAGE_SIZE = 25;

function parseView(raw: string | null): ClaimView {
  if (
    raw === "today" ||
    raw === "exceptions" ||
    raw === "expired" ||
    raw === "closed"
  ) {
    return raw;
  }
  return "today";
}

export function WorkQueuePage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();

  const view = parseView(searchParams.get("view"));
  const accountId = searchParams.get("account_id") ?? "";
  const payerId = searchParams.get("payer_id") ?? "";
  const status = searchParams.get("status") ?? "";
  const hasFlags = searchParams.get("has_flags") === "true";
  const pinnedOnly = parsePinnedParam(searchParams.get("pinned"));
  const page = Math.max(1, Number(searchParams.get("page") ?? "1") || 1);
  const urlQuery = searchParams.get("q") ?? "";

  const [searchInput, setSearchInput] = useState(urlQuery);

  useEffect(() => {
    setSearchInput(urlQuery);
  }, [urlQuery]);

  const applySearch = useEffectEvent(() => {
    const query = searchInput.trim();
    if (query !== urlQuery.trim()) {
      updateParams({ q: query || null, page: null });
    }
  });

  useEffect(() => {
    const timer = window.setTimeout(() => applySearch(), 250);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  function updateParams(updates: Record<string, string | null>) {
    const next = new URLSearchParams(searchParams);
    for (const [key, val] of Object.entries(updates)) {
      if (val === null || val === "") {
        next.delete(key);
      } else {
        next.set(key, val);
      }
    }
    setSearchParams(next, { replace: true });
  }

  function setTab(nextView: ClaimView) {
    updateParams({ view: nextView, page: null });
  }

  function clearAllFilters() {
    setSearchInput("");
    const next = new URLSearchParams();
    next.set("view", view);
    setSearchParams(next, { replace: true });
  }

  const hasActiveFilters = Boolean(
    urlQuery || accountId || payerId || status || hasFlags || pinnedOnly,
  );

  const claimsQuery = useQuery({
    queryKey: [
      "claims",
      view,
      accountId,
      payerId,
      status,
      urlQuery,
      hasFlags,
      pinnedOnly,
      page,
    ],
    queryFn: () =>
      api.listClaims({
        view,
        account_id: accountId || undefined,
        payer_id: payerId || undefined,
        status: status || undefined,
        q: urlQuery || undefined,
        has_flags: hasFlags || undefined,
        pinned: pinnedOnly || undefined,
        page,
        page_size: PAGE_SIZE,
      }),
    placeholderData: (previousData) => previousData,
  });

  const data = claimsQuery.data;
  const pinnedCount = data?.pinned_count;
  const hasPinnedCount = typeof pinnedCount === "number";
  const items = data?.items ?? [];
  const summary = data?.summary;
  const accountOptions = data?.accounts ?? [];
  const payerOptions = data?.payers ?? [];
  const total = data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const loadedCritical = view === "today" && !claimsQuery.isPlaceholderData
    ? items.filter(
        ({ status, days_until_deadline: days }) =>
          deadlineApplies(status) && days !== null && days >= 0 && days <= 14,
      )
    : [];
  const loadedCriticalBalance = loadedCritical.reduce(
    (sum, claim) => sum + claim.remaining_owed_cents, 0,
  );
  const todayCount = summary?.view_counts?.today;
  // "All clear": the Work Today view is empty with nothing filtering it out.
  const allClear =
    view === "today" &&
    !hasActiveFilters &&
    !(pinnedOnly && (data?.pinned_count ?? 0) > 0);
  const activeTabMeta = TABS.find((t) => t.id === view) ?? TABS[0];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="page-head tone-accent">
          <p className="kicker">Live queue</p>
          <div className="flex items-center gap-1.5">
            <h1 className="text-xl font-semibold tracking-tight text-ink">
              Work Queue
            </h1>
            <HelpTip topic="queue.views" vars={{ today: todayCount }} />
          </div>
        </div>
        <button
          type="button"
          onClick={() => {
            void claimsQuery.refetch();
          }}
          disabled={claimsQuery.isFetching}
          className="inline-flex items-center gap-1.5 border border-line bg-surface px-2.5 py-1.5 text-[13px] font-medium text-ink-soft hover:bg-lift disabled:opacity-60"
        >
          <RotateCw
            aria-hidden="true"
            className={`h-3.5 w-3.5 ${claimsQuery.isFetching ? "animate-spin" : ""}`}
          />
          <span>Refresh</span>
        </button>
      </div>

      <MetricRail
        variant="open"
        label="Queue summary"
        tourId="queue-summary"
        help={<HelpTip topic="queue.summary" />}
        pairs={[
          {
            label: "Time",
            items: [
                {
                  id: "critical",
                  label: "Critical ≤14d",
                  value: summary ? summary.critical_14d_count : "—",
                  hint: "Appeal window closing",
                  detail: summary && (
                    <>
                      <div>{summary.critical_14d_count} critical claims in the queue summary. Opens Work Today.</div>
                      {loadedCritical.length > 0 && (
                        <div>{formatUsd(loadedCriticalBalance)} remaining across {loadedCritical.length} critical claims on this page.</div>
                      )}
                    </>
                  ),
                  tone: "critical",
                  onClick: () =>
                    updateParams({ view: "today", has_flags: null, page: null }),
                },
                {
                  id: "dates",
                  label: "Needs date check",
                  value: summary ? summary.needs_date_check_count : "—",
                  hint: "Missing denial date",
                  detail: summary && `${summary.needs_date_check_count} claims need a date check. Opens Data Exceptions.`,
                  tone: "warn",
                  onClick: () => updateParams({ view: "exceptions", page: null }),
                },
            ],
          },
          {
            label: "Money / data",
            items: [
                {
                  id: "balance",
                  label: "Open balance · today",
                  value: summary ? formatUsd(summary.open_balance_cents) : "—",
                  hint: "Remaining owed, non-expired",
                  detail: summary && (
                    <>
                      <div>{formatUsd(summary.open_balance_cents)} remaining on Work Today.</div>
                      {todayCount !== undefined && <div>{todayCount} claims in Work Today.</div>}
                    </>
                  ),
                },
                {
                  id: "alerts",
                  label: "Data alerts",
                  value: summary ? summary.data_alerts_count : "—",
                  hint: "Flagged for review",
                  detail: summary && `${summary.data_alerts_count} flagged claims. Opens Data Exceptions with the alerts filter on.`,
                  tone: summary && summary.data_alerts_count > 0 ? "warn" : "default",
                  onClick: () =>
                    updateParams({
                      view: "exceptions",
                      has_flags: "true",
                      page: null,
                    }),
                },
            ],
          },
        ]}
      />

      {/* Main Queue Card */}
      <section className="overflow-hidden border border-line bg-surface ">
        {/* View Tabs */}
        <div className="border-b border-line bg-lift/80 px-4 pt-3 sm:px-6">
          <div
            role="tablist"
            aria-label="Work queue views"
            data-tour="queue-views"
            className="-mb-px flex flex-wrap gap-1 sm:gap-2"
          >
            {TABS.map((tab) => {
              const active = tab.id === view;
              const tabCount = summary?.view_counts?.[tab.id];
              return (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => setTab(tab.id)}
                  className={[
                    "inline-flex items-center gap-2 border-b-2 px-3 py-2.5 text-sm font-semibold transition-colors",
                    active
                      ? "border-accent text-accent-fg"
                      : "border-transparent text-muted hover:border-line-strong hover:text-ink",
                  ].join(" ")}
                >
                  <span>{tab.label}</span>
                  {tabCount !== undefined && (
                    <span
                      className={[
                        "rounded-full px-2 py-0.5 text-xs tabular-nums",
                        active
                          ? "bg-accent-soft text-accent-fg"
                          : "bg-lift text-ink-soft",
                      ].join(" ")}
                    >
                      {tabCount}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        </div>

        {/* Active View Context + Filters */}
        <CollapseSection
          id="work-queue-filters"
          title="Filters"
          defaultOpen
          className="border-b border-line px-4 py-3 sm:px-6"
        >
          <div className="mb-3 flex items-center gap-1">
            <p className="text-xs text-dim">{activeTabMeta.description}</p>
            <HelpTip topic="queue.search" />
          </div>

          <div className="grid gap-3 md:grid-cols-12">
            <div className="relative md:col-span-3" data-tour="queue-search">
              <Search
                aria-hidden="true"
                className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-dim"
              />
              <input
                id="work-queue-search"
                type="search"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder="Search claim #, hospital, payer…"
                aria-label="Search claims"
                className="w-full border border-line-strong bg-surface py-2 pr-3 pl-9 text-sm text-ink placeholder:text-dim focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none"
              />
            </div>

            <div className="md:col-span-2">
              <select
                aria-label="Filter by hospital"
                value={accountId}
                onChange={(e) =>
                  updateParams({
                    account_id: e.target.value || null,
                    page: null,
                  })
                }
                className="w-full border border-line-strong bg-surface px-3 py-2 text-sm text-ink-soft focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none"
              >
                <option value="">All Hospitals</option>
                {accountOptions.map((acct) => (
                  <option key={acct.id} value={acct.id}>
                    {acct.name} ({acct.id})
                  </option>
                ))}
              </select>
            </div>

            <div className="md:col-span-2">
              <select
                aria-label="Filter by payer"
                value={payerId}
                onChange={(e) =>
                  updateParams({ payer_id: e.target.value || null, page: null })
                }
                className="w-full border border-line-strong bg-surface px-3 py-2 text-sm text-ink-soft focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none"
              >
                <option value="">All Payers</option>
                {payerOptions.map((payer) => (
                  <option key={payer.id} value={payer.id}>
                    {payer.name}
                  </option>
                ))}
              </select>
            </div>

            <div className="md:col-span-2">
              <select
                aria-label="Filter by status"
                value={status}
                onChange={(e) =>
                  updateParams({ status: e.target.value || null, page: null })
                }
                className="w-full border border-line-strong bg-surface px-3 py-2 text-sm text-ink-soft focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none"
              >
                <option value="">All Statuses</option>
                {CLAIM_STATUSES.map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </select>
            </div>

            <div className="flex flex-wrap items-center gap-x-3 gap-y-2 md:col-span-3 md:justify-end">
              <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs font-medium text-muted">
                <input
                  type="checkbox"
                  checked={hasFlags}
                  onChange={(e) =>
                    updateParams({
                      has_flags: e.target.checked ? "true" : null,
                      page: null,
                    })
                  }
                  className="h-4 w-4 rounded border-line-strong text-accent-fg focus:ring-accent"
                />
                <span>Alerts</span>
              </label>
              {(pinnedOnly || (hasPinnedCount && pinnedCount > 0)) && (
                <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs font-medium text-muted">
                  <input
                    type="checkbox"
                    checked={pinnedOnly}
                    onChange={(e) =>
                      updateParams({
                        pinned: e.target.checked ? "1" : null,
                        page: null,
                      })
                    }
                    className="h-4 w-4 rounded border-line-strong text-accent-fg focus:ring-accent"
                  />
                  <span>{hasPinnedCount ? `Pinned (${pinnedCount})` : "Pinned"}</span>
                </label>
              )}
              {hasActiveFilters && (
                <button
                  type="button"
                  onClick={clearAllFilters}
                  title="Clear all filters"
                  className="inline-flex items-center justify-center gap-1 border border-line-strong bg-canvas px-2.5 py-2 text-xs font-semibold text-ink-soft hover:bg-lift"
                >
                  <FilterX aria-hidden="true" className="h-3.5 w-3.5" />
                  <span>Reset</span>
                </button>
              )}
            </div>
          </div>

          {hasActiveFilters && (
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-line bg-canvas px-2.5 py-1 text-xs font-medium text-ink-soft">
                <input
                  type="checkbox"
                  checked={hasFlags}
                  onChange={(e) =>
                    updateParams({
                      has_flags: e.target.checked ? "true" : null,
                      page: null,
                    })
                  }
                  className="h-3.5 w-3.5 rounded border-line-strong text-accent-fg focus:ring-accent"
                />
                <span>Data alerts only</span>
              </label>
              {pinnedOnly && (
                <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-line bg-canvas px-2.5 py-1 text-xs font-medium text-ink-soft">
                  <input
                    type="checkbox"
                    checked
                    onChange={() => updateParams({ pinned: null, page: null })}
                    className="h-3.5 w-3.5 rounded border-line-strong text-accent-fg focus:ring-accent"
                  />
                  <span>Pinned only</span>
                </label>
              )}
              <span className="text-xs text-dim">
                Showing {total} matching {total === 1 ? "claim" : "claims"}
              </span>
            </div>
          )}
        </CollapseSection>

        {/* Error State */}
        {claimsQuery.isError && (
          <div className="p-6">
            <div className="flex flex-col items-start justify-between gap-4 border border-critical/30 bg-critical-soft p-4 sm:flex-row sm:items-center">
              <div className="flex items-start gap-3">
                <OctagonAlert aria-hidden="true" className="mt-0.5 h-5 w-5 shrink-0 text-critical" />
                <div>
                  <h3 className="text-sm font-semibold text-critical">
                    Could not load claims
                  </h3>
                  <p className="mt-0.5 text-sm text-critical">
                    {claimsQuery.error instanceof ApiError
                      ? claimsQuery.error.detail
                      : "An unexpected error occurred while fetching the work queue."}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => void claimsQuery.refetch()}
                className="shrink-0 bg-critical px-3.5 py-2 text-xs font-semibold text-on-accent hover:bg-critical"
              >
                Try Again
              </button>
            </div>
          </div>
        )}

        {/* Loading State */}
        {claimsQuery.isLoading && !claimsQuery.isError && (
          <div className="divide-y divide-line px-6 py-4">
            {Array.from({ length: 6 }).map((_, idx) => (
              <div
                key={idx}
                className="flex items-center justify-between gap-4 py-4"
              >
                <div className="space-y-2">
                  <div className="h-4 w-44 animate-pulse rounded bg-lift" />
                  <div className="h-3 w-64 animate-pulse rounded bg-lift" />
                </div>
                <div className="h-6 w-28 animate-pulse rounded-full bg-lift" />
                <div className="h-4 w-24 animate-pulse rounded bg-lift" />
              </div>
            ))}
          </div>
        )}

        {/* Empty State */}
        {!claimsQuery.isLoading &&
          !claimsQuery.isPlaceholderData &&
          !claimsQuery.isError &&
          items.length === 0 && (
            <div className={`px-6 py-14 text-center ${allClear ? "bg-ok-soft/40" : ""}`}>
              <div className={`mx-auto flex h-12 w-12 items-center justify-center rounded-full ${allClear ? "bg-ok-soft text-ok" : "bg-lift text-dim"}`}>
                {pinnedOnly && (data?.pinned_count ?? 0) > 0 ? (
                  <PinOff aria-hidden="true" className="h-5 w-5" />
                ) : hasActiveFilters ? (
                  <SearchX aria-hidden="true" className="h-5 w-5" />
                ) : (
                  <Inbox aria-hidden="true" className="h-5 w-5" />
                )}
              </div>
              <h3 className="mt-3 text-base font-semibold text-ink">
                {pinnedOnly && (data?.pinned_count ?? 0) > 0
                  ? "No pins in this view"
                  : hasActiveFilters
                    ? "No claims match your filters"
                    : view === "today"
                      ? "Nothing to work today"
                      : "No claims in this view"}
              </h3>
              <p className="mx-auto mt-1 max-w-md text-sm text-dim">
                {pinnedOnly && (data?.pinned_count ?? 0) > 0
                  ? "Those pins are on another tab. Switch views or clear Pinned only."
                  : hasActiveFilters
                    ? "Clear your filters to see more claims."
                    : view === "today"
                      ? "Import this week's hospital files to check for new claims and updates."
                      : "Choose another tab to review other claims."}
              </p>
              <div className="mt-5 flex flex-wrap items-center justify-center gap-3">
                {hasActiveFilters && (
                  <button
                    type="button"
                    onClick={clearAllFilters}
                    className="inline-flex items-center gap-1.5 border border-line-strong bg-surface px-4 py-2 text-sm font-semibold text-ink-soft hover:bg-lift"
                  >
                    <FilterX aria-hidden="true" className="h-4 w-4" />
                    <span>Clear Filters</span>
                  </button>
                )}
                <Link
                  to="/import"
                  className="inline-flex items-center gap-1.5 bg-accent px-4 py-2 text-sm font-semibold text-on-accent hover:bg-accent-hover"
                >
                  <FileUp aria-hidden="true" className="h-4 w-4" />
                  <span>Import this week's files</span>
                </Link>
              </div>
            </div>
          )}

        {/* Claims Table */}
        {!claimsQuery.isLoading && !claimsQuery.isError && items.length > 0 && (
          <div className="overflow-x-auto" data-tour="queue-table">
            <table className="min-w-full divide-y divide-line text-left">
              <thead className="bg-canvas text-xs font-semibold uppercase tracking-wide text-dim">
                <tr>
                  <th scope="col" className="py-3 pr-3 pl-4 sm:pl-6">
                    Claim
                  </th>
                  <th scope="col" className="px-3 py-3">
                    <span className="inline-flex items-center gap-1">
                      Appeal Deadline
                      <HelpTip topic="queue.table" className="normal-case" />
                    </span>
                  </th>
                  <th scope="col" className="px-3 py-3">
                    Hospital
                  </th>
                  <th scope="col" className="px-3 py-3">
                    Payer
                  </th>
                  <th scope="col" className="px-3 py-3">
                    Status
                  </th>
                  <th scope="col" className="px-3 py-3 text-right">
                    Paid / Expected
                  </th>
                  <th scope="col" className="py-3 pr-4 pl-3 text-right sm:pr-6">
                    Remaining Owed
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line bg-surface text-sm">
                {items.map((claim) => (
                  <ClaimRow
                    key={claim.id}
                    claim={claim}
                    onOpen={() => navigate(`/claims/${claim.id}`)}
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Pagination */}
        {!claimsQuery.isLoading &&
          !claimsQuery.isError &&
          total > PAGE_SIZE && (
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line bg-lift/80 px-4 py-3 sm:px-6">
              <div className="text-xs text-muted">
                Showing{" "}
                <span className="font-semibold text-ink">
                  {(page - 1) * PAGE_SIZE + 1}
                </span>
                –
                <span className="font-semibold text-ink">
                  {Math.min(page * PAGE_SIZE, total)}
                </span>{" "}
                of <span className="font-semibold text-ink">{total}</span>{" "}
                claims
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={page <= 1}
                  onClick={() => updateParams({ page: String(page - 1) })}
                  className="inline-flex items-center gap-1 border border-line-strong bg-surface px-3 py-1.5 text-xs font-semibold text-ink-soft hover:bg-lift disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <ChevronLeft aria-hidden="true" className="h-3.5 w-3.5" />
                  <span>Previous</span>
                </button>
                <span className="text-xs font-medium text-muted tabular-nums">
                  Page {page} of {totalPages}
                </span>
                <button
                  type="button"
                  disabled={page >= totalPages}
                  onClick={() => updateParams({ page: String(page + 1) })}
                  className="inline-flex items-center gap-1 border border-line-strong bg-surface px-3 py-1.5 text-xs font-semibold text-ink-soft hover:bg-lift disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <span>Next</span>
                  <ChevronRight aria-hidden="true" className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          )}
      </section>
    </div>
  );
}

function ClaimRow({
  claim,
  onOpen,
}: {
  claim: ClaimSummaryItem;
  onOpen: () => void;
}) {
  const hover = useHoverMetric(
    <>
      <div>Verified paid {formatUsd(claim.paid_amount_cents)} / expected {formatUsd(claim.expected_amount_cents)}</div>
      <div>Remaining owed {formatUsd(claim.remaining_owed_cents)}</div>
      <div>
        {!deadlineApplies(claim.status)
          ? "Appeal filed, filing deadline met"
          : claim.days_until_deadline === null
          ? "Deadline unknown"
          : claim.days_until_deadline < 0
            ? `${Math.abs(claim.days_until_deadline)}d past deadline`
            : `${claim.days_until_deadline}d to deadline`}
        {" / "}{claim.flags.length} {claim.flags.length === 1 ? "flag" : "flags"}
      </div>
    </>,
  );
  const paidRatio =
    claim.expected_amount_cents > 0
      ? Math.min(
          100,
          Math.round(
            (claim.paid_amount_cents / claim.expected_amount_cents) * 100,
          ),
        )
      : 0;
  const pinned = isPinned(claim);
  const marks = partitionFlags(claim.flags);
  const moneyFlags = [...marks.paid, ...marks.expected];
  const [firstOther, ...moreOther] = marks.other;

  return (
    <tr
      {...mergeHoverTrigger(hover.trigger, { onClick: () => onOpen() })}
      data-claim-id={claim.id}
      data-pinned={pinned || undefined}
      className={`group cursor-pointer transition-colors hover:bg-accent-soft/50 ${pinned ? "desk-pinned" : ""}`}
    >
      <td className="py-2 pr-3 pl-3 align-top sm:pl-5">
        <div className="flex items-center gap-1">
          <PinButton claimId={claim.id} pinned={pinned} />
          <Link
            to={`/claims/${claim.id}`}
            {...hover.description}
            onClick={(e) => e.stopPropagation()}
            className="font-semibold text-accent-fg group-hover:underline"
          >
            #{claim.normalized_claim_number}
          </Link>
          {hover.popover}
        </div>
        {claim.denial_reason && (
          <div className="mt-0.5 text-xs text-dim">{claim.denial_reason}</div>
        )}
        {/* Only flags with no field on this row; field flags sit on their field. */}
        {firstOther && (
          <div className="mt-1 flex items-center gap-1.5 whitespace-nowrap">
            <FlagBadge flag={firstOther} />
            {moreOther.length > 0 && (
              <span className="font-mono text-[10px] text-dim">
                +{moreOther.length}
              </span>
            )}
          </div>
        )}
      </td>

      <td className="px-3 py-2 align-top whitespace-nowrap">
        <DeadlineBadge
          appealDeadline={claim.appeal_deadline}
          daysUntil={claim.days_until_deadline}
          status={claim.status}
          needsDateCheck={claim.needs_date_check}
          remainingOwedCents={claim.remaining_owed_cents}
          paidAmountCents={claim.paid_amount_cents}
          flags={marks.deadline}
        />
      </td>

      <td className="px-3 py-2 align-top">
        <div className="font-medium text-ink">{claim.hospital_name}</div>
        <div className="text-xs text-dim">{claim.account_id}</div>
      </td>

      <td className="px-3 py-2 align-top">
        {claim.payer_name ? (
          <div className="text-ink-soft">{claim.payer_name}</div>
        ) : (
          <span className="inline-flex items-center gap-1 text-xs font-medium text-warn">
            <AlertTriangle aria-hidden="true" className="h-3.5 w-3.5" />
            Missing payer
          </span>
        )}
        {marks.dates.length > 0 ? (
          <div className="mt-0.5 -ml-2 text-xs text-dim">
            <FieldStamp flags={marks.dates}>
              <span className="tabular-nums">
                DOS {formatDate(claim.date_of_service)}
              </span>
              <span className="tabular-nums">
                Denied {formatDate(claim.denial_date)}
              </span>
            </FieldStamp>
          </div>
        ) : (
          claim.date_of_service && (
            <div className="text-xs text-dim">
              DOS {formatDate(claim.date_of_service)}
            </div>
          )
        )}
      </td>

      <td className="px-3 py-2 align-top whitespace-nowrap">
        <StatusBadge status={claim.status} />
        {claim.next_follow_up && (
          <div className="mt-1 text-[11px] text-dim">
            Follow up {formatDate(claim.next_follow_up)}
          </div>
        )}
      </td>

      <td className="px-3 py-2 text-right align-top whitespace-nowrap">
        <div className="tabular-nums text-xs font-medium text-ink">
          <FieldStamp flags={moneyFlags} className="-mr-2 flex-row-reverse">
            <span>
              <span className="text-ok">{formatUsd(claim.paid_amount_cents)}</span>{" "}
              <span className="text-dim">/</span>{" "}
              <span>{formatUsd(claim.expected_amount_cents)}</span>
            </span>
          </FieldStamp>
        </div>
        <div className="mt-1.5 ml-auto h-1.5 w-24 overflow-hidden rounded-full bg-lift">
          <div
            className="h-full rounded-full bg-ok transition-all"
            style={{ width: `${paidRatio}%` }}
          />
        </div>
      </td>

      <td className="py-2 pr-4 pl-3 text-right align-top whitespace-nowrap sm:pr-6">
        <div className="flex items-center justify-end gap-2">
          <span
            className={`font-semibold tabular-nums ${
              claim.remaining_owed_cents > 0 ? "text-ink" : "text-ok"
            }`}
          >
            {formatUsd(claim.remaining_owed_cents)}
          </span>
          <ChevronRight
            aria-hidden="true"
            className="h-4 w-4 text-line-strong transition-transform group-hover:translate-x-0.5 group-hover:text-accent-fg"
          />
        </div>
      </td>
    </tr>
  );
}
