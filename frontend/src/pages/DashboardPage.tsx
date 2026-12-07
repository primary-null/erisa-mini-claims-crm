import { useState } from "react";
import { MetricRail } from "../components/MetricRail";
import { CollapseSection } from "../components/CollapseSection";
import { LocalAiGenerate } from "../components/LocalAiGenerate";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  Calendar,
  ChartColumn,
  FileUp,
  Loader2,
  OctagonAlert,
  RotateCw,
  ShieldCheck,
} from "lucide-react";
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
} from "recharts";
import { api, ApiError } from "../lib/api";
import {
  formatAiUnavailableMessage,
  formatDateTime,
  formatMonthLabel,
  formatUsd,
  formatUsdCompact,
  quarantineDetail,
  quarantineHint,
} from "../lib/format";
import type { AiNarrativeResponse } from "../types/api";
import { HelpTip } from "../components/HelpTip";

function formatTooltipUsd(
  value: number | string | ReadonlyArray<number | string> | undefined,
): string {
  const num = Array.isArray(value) ? Number(value[0]) : Number(value ?? 0);
  if (Number.isNaN(num)) return "$0.00";
  return formatUsd(num);
}

const chart = {
  grid: "var(--chart-grid)",
  tick: "var(--chart-tick)",
  recovered: "var(--chart-recovered)",
  remaining: "var(--chart-remaining)",
};

const tooltipStyle = {
  background: "var(--surface)",
  borderColor: "var(--line)",
  color: "var(--ink)",
  fontSize: "0.8rem",
};

function PairingTable({
  group,
  rows,
}: {
  group: string;
  rows: { id: string; name: string; recovered_cents: number; remaining_owed_cents: number }[];
}) {
  if (rows.length === 0) return null;

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-xs">
        <thead className="border-b border-line text-muted">
          <tr>
            <th scope="col" className="py-1.5 pr-3 font-medium">{group}</th>
            <th scope="col" className="px-2 py-1.5 text-right font-medium">Verified paid</th>
            <th scope="col" className="py-1.5 pl-2 text-right font-medium">Remaining owed</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-line tabular-nums">
          {rows.map((row) => (
            <tr key={row.id}>
              <th scope="row" className="py-1.5 pr-3 font-medium text-ink">{row.name}</th>
              <td className="whitespace-nowrap px-2 text-right text-ok">{formatUsd(row.recovered_cents)}</td>
              <td className="whitespace-nowrap pl-2 text-right text-ink">{formatUsd(row.remaining_owed_cents)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function DashboardPage() {
  const navigate = useNavigate();
  const [selectedMonth, setSelectedMonth] = useState<string>("");
  const [narrative, setNarrative] = useState<AiNarrativeResponse | null>(null);
  const [narrativeError, setNarrativeError] = useState<string | null>(null);

  const dashboardQuery = useQuery({
    queryKey: ["dashboard", selectedMonth],
    queryFn: () => api.getDashboardRecovery(selectedMonth || undefined),
    placeholderData: (prev) => prev,
  });

  const allTimeQuery = useQuery({
    queryKey: ["dashboard", ""],
    queryFn: () => api.getDashboardRecovery(),
    enabled: Boolean(selectedMonth),
  });

  const narrativeMutation = useMutation({
    mutationFn: () => api.generateDashboardAiNarrative(selectedMonth || undefined),
  });

  function generateNarrative() {
    narrativeMutation.mutate(undefined, {
      onSuccess: (res) => {
        setNarrative(res);
        setNarrativeError(null);
      },
      onError: (err) => {
        const keepWorking =
          "You can still review verified payments and open balances below.";
        if (err instanceof ApiError) {
          setNarrativeError(
            formatAiUnavailableMessage(err.status, err.detail, keepWorking),
          );
        } else {
          setNarrativeError(keepWorking);
        }
      },
    });
  }

  const data = dashboardQuery.data;
  const kpis = data?.kpis;
  const overTime = data?.over_time ?? [];
  const byHospital = data?.by_hospital ?? [];
  const byPayer = data?.by_payer ?? [];
  const availableMonths = data?.available_months ?? [];

  const hasChartData =
    overTime.length > 0 || byHospital.length > 0 || byPayer.length > 0;
  const allTimeRecovered = selectedMonth
    ? allTimeQuery.data?.kpis.total_recovered_cents
    : kpis?.total_recovered_cents;
  const periodKpiLabel = selectedMonth
    ? formatMonthLabel(selectedMonth)
    : "This calendar month";

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="page-head tone-ok">
          <p className="kicker">Overview</p>
          <h1 className="text-xl font-semibold tracking-tight text-ink">
            Recovery Dashboard
          </h1>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <div className="flex items-center gap-2 border border-line-strong bg-surface px-3 py-1.5 ">
            <Calendar aria-hidden="true" className="h-4 w-4 text-dim" />
            <label htmlFor="dashboard-month-filter" className="sr-only">
              Filter by month
            </label>
            <select
              id="dashboard-month-filter"
              value={selectedMonth}
              onChange={(e) => {
                narrativeMutation.reset();
                setSelectedMonth(e.target.value);
                setNarrative(null);
                setNarrativeError(null);
              }}
              className="bg-transparent text-sm font-medium text-ink-soft focus:outline-none"
            >
              <option value="">All Months</option>
              {availableMonths.map((month) => (
                <option key={month} value={month}>
                  {formatMonthLabel(month)}
                </option>
              ))}
            </select>
          </div>
          <HelpTip topic="dashboard.month" />

          <button
            type="button"
            onClick={() => void dashboardQuery.refetch()}
            disabled={dashboardQuery.isFetching}
            className="inline-flex items-center gap-1.5 border border-line-strong bg-surface px-3 py-2 text-sm font-medium text-ink-soft hover:bg-lift disabled:opacity-60"
          >
            <RotateCw
              aria-hidden="true"
              className={`h-4 w-4 ${dashboardQuery.isFetching ? "animate-spin" : ""}`}
            />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      {/* Error Banner */}
      {dashboardQuery.isError && (
        <div className="flex flex-col items-start justify-between gap-4 border border-critical/30 bg-critical-soft p-5 sm:flex-row sm:items-center">
          <div className="flex items-start gap-3">
            <OctagonAlert aria-hidden="true" className="mt-0.5 h-5 w-5 shrink-0 text-critical" />
            <div>
              <h2 className="text-sm font-semibold text-critical">
                Could not load recovery metrics
              </h2>
              <p className="mt-0.5 text-sm text-critical">
                {dashboardQuery.error instanceof ApiError
                  ? dashboardQuery.error.detail
                  : "An unexpected error occurred while fetching dashboard data."}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => void dashboardQuery.refetch()}
            className=" bg-critical px-3.5 py-2 text-xs font-semibold text-on-accent hover:bg-critical"
          >
            Try Again
          </button>
        </div>
      )}

      <MetricRail
        label="Key recovery metrics"
        tourId="dashboard-kpis"
        help={
          <HelpTip
            topic="dashboard.kpis"
            vars={{ quarantined: kpis?.unmatched_payments_count }}
          />
        }
        pairs={[
          {
            label: "Posted cash",
            items: [
                {
                  id: "recovered",
                  label: "Verified recovered",
                  value: kpis ? formatUsd(kpis.total_recovered_cents) : "—",
                  hint: kpis
                    ? `${kpis.total_matched_payment_count} matched ${kpis.total_matched_payment_count === 1 ? "payment" : "payments"}`
                    : "Matched payments only",
                  detail: kpis && `${formatUsd(kpis.total_recovered_cents)} verified recovered across ${kpis.total_matched_payment_count} matched payments. ${formatUsd(kpis.open_balance_cents)} remaining in the open pipeline.`,
                  tone: "ok",
                  emphasis: "hero",
                },
                {
                  id: "period",
                  label: periodKpiLabel,
                  value: kpis ? formatUsd(kpis.this_month_recovered_cents) : "—",
                  hint: selectedMonth
                    ? "Cash recovered in selected month"
                    : "Cash recovered this calendar month",
                  detail: kpis && !dashboardQuery.isPlaceholderData && (
                    <>
                      <div>{periodKpiLabel} / {formatUsd(kpis.this_month_recovered_cents)} verified paid</div>
                      {allTimeRecovered !== undefined && <div>All-time verified paid {formatUsd(allTimeRecovered)}</div>}
                    </>
                  ),
                },
            ],
          },
          {
            label: "Still out",
            items: [
                {
                  id: "open",
                  label: "Open pipeline",
                  value: kpis ? formatUsd(kpis.open_balance_cents) : "—",
                  hint: "Remaining owed on open claims, all time",
                  detail: kpis && `${formatUsd(kpis.open_balance_cents)} still owed on open claims, whichever month is selected.`,
                },
                {
                  id: "quarantine",
                  label: "Quarantined",
                  onClick: () => void navigate("/import"),
                  value: kpis ? formatUsd(kpis.unmatched_payments_cents) : "—",
                  hint: kpis
                    ? quarantineHint(kpis)
                    : "Excluded from verified paid",
                  detail: kpis && quarantineDetail(kpis),
                  tone:
                    kpis && kpis.unmatched_payments_count > 0 ? "warn" : "default",
                },
            ],
          },
        ]}
      />

      {(byHospital.length > 0 || byPayer.length > 0) && (
        <CollapseSection
          id="dashboard-top-pairings"
          title="Top hospitals & payers"
          defaultOpen
          className="border border-line bg-surface px-4 py-3"
        >
          <div className="grid gap-x-6 gap-y-3 md:grid-cols-2">
            <PairingTable
              group="Hospital"
              rows={byHospital.slice(0, 3).map((row) => ({
                ...row,
                id: row.account_id,
                name: row.hospital_name,
              }))}
            />
            <PairingTable
              group="Payer"
              rows={byPayer.slice(0, 3).map((row) => ({
                ...row,
                id: row.payer_id,
                name: row.payer_name,
              }))}
            />
          </div>
        </CollapseSection>
      )}

      <CollapseSection
        id="dashboard-recovery-brief"
        title={
          <>
            Recovery brief
            <span className="inline-flex items-center gap-1 bg-lift px-2 py-0.5 font-mono text-[10px] font-medium tracking-wide text-muted uppercase">
              <ShieldCheck aria-hidden="true" className="h-3.5 w-3.5" />
              PHI redacted
            </span>
          </>
        }
        openOn={narrativeError ? narrativeMutation.submittedAt : narrative}
        className="border border-line bg-surface px-4 py-3"
        action={
          <LocalAiGenerate
            label={narrative ? "Refresh Summary" : "Generate Summary"}
            pending={narrativeMutation.isPending}
            onGenerate={generateNarrative}
            className="inline-flex items-center gap-2 border border-line bg-surface px-3 py-1.5 text-[13px] font-medium text-ink-soft hover:bg-lift disabled:opacity-60"
          />
        }
      >
        <p className="text-xs text-dim">Optional recap. Totals still come from posted payments.</p>

        {narrativeError && (
          <div
            role="alert"
            className="mt-4 flex items-start gap-2.5 border border-warn/30 bg-warn-soft p-3.5 text-xs text-warn"
          >
            <AlertTriangle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-warn" />
            <div>
              <span className="font-semibold">AI summary unavailable. </span>
              <span>{narrativeError}</span>
            </div>
          </div>
        )}

        {narrative && !narrativeMutation.isPending && (
          <div className="mt-4 border border-line bg-surface p-4">
            <p className="text-sm leading-relaxed whitespace-pre-line text-ink-soft">
              {narrative.narrative}
            </p>
            {narrative.highlights.length > 0 && (
              <ul className="mt-3 grid gap-2 border-t border-line pt-3 sm:grid-cols-2">
                {narrative.highlights.map((item, idx) => (
                  <li
                    key={idx}
                    className="flex items-start gap-2 text-xs text-ink-soft"
                  >
                    <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-accent" />
                    <span>{item}</span>
                  </li>
                ))}
              </ul>
            )}
            {narrative.generated_at && (
              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-[11px] text-dim">
                <span>Generated {formatDateTime(narrative.generated_at)}</span>
              </div>
            )}
          </div>
        )}
      </CollapseSection>

      {/* Loading State */}
      {dashboardQuery.isLoading && !dashboardQuery.isError && (
        <div className=" border border-line bg-surface p-10 text-center ">
          <div className="inline-flex items-center gap-2.5 text-sm font-medium text-muted">
            <Loader2 aria-hidden="true" className="h-5 w-5 animate-spin text-accent-fg" />
            <span>Loading recovery charts…</span>
          </div>
        </div>
      )}

      {/* Empty State */}
      {!dashboardQuery.isLoading &&
        !dashboardQuery.isError &&
        !hasChartData && (
          <div className=" border border-line bg-surface p-12 text-center ">
            <ChartColumn aria-hidden="true" className="mx-auto h-10 w-10 text-line-strong" />
            <h3 className="mt-3 text-base font-semibold text-ink">
              No recovery data available yet
            </h3>
            <p className="mx-auto mt-1 max-w-md text-sm text-dim">
              Import your hospital accounts, claims, and payments CSV files to
              populate recovery trends and breakdowns.
            </p>
            <Link
              to="/import"
              className="mt-4 inline-flex items-center gap-2 bg-accent px-4 py-2 text-sm font-semibold text-on-accent hover:bg-accent-hover"
            >
              <FileUp aria-hidden="true" className="h-4 w-4" />
              <span>Import Claims Data</span>
            </Link>
          </div>
        )}

      {/* Charts */}
      {!dashboardQuery.isLoading && !dashboardQuery.isError && hasChartData && (
        <div className="space-y-6">
          {/* Recovery Over Time */}
          <CollapseSection
            id="dashboard-over-time"
            title={<span className="text-base">Verified Recovery Over Time</span>}
            defaultOpen
            className="border-t-2 border-ink pt-3"
          >
            <div className="mb-4">
              <p className="text-xs text-dim">
                Monthly matched payments posted across all client hospitals.
              </p>
            </div>
            {overTime.length === 0 ? (
              <div className=" border border-dashed border-line p-8 text-center text-xs text-dim">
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
                      <linearGradient
                        id="recoveredFill"
                        x1="0"
                        y1="0"
                        x2="0"
                        y2="1"
                      >
                        <stop
                          offset="5%"
                          stopColor={chart.recovered}
                          stopOpacity={0.28}
                        />
                        <stop
                          offset="95%"
                          stopColor={chart.recovered}
                          stopOpacity={0.02}
                        />
                      </linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" stroke={chart.grid} />
                    <XAxis
                      dataKey="label"
                      tick={{ fontSize: 12, fill: chart.tick }}
                    />
                    <YAxis
                      tickFormatter={(v) => formatUsdCompact(Number(v))}
                      tick={{ fontSize: 12, fill: chart.tick }}
                      width={76}
                    />
                    <Tooltip
                      formatter={(value) => [
                        formatTooltipUsd(value),
                        "Verified Recovered",
                      ]}
                      contentStyle={tooltipStyle}
                      itemStyle={{ color: "var(--ink)" }}
                    />
                    <Area
                      type="monotone"
                      dataKey="recovered_cents"
                      name="Verified Recovered"
                      stroke={chart.recovered}
                      strokeWidth={2.5}
                      fill="url(#recoveredFill)"
                    />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            )}
          </CollapseSection>

          {/* By Hospital & By Payer */}
          <div className="grid gap-6 lg:grid-cols-2">
            {/* By Hospital */}
            <CollapseSection
              id="dashboard-by-hospital"
              title={<span className="text-base">Recovery by Hospital</span>}
              defaultOpen
              className="border-t-2 border-ink pt-3"
            >
              <div className="mb-4">
                <p className="text-xs text-dim">
                  Verified payments by hospital for the selected period.
                  Remaining owed covers all open claims.
                </p>
              </div>
              {byHospital.length === 0 ? (
                <div className=" border border-dashed border-line p-8 text-center text-xs text-dim">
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
                      <CartesianGrid strokeDasharray="3 3" stroke={chart.grid} />
                      <XAxis
                        type="number"
                        tickFormatter={(v) => formatUsdCompact(Number(v))}
                        tick={{ fontSize: 11, fill: chart.tick }}
                      />
                      <YAxis
                        type="category"
                        dataKey="hospital_name"
                        width={145}
                        tick={{ fontSize: 11, fill: chart.tick }}
                      />
                      <Tooltip
                        shared
                        formatter={(value, name) => [
                          formatTooltipUsd(value),
                          String(name),
                        ]}
                        contentStyle={tooltipStyle}
                        itemStyle={{ color: "var(--ink)" }}
                      />
                      <Legend wrapperStyle={{ fontSize: "12px" }} />
                      <Bar
                        dataKey="recovered_cents"
                        name="Verified Paid"
                        stackId="a"
                        fill={chart.recovered}
                      />
                      <Bar
                        dataKey="remaining_owed_cents"
                        name="Remaining Owed"
                        stackId="a"
                        fill={chart.remaining}
                        radius={[0, 4, 4, 0]}
                      />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </CollapseSection>

            {/* By Payer */}
            <CollapseSection
              id="dashboard-by-payer"
              title={<span className="text-base">Recovery by Payer</span>}
              defaultOpen
              className="border-t-2 border-ink pt-3"
            >
              <div className="mb-4">
                <p className="text-xs text-dim">
                  Verified payments by payer for the selected period. Remaining
                  owed covers all open claims.
                </p>
              </div>
              {byPayer.length === 0 ? (
                <div className=" border border-dashed border-line p-8 text-center text-xs text-dim">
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
                      <CartesianGrid strokeDasharray="3 3" stroke={chart.grid} />
                      <XAxis
                        type="number"
                        tickFormatter={(v) => formatUsdCompact(Number(v))}
                        tick={{ fontSize: 11, fill: chart.tick }}
                      />
                      <YAxis
                        type="category"
                        dataKey="payer_name"
                        width={145}
                        tick={{ fontSize: 11, fill: chart.tick }}
                      />
                      <Tooltip
                        shared
                        formatter={(value, name) => [
                          formatTooltipUsd(value),
                          String(name),
                        ]}
                        contentStyle={tooltipStyle}
                        itemStyle={{ color: "var(--ink)" }}
                      />
                      <Legend wrapperStyle={{ fontSize: "12px" }} />
                      <Bar
                        dataKey="recovered_cents"
                        name="Verified Paid"
                        stackId="a"
                        fill={chart.recovered}
                      />
                      <Bar
                        dataKey="remaining_owed_cents"
                        name="Remaining Owed"
                        stackId="a"
                        fill={chart.remaining}
                        radius={[0, 4, 4, 0]}
                      />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </CollapseSection>
          </div>
        </div>
      )}
    </div>
  );
}
