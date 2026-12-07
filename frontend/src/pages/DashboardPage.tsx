import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery } from '@tanstack/react-query';
import {
  AlertCircle,
  AlertTriangle,
  Building2,
  Calendar,
  DollarSign,
  Loader2,
  RefreshCw,
  Shield,
  Sparkles,
  TrendingUp,
  Upload,
} from 'lucide-react';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { api, ApiError } from '../lib/api';
import {
  formatDateTime,
  formatMonthLabel,
  formatUsd,
  formatUsdCompact,
} from '../lib/format';
import type { AiNarrativeResponse } from '../types/api';

function formatTooltipUsd(value: number | string | ReadonlyArray<number | string> | undefined): string {
  const num = Array.isArray(value) ? Number(value[0]) : Number(value ?? 0);
  if (Number.isNaN(num)) return '$0.00';
  return formatUsd(num);
}

export function DashboardPage() {
  const [selectedMonth, setSelectedMonth] = useState<string>('');
  const [narrative, setNarrative] = useState<AiNarrativeResponse | null>(null);
  const [narrativeError, setNarrativeError] = useState<string | null>(null);

  const dashboardQuery = useQuery({
    queryKey: ['dashboard', selectedMonth],
    queryFn: () => api.getDashboardRecovery(selectedMonth || undefined),
    placeholderData: (prev) => prev,
  });

  const narrativeMutation = useMutation({
    mutationFn: () =>
      api.generateDashboardAiNarrative(selectedMonth || undefined),
    onSuccess: (res) => {
      setNarrative(res);
      setNarrativeError(null);
    },
    onError: (err) => {
      if (err instanceof ApiError) {
        setNarrativeError(
          err.status === 503 || err.status === 502 || err.status === 0
            ? 'AI executive narrative is currently unavailable. Dashboard metrics and charts remain live.'
            : err.detail
        );
      } else {
        setNarrativeError(
          'AI executive narrative is currently unavailable. Please try again later.'
        );
      }
    },
  });

  const data = dashboardQuery.data;
  const kpis = data?.kpis;
  const overTime = data?.over_time ?? [];
  const byHospital = data?.by_hospital ?? [];
  const byPayer = data?.by_payer ?? [];
  const availableMonths = data?.available_months ?? [];

  const hasChartData =
    overTime.length > 0 || byHospital.length > 0 || byPayer.length > 0;
  const hasHospitalRemaining = byHospital.some(
    (h) => h.remaining_owed_cents > 0
  );
  const hasPayerRemaining = byPayer.some((p) => p.remaining_owed_cents > 0);
  const activeMonthLabel = data?.month
    ? formatMonthLabel(data.month)
    : selectedMonth
      ? formatMonthLabel(selectedMonth)
      : 'Selected Month';

  return (
    <div className="space-y-6">
      {/* Header + Month Filter */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">
            Recovery Dashboard
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Track verified recoveries from matched payments across hospitals, payers, and months.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <div className="flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-1.5 shadow-2xs">
            <Calendar className="h-4 w-4 text-slate-400" />
            <label htmlFor="dashboard-month-filter" className="sr-only">
              Filter by month
            </label>
            <select
              id="dashboard-month-filter"
              value={selectedMonth}
              onChange={(e) => {
                setSelectedMonth(e.target.value);
                setNarrative(null);
                setNarrativeError(null);
              }}
              className="bg-transparent text-sm font-medium text-slate-800 focus:outline-none"
            >
              <option value="">All Months</option>
              {availableMonths.map((month) => (
                <option key={month} value={month}>
                  {formatMonthLabel(month)}
                </option>
              ))}
            </select>
          </div>

          <button
            type="button"
            onClick={() => void dashboardQuery.refetch()}
            disabled={dashboardQuery.isFetching}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 shadow-2xs hover:bg-slate-50 disabled:opacity-60"
          >
            <RefreshCw
              className={`h-4 w-4 ${dashboardQuery.isFetching ? 'animate-spin' : ''}`}
            />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      {/* Error Banner */}
      {dashboardQuery.isError && (
        <div className="flex flex-col items-start justify-between gap-4 rounded-2xl border border-rose-200 bg-rose-50 p-5 sm:flex-row sm:items-center">
          <div className="flex items-start gap-3">
            <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-rose-600" />
            <div>
              <h2 className="text-sm font-semibold text-rose-900">
                Could not load recovery metrics
              </h2>
              <p className="mt-0.5 text-sm text-rose-800">
                {dashboardQuery.error instanceof ApiError
                  ? dashboardQuery.error.detail
                  : 'An unexpected error occurred while fetching dashboard data.'}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => void dashboardQuery.refetch()}
            className="rounded-lg bg-rose-700 px-3.5 py-2 text-xs font-semibold text-white hover:bg-rose-800"
          >
            Try Again
          </button>
        </div>
      )}

      {/* KPI Strip */}
      <section
        aria-label="Key recovery metrics"
        className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4"
      >
        <div className="rounded-2xl border border-emerald-200 bg-white p-5 shadow-2xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-emerald-700">
              Verified Recovered
            </span>
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-emerald-50 text-emerald-700">
              <DollarSign className="h-4 w-4" />
            </div>
          </div>
          <div className="mt-2.5 text-2xl font-bold tabular-nums text-slate-900">
            {kpis ? formatUsd(kpis.total_recovered_cents) : '—'}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            {kpis
              ? `${kpis.total_matched_payment_count} matched ${kpis.total_matched_payment_count === 1 ? 'payment' : 'payments'}`
              : 'Matched payments only'}
          </div>
        </div>

        <div className="rounded-2xl border border-blue-200 bg-white p-5 shadow-2xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-blue-900">
              {activeMonthLabel}
            </span>
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-blue-50 text-blue-800">
              <Calendar className="h-4 w-4" />
            </div>
          </div>
          <div className="mt-2.5 text-2xl font-bold tabular-nums text-slate-900">
            {kpis ? formatUsd(kpis.this_month_recovered_cents) : '—'}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            Verified cash recovered in period
          </div>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-slate-600">
              Open Balance
            </span>
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-50 text-indigo-700">
              <TrendingUp className="h-4 w-4" />
            </div>
          </div>
          <div className="mt-2.5 text-2xl font-bold tabular-nums text-slate-900">
            {kpis ? formatUsd(kpis.open_balance_cents) : '—'}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            {kpis
              ? `${kpis.recovery_rate_pct.toFixed(1)}% recovered of active pipeline`
              : 'Remaining owed on open claims'}
          </div>
        </div>

        <div className="rounded-2xl border border-amber-200 bg-white p-5 shadow-2xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-amber-800">
              Quarantined Payments
            </span>
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-amber-50 text-amber-600">
              <AlertTriangle className="h-4 w-4" />
            </div>
          </div>
          <div className="mt-2.5 text-2xl font-bold tabular-nums text-slate-900">
            {kpis ? formatUsd(kpis.unmatched_payments_cents) : '—'}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            {kpis
              ? `${kpis.unmatched_payments_count} unmatched ${kpis.unmatched_payments_count === 1 ? 'payment' : 'payments'} held`
              : 'Excluded from verified paid'}
          </div>
        </div>
      </section>

      {/* AI Executive Narrative */}
      <section className="rounded-2xl border border-blue-200 bg-gradient-to-r from-blue-50/70 via-white to-white p-5 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-blue-900 text-white">
              <Sparkles className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                AI Recovery Narrative
              </h2>
              <p className="text-xs text-slate-500">
                Plain-English brief highlighting recovery momentum, top payers, and bottlenecks.
              </p>
            </div>
            <span className="inline-flex items-center gap-1 rounded-full bg-white px-2.5 py-0.5 text-[11px] font-semibold text-blue-900 ring-1 ring-inset ring-blue-200">
              <Shield className="h-3 w-3 text-blue-700" />
              <span>PHI redacted · Read-only</span>
            </span>
          </div>

          <button
            type="button"
            onClick={() => narrativeMutation.mutate()}
            disabled={narrativeMutation.isPending}
            className="inline-flex items-center gap-2 rounded-lg bg-blue-900 px-4 py-2 text-sm font-semibold text-white shadow-2xs transition-colors hover:bg-blue-800 disabled:opacity-60"
          >
            {narrativeMutation.isPending ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                <span>Generating…</span>
              </>
            ) : (
              <>
                <Sparkles className="h-4 w-4" />
                <span>
                  {narrative ? 'Regenerate Narrative' : 'Generate Narrative'}
                </span>
              </>
            )}
          </button>
        </div>

        {narrativeError && (
          <div
            role="alert"
            className="mt-4 flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50 p-3.5 text-xs text-amber-900"
          >
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
            <div>
              <span className="font-semibold">AI Narrative Unavailable: </span>
              <span>{narrativeError}</span>
            </div>
          </div>
        )}

        {narrative && !narrativeMutation.isPending && (
          <div className="mt-4 rounded-xl border border-slate-200 bg-white p-4">
            <p className="text-sm leading-relaxed whitespace-pre-line text-slate-700">
              {narrative.narrative}
            </p>
            {narrative.highlights.length > 0 && (
              <ul className="mt-3 grid gap-2 border-t border-slate-100 pt-3 sm:grid-cols-2">
                {narrative.highlights.map((item, idx) => (
                  <li
                    key={idx}
                    className="flex items-start gap-2 text-xs text-slate-700"
                  >
                    <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-blue-700" />
                    <span>{item}</span>
                  </li>
                ))}
              </ul>
            )}
            {(narrative.model || narrative.generated_at) && (
              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                {narrative.model && <span>Model: {narrative.model}</span>}
                {narrative.generated_at && (
                  <span>Generated {formatDateTime(narrative.generated_at)}</span>
                )}
              </div>
            )}
          </div>
        )}
      </section>

      {/* Loading State */}
      {dashboardQuery.isLoading && !dashboardQuery.isError && (
        <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center shadow-xs">
          <div className="inline-flex items-center gap-2.5 text-sm font-medium text-slate-600">
            <Loader2 className="h-5 w-5 animate-spin text-blue-800" />
            <span>Loading recovery charts…</span>
          </div>
        </div>
      )}

      {/* Empty State */}
      {!dashboardQuery.isLoading && !dashboardQuery.isError && !hasChartData && (
        <div className="rounded-2xl border border-slate-200 bg-white p-12 text-center shadow-xs">
          <Building2 className="mx-auto h-10 w-10 text-slate-300" />
          <h3 className="mt-3 text-base font-semibold text-slate-900">
            No recovery data available yet
          </h3>
          <p className="mx-auto mt-1 max-w-md text-sm text-slate-500">
            Import your hospital accounts, claims, and payments CSV files to populate recovery trends and breakdowns.
          </p>
          <Link
            to="/import"
            className="mt-4 inline-flex items-center gap-2 rounded-lg bg-blue-900 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800"
          >
            <Upload className="h-4 w-4" />
            <span>Import Claims Data</span>
          </Link>
        </div>
      )}

      {/* Charts */}
      {!dashboardQuery.isLoading && !dashboardQuery.isError && hasChartData && (
        <div className="space-y-6">
          {/* Recovery Over Time */}
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
            <div className="mb-4">
              <h2 className="text-base font-semibold text-slate-900">
                Verified Recovery Over Time
              </h2>
              <p className="text-xs text-slate-500">
                Monthly matched payments posted across all client hospitals.
              </p>
            </div>
            {overTime.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-200 p-8 text-center text-xs text-slate-500">
                No payment timeline points for the selected filter.
              </div>
            ) : (
              <div className="h-72 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart
                    data={overTime}
                    margin={{ top: 10, right: 20, left: 10, bottom: 5 }}
                  >
                    <defs>
                      <linearGradient id="recoveredFill" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor="#0f4c81" stopOpacity={0.28} />
                        <stop offset="95%" stopColor="#0f4c81" stopOpacity={0.02} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis
                      dataKey="label"
                      tick={{ fontSize: 12, fill: '#475569' }}
                    />
                    <YAxis
                      tickFormatter={(v) => formatUsdCompact(Number(v))}
                      tick={{ fontSize: 12, fill: '#475569' }}
                      width={76}
                    />
                    <Tooltip
                      formatter={(value) => [
                        formatTooltipUsd(value),
                        'Verified Recovered',
                      ]}
                      contentStyle={{
                        borderRadius: '0.75rem',
                        borderColor: '#e2e8f0',
                        fontSize: '0.8rem',
                      }}
                    />
                    <Area
                      type="monotone"
                      dataKey="recovered_cents"
                      name="Verified Recovered"
                      stroke="#0f4c81"
                      strokeWidth={2.5}
                      fill="url(#recoveredFill)"
                    />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            )}
          </section>

          {/* By Hospital & By Payer */}
          <div className="grid gap-6 lg:grid-cols-2">
            {/* By Hospital */}
            <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
              <div className="mb-4">
                <h2 className="text-base font-semibold text-slate-900">
                  Recovery by Hospital
                </h2>
                <p className="text-xs text-slate-500">
                  Verified matched cash recovered by client hospital.
                </p>
              </div>
              {byHospital.length === 0 ? (
                <div className="rounded-xl border border-dashed border-slate-200 p-8 text-center text-xs text-slate-500">
                  No hospital recovery rows for this filter.
                </div>
              ) : (
                <div className="h-80 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={byHospital}
                      layout="vertical"
                      margin={{ top: 5, right: 20, left: 10, bottom: 5 }}
                    >
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis
                        type="number"
                        tickFormatter={(v) => formatUsdCompact(Number(v))}
                        tick={{ fontSize: 11, fill: '#475569' }}
                      />
                      <YAxis
                        type="category"
                        dataKey="hospital_name"
                        width={145}
                        tick={{ fontSize: 11, fill: '#334155' }}
                      />
                      <Tooltip
                        formatter={(value, name) => [
                          formatTooltipUsd(value),
                          String(name),
                        ]}
                        contentStyle={{
                          borderRadius: '0.75rem',
                          borderColor: '#e2e8f0',
                          fontSize: '0.8rem',
                        }}
                      />
                      <Legend wrapperStyle={{ fontSize: '12px' }} />
                      <Bar
                        dataKey="recovered_cents"
                        name="Verified Paid"
                        stackId={hasHospitalRemaining ? 'a' : undefined}
                        fill="#059669"
                        radius={hasHospitalRemaining ? [0, 0, 0, 0] : [0, 4, 4, 0]}
                      />
                      {hasHospitalRemaining && (
                        <Bar
                          dataKey="remaining_owed_cents"
                          name="Remaining Owed"
                          stackId="a"
                          fill="#94a3b8"
                          radius={[0, 4, 4, 0]}
                        />
                      )}
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </section>

            {/* By Payer */}
            <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
              <div className="mb-4">
                <h2 className="text-base font-semibold text-slate-900">
                  Recovery by Payer
                </h2>
                <p className="text-xs text-slate-500">
                  Verified matched cash recovered by health plan payer.
                </p>
              </div>
              {byPayer.length === 0 ? (
                <div className="rounded-xl border border-dashed border-slate-200 p-8 text-center text-xs text-slate-500">
                  No payer recovery rows for this filter.
                </div>
              ) : (
                <div className="h-80 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={byPayer}
                      layout="vertical"
                      margin={{ top: 5, right: 20, left: 10, bottom: 5 }}
                    >
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis
                        type="number"
                        tickFormatter={(v) => formatUsdCompact(Number(v))}
                        tick={{ fontSize: 11, fill: '#475569' }}
                      />
                      <YAxis
                        type="category"
                        dataKey="payer_name"
                        width={145}
                        tick={{ fontSize: 11, fill: '#334155' }}
                      />
                      <Tooltip
                        formatter={(value, name) => [
                          formatTooltipUsd(value),
                          String(name),
                        ]}
                        contentStyle={{
                          borderRadius: '0.75rem',
                          borderColor: '#e2e8f0',
                          fontSize: '0.8rem',
                        }}
                      />
                      <Legend wrapperStyle={{ fontSize: '12px' }} />
                      <Bar
                        dataKey="recovered_cents"
                        name="Verified Paid"
                        stackId={hasPayerRemaining ? 'a' : undefined}
                        fill="#1d4ed8"
                        radius={hasPayerRemaining ? [0, 0, 0, 0] : [0, 4, 4, 0]}
                      />
                      {hasPayerRemaining && (
                        <Bar
                          dataKey="remaining_owed_cents"
                          name="Remaining Owed"
                          stackId="a"
                          fill="#cbd5e1"
                          radius={[0, 4, 4, 0]}
                        />
                      )}
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </section>
          </div>
        </div>
      )}
    </div>
  );
}
