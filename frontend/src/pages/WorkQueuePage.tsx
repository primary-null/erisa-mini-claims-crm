import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  CalendarX2,
  ChevronLeft,
  ChevronRight,
  Clock,
  DollarSign,
  FilterX,
  RefreshCw,
  Search,
  Upload,
} from 'lucide-react';
import { api, ApiError } from '../lib/api';
import { formatDate, formatUsd } from '../lib/format';
import {
  CLAIM_STATUSES,
  type ClaimSummaryItem,
  type ClaimView,
} from '../types/api';
import { DeadlineBadge } from '../components/DeadlineBadge';
import { StatusBadge } from '../components/StatusBadge';
import { FlagBadge } from '../components/FlagBadge';

const TABS: { id: ClaimView; label: string; description: string }[] = [
  {
    id: 'today',
    label: 'Work Today',
    description:
      'Active open claims prioritized by urgent deadlines (0–30 days), missing dates by balance, then standard timelines.',
  },
  {
    id: 'exceptions',
    label: 'Data Exceptions',
    description:
      'Claims with missing denial dates, placeholder dates, missing payers, or balance mismatches.',
  },
  {
    id: 'expired',
    label: 'Expired Window',
    description: 'Open claims whose 180-day appeal window has already passed.',
  },
  {
    id: 'closed',
    label: 'Closed / Resolved',
    description: 'Claims finalized as Paid or Denied - Final.',
  },
];

const PAGE_SIZE = 25;

function parseView(raw: string | null): ClaimView {
  if (
    raw === 'today' ||
    raw === 'exceptions' ||
    raw === 'expired' ||
    raw === 'closed'
  ) {
    return raw;
  }
  return 'today';
}

export function WorkQueuePage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();

  const view = parseView(searchParams.get('view'));
  const accountId = searchParams.get('account_id') ?? '';
  const payerId = searchParams.get('payer_id') ?? '';
  const status = searchParams.get('status') ?? '';
  const hasFlags = searchParams.get('has_flags') === 'true';
  const page = Math.max(1, Number(searchParams.get('page') ?? '1') || 1);
  const urlQuery = searchParams.get('q') ?? '';

  const [searchInput, setSearchInput] = useState(urlQuery);

  useEffect(() => {
    setSearchInput(urlQuery);
  }, [urlQuery]);

  // Debounce search text into URL query params
  useEffect(() => {
    const timer = window.setTimeout(() => {
      if (searchInput.trim() !== urlQuery.trim()) {
        updateParams({ q: searchInput.trim() || null, page: null });
      }
    }, 250);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchInput]);

  function updateParams(updates: Record<string, string | null>) {
    const next = new URLSearchParams(searchParams);
    for (const [key, val] of Object.entries(updates)) {
      if (val === null || val === '') {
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
    setSearchInput('');
    const next = new URLSearchParams();
    next.set('view', view);
    setSearchParams(next, { replace: true });
  }

  const hasActiveFilters = Boolean(
    urlQuery || accountId || payerId || status || hasFlags
  );

  const claimsQuery = useQuery({
    queryKey: [
      'claims',
      view,
      accountId,
      payerId,
      status,
      urlQuery,
      hasFlags,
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
        page,
        page_size: PAGE_SIZE,
      }),
    placeholderData: (previousData) => previousData,
  });

  // Queue-wide counts and filter facets so summary strip and dropdowns stay accurate across tabs/filters
  const overviewQuery = useQuery({
    queryKey: ['claims-overview'],
    queryFn: async () => {
      const [todayRes, exceptionsRes, expiredRes, closedRes] =
        await Promise.all([
          api.listClaims({ view: 'today', page: 1, page_size: 200 }),
          api.listClaims({ view: 'exceptions', page: 1, page_size: 200 }),
          api.listClaims({ view: 'expired', page: 1, page_size: 1 }),
          api.listClaims({ view: 'closed', page: 1, page_size: 1 }),
        ]);

      const accountMap = new Map<string, { id: string; name: string }>();
      const payerMap = new Map<string, { id: string; name: string }>();
      for (const list of [todayRes, exceptionsRes]) {
        for (const a of list.accounts) accountMap.set(a.id, a);
        for (const p of list.payers) payerMap.set(p.id, p);
      }

      const critical14d = todayRes.items.filter(
        (c) =>
          c.days_until_deadline !== null &&
          c.days_until_deadline >= 0 &&
          c.days_until_deadline <= 14
      ).length;
      const needsDateCheck = exceptionsRes.items.filter(
        (c) => c.needs_date_check
      ).length;
      const openBalanceCents = todayRes.items.reduce(
        (sum, c) => sum + c.remaining_owed_cents,
        0
      );

      return {
        summary: {
          critical_14d_count: critical14d,
          needs_date_check_count: needsDateCheck,
          open_balance_cents: openBalanceCents,
          data_alerts_count: exceptionsRes.total,
          view_counts: {
            today: todayRes.total,
            exceptions: exceptionsRes.total,
            expired: expiredRes.total,
            closed: closedRes.total,
          },
        },
        accounts: Array.from(accountMap.values()).sort((a, b) =>
          a.name.localeCompare(b.name)
        ),
        payers: Array.from(payerMap.values()).sort((a, b) =>
          a.name.localeCompare(b.name)
        ),
      };
    },
  });

  const data = claimsQuery.data;
  const items = data?.items ?? [];
  const summary = overviewQuery.data?.summary ?? data?.summary;
  const accountOptions =
    overviewQuery.data?.accounts.length
      ? overviewQuery.data.accounts
      : (data?.accounts ?? []);
  const payerOptions =
    overviewQuery.data?.payers.length
      ? overviewQuery.data.payers
      : (data?.payers ?? []);
  const total = data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const activeTabMeta = TABS.find((t) => t.id === view) ?? TABS[0];

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">
            Work Queue
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Focus on urgent appeal deadlines, verify missing dates, and recover open hospital balances.
          </p>
        </div>

        <button
          type="button"
          onClick={() => {
            void claimsQuery.refetch();
            void overviewQuery.refetch();
          }}
          disabled={claimsQuery.isFetching || overviewQuery.isFetching}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 shadow-2xs transition-colors hover:bg-slate-50 disabled:opacity-60"
        >
          <RefreshCw
            className={`h-4 w-4 ${claimsQuery.isFetching || overviewQuery.isFetching ? 'animate-spin' : ''}`}
          />
          <span>Refresh</span>
        </button>
      </div>

      {/* Summary Strip */}
      <section
        aria-label="Queue summary"
        className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4"
      >
        <button
          type="button"
          onClick={() => updateParams({ view: 'today', has_flags: null, page: null })}
          className="group rounded-xl border border-rose-200 bg-white p-4 text-left shadow-2xs transition-all hover:border-rose-300 hover:shadow-sm"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-rose-700">
              Critical ≤14d
            </span>
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-rose-50 text-rose-600">
              <Clock className="h-4 w-4" />
            </div>
          </div>
          <div className="mt-2 text-2xl font-bold tabular-nums text-slate-900">
            {summary ? summary.critical_14d_count : '—'}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            Appeal deadline within 14 days
          </div>
        </button>

        <button
          type="button"
          onClick={() => updateParams({ view: 'exceptions', page: null })}
          className="group rounded-xl border border-amber-200 bg-white p-4 text-left shadow-2xs transition-all hover:border-amber-300 hover:shadow-sm"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-amber-800">
              Needs Date Check
            </span>
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-amber-50 text-amber-600">
              <CalendarX2 className="h-4 w-4" />
            </div>
          </div>
          <div className="mt-2 text-2xl font-bold tabular-nums text-slate-900">
            {summary ? summary.needs_date_check_count : '—'}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            Missing or placeholder denial date
          </div>
        </button>

        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-blue-900">
              Open Balance
            </span>
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-blue-50 text-blue-800">
              <DollarSign className="h-4 w-4" />
            </div>
          </div>
          <div className="mt-2 text-2xl font-bold tabular-nums text-slate-900">
            {summary ? formatUsd(summary.open_balance_cents) : '—'}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            Remaining owed on open claims
          </div>
        </div>

        <button
          type="button"
          onClick={() =>
            updateParams({
              view: 'exceptions',
              has_flags: 'true',
              page: null,
            })
          }
          className="group rounded-xl border border-slate-200 bg-white p-4 text-left shadow-2xs transition-all hover:border-amber-300 hover:shadow-sm"
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-slate-700">
              Data Alerts
            </span>
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-amber-50 text-amber-600">
              <AlertTriangle className="h-4 w-4" />
            </div>
          </div>
          <div className="mt-2 text-2xl font-bold tabular-nums text-slate-900">
            {summary ? summary.data_alerts_count : '—'}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            Claims flagged for review
          </div>
        </button>
      </section>

      {/* Main Queue Card */}
      <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs">
        {/* View Tabs */}
        <div className="border-b border-slate-200 bg-slate-50/70 px-4 pt-3 sm:px-6">
          <div
            role="tablist"
            aria-label="Work queue views"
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
                    'inline-flex items-center gap-2 border-b-2 px-3 py-2.5 text-sm font-semibold transition-colors',
                    active
                      ? 'border-blue-800 text-blue-900'
                      : 'border-transparent text-slate-600 hover:border-slate-300 hover:text-slate-900',
                  ].join(' ')}
                >
                  <span>{tab.label}</span>
                  {tabCount !== undefined && (
                    <span
                      className={[
                        'rounded-full px-2 py-0.5 text-xs tabular-nums',
                        active
                          ? 'bg-blue-100 text-blue-900'
                          : 'bg-slate-200/80 text-slate-700',
                      ].join(' ')}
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
        <div className="border-b border-slate-200 px-4 py-4 sm:px-6">
          <p className="mb-3 text-xs text-slate-500">{activeTabMeta.description}</p>

          <div className="grid gap-3 md:grid-cols-12">
            <div className="relative md:col-span-4">
              <Search className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input
                type="search"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder="Search claim #, patient, hospital, payer…"
                aria-label="Search claims"
                className="w-full rounded-lg border border-slate-300 bg-white py-2 pr-3 pl-9 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20 focus:outline-none"
              />
            </div>

            <div className="md:col-span-3">
              <select
                aria-label="Filter by hospital"
                value={accountId}
                onChange={(e) =>
                  updateParams({ account_id: e.target.value || null, page: null })
                }
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-700 focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20 focus:outline-none"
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
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-700 focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20 focus:outline-none"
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
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-700 focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20 focus:outline-none"
              >
                <option value="">All Statuses</option>
                {CLAIM_STATUSES.map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </select>
            </div>

            <div className="flex items-center justify-end md:col-span-1">
              {hasActiveFilters ? (
                <button
                  type="button"
                  onClick={clearAllFilters}
                  title="Clear all filters"
                  className="inline-flex w-full items-center justify-center gap-1 rounded-lg border border-slate-300 bg-slate-50 px-2.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                >
                  <FilterX className="h-3.5 w-3.5" />
                  <span>Reset</span>
                </button>
              ) : (
                <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs font-medium text-slate-600">
                  <input
                    type="checkbox"
                    checked={hasFlags}
                    onChange={(e) =>
                      updateParams({
                        has_flags: e.target.checked ? 'true' : null,
                        page: null,
                      })
                    }
                    className="h-4 w-4 rounded border-slate-300 text-blue-800 focus:ring-blue-600"
                  />
                  <span>Alerts</span>
                </label>
              )}
            </div>
          </div>

          {hasActiveFilters && (
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700">
                <input
                  type="checkbox"
                  checked={hasFlags}
                  onChange={(e) =>
                    updateParams({
                      has_flags: e.target.checked ? 'true' : null,
                      page: null,
                    })
                  }
                  className="h-3.5 w-3.5 rounded border-slate-300 text-blue-800 focus:ring-blue-600"
                />
                <span>Data alerts only</span>
              </label>
              <span className="text-xs text-slate-500">
                Showing {total} matching {total === 1 ? 'claim' : 'claims'}
              </span>
            </div>
          )}
        </div>

        {/* Error State */}
        {claimsQuery.isError && (
          <div className="p-6">
            <div className="flex flex-col items-start justify-between gap-4 rounded-xl border border-rose-200 bg-rose-50 p-4 sm:flex-row sm:items-center">
              <div className="flex items-start gap-3">
                <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-rose-600" />
                <div>
                  <h3 className="text-sm font-semibold text-rose-900">
                    Could not load claims
                  </h3>
                  <p className="mt-0.5 text-sm text-rose-800">
                    {claimsQuery.error instanceof ApiError
                      ? claimsQuery.error.detail
                      : 'An unexpected error occurred while fetching the work queue.'}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => void claimsQuery.refetch()}
                className="shrink-0 rounded-lg bg-rose-700 px-3.5 py-2 text-xs font-semibold text-white hover:bg-rose-800"
              >
                Try Again
              </button>
            </div>
          </div>
        )}

        {/* Loading State */}
        {claimsQuery.isLoading && !claimsQuery.isError && (
          <div className="divide-y divide-slate-100 px-6 py-4">
            {Array.from({ length: 6 }).map((_, idx) => (
              <div key={idx} className="flex items-center justify-between gap-4 py-4">
                <div className="space-y-2">
                  <div className="h-4 w-44 animate-pulse rounded bg-slate-200" />
                  <div className="h-3 w-64 animate-pulse rounded bg-slate-100" />
                </div>
                <div className="h-6 w-28 animate-pulse rounded-full bg-slate-200" />
                <div className="h-4 w-24 animate-pulse rounded bg-slate-200" />
              </div>
            ))}
          </div>
        )}

        {/* Empty State */}
        {!claimsQuery.isLoading && !claimsQuery.isError && items.length === 0 && (
          <div className="px-6 py-14 text-center">
            <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-slate-100 text-slate-500">
              <Search className="h-5 w-5" />
            </div>
            <h3 className="mt-3 text-base font-semibold text-slate-900">
              {hasActiveFilters
                ? 'No claims match your filters'
                : 'No claims in this view'}
            </h3>
            <p className="mx-auto mt-1 max-w-md text-sm text-slate-500">
              {hasActiveFilters
                ? 'Try clearing one or more filters or switching to another tab.'
                : 'If you have not loaded data yet, upload hospital claim CSVs on the Import Data page.'}
            </p>
            <div className="mt-5 flex flex-wrap items-center justify-center gap-3">
              {hasActiveFilters && (
                <button
                  type="button"
                  onClick={clearAllFilters}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50"
                >
                  <FilterX className="h-4 w-4" />
                  <span>Clear Filters</span>
                </button>
              )}
              <Link
                to="/import"
                className="inline-flex items-center gap-1.5 rounded-lg bg-blue-900 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800"
              >
                <Upload className="h-4 w-4" />
                <span>Import Claims Data</span>
              </Link>
            </div>
          </div>
        )}

        {/* Claims Table */}
        {!claimsQuery.isLoading && !claimsQuery.isError && items.length > 0 && (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-left">
              <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wide text-slate-500">
                <tr>
                  <th scope="col" className="py-3 pr-3 pl-4 sm:pl-6">
                    Claim
                  </th>
                  <th scope="col" className="px-3 py-3">
                    Appeal Deadline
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
              <tbody className="divide-y divide-slate-100 bg-white text-sm">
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
        {!claimsQuery.isLoading && !claimsQuery.isError && total > PAGE_SIZE && (
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 bg-slate-50/70 px-4 py-3 sm:px-6">
            <div className="text-xs text-slate-600">
              Showing{' '}
              <span className="font-semibold text-slate-900">
                {(page - 1) * PAGE_SIZE + 1}
              </span>
              –
              <span className="font-semibold text-slate-900">
                {Math.min(page * PAGE_SIZE, total)}
              </span>{' '}
              of <span className="font-semibold text-slate-900">{total}</span>{' '}
              claims
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={page <= 1}
                onClick={() => updateParams({ page: String(page - 1) })}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
              >
                <ChevronLeft className="h-3.5 w-3.5" />
                <span>Previous</span>
              </button>
              <span className="text-xs font-medium text-slate-600 tabular-nums">
                Page {page} of {totalPages}
              </span>
              <button
                type="button"
                disabled={page >= totalPages}
                onClick={() => updateParams({ page: String(page + 1) })}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
              >
                <span>Next</span>
                <ChevronRight className="h-3.5 w-3.5" />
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
  const paidRatio =
    claim.expected_amount_cents > 0
      ? Math.min(
          100,
          Math.round((claim.paid_amount_cents / claim.expected_amount_cents) * 100)
        )
      : 0;

  return (
    <tr
      onClick={onOpen}
      className="group cursor-pointer transition-colors hover:bg-blue-50/40"
    >
      <td className="py-3.5 pr-3 pl-4 align-top sm:pl-6">
        <div className="flex items-center gap-1.5">
          <Link
            to={`/claims/${claim.id}`}
            onClick={(e) => e.stopPropagation()}
            className="font-semibold text-blue-900 group-hover:underline"
          >
            #{claim.normalized_claim_number}
          </Link>
          {claim.patient_ref && (
            <span className="text-xs text-slate-400">· {claim.patient_ref}</span>
          )}
        </div>
        {claim.denial_reason && (
          <div className="mt-0.5 text-xs text-slate-500">
            {claim.denial_reason}
          </div>
        )}
        {claim.flags.length > 0 && (
          <div className="mt-1.5 flex flex-wrap gap-1">
            {claim.flags.slice(0, 2).map((flag) => (
              <FlagBadge key={flag.code} flag={flag} />
            ))}
            {claim.flags.length > 2 && (
              <span className="inline-flex items-center rounded-md bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-600">
                +{claim.flags.length - 2} more
              </span>
            )}
          </div>
        )}
      </td>

      <td className="px-3 py-3.5 align-top whitespace-nowrap">
        <DeadlineBadge
          appealDeadline={claim.appeal_deadline}
          daysUntil={claim.days_until_deadline}
          status={claim.status}
          needsDateCheck={claim.needs_date_check}
        />
      </td>

      <td className="px-3 py-3.5 align-top">
        <div className="font-medium text-slate-900">{claim.hospital_name}</div>
        <div className="text-xs text-slate-500">{claim.account_id}</div>
      </td>

      <td className="px-3 py-3.5 align-top">
        {claim.payer_name ? (
          <div className="text-slate-800">{claim.payer_name}</div>
        ) : (
          <span className="inline-flex items-center gap-1 text-xs font-medium text-amber-700">
            <AlertTriangle className="h-3.5 w-3.5" />
            Missing payer
          </span>
        )}
        {claim.date_of_service && (
          <div className="text-xs text-slate-500">
            DOS {formatDate(claim.date_of_service)}
          </div>
        )}
      </td>

      <td className="px-3 py-3.5 align-top whitespace-nowrap">
        <StatusBadge status={claim.status} />
        {claim.next_follow_up && (
          <div className="mt-1 text-[11px] text-slate-500">
            Follow up {formatDate(claim.next_follow_up)}
          </div>
        )}
      </td>

      <td className="px-3 py-3.5 text-right align-top whitespace-nowrap">
        <div className="tabular-nums text-xs font-medium text-slate-900">
          <span className="text-emerald-700">
            {formatUsd(claim.paid_amount_cents)}
          </span>{' '}
          <span className="text-slate-400">/</span>{' '}
          <span>{formatUsd(claim.expected_amount_cents)}</span>
        </div>
        <div className="mt-1.5 ml-auto h-1.5 w-24 overflow-hidden rounded-full bg-slate-100">
          <div
            className="h-full rounded-full bg-emerald-500 transition-all"
            style={{ width: `${paidRatio}%` }}
          />
        </div>
      </td>

      <td className="py-3.5 pr-4 pl-3 text-right align-top whitespace-nowrap sm:pr-6">
        <div className="flex items-center justify-end gap-2">
          <span
            className={`font-semibold tabular-nums ${
              claim.remaining_owed_cents > 0 ? 'text-slate-900' : 'text-emerald-700'
            }`}
          >
            {formatUsd(claim.remaining_owed_cents)}
          </span>
          <ArrowRight className="h-4 w-4 text-slate-300 transition-transform group-hover:translate-x-0.5 group-hover:text-blue-700" />
        </div>
      </td>
    </tr>
  );
}
