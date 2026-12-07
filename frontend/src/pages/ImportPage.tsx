import { useRef, useState, type ChangeEvent, type DragEvent } from "react";
import { AttachPaymentModal } from "../components/AttachPaymentModal";
import { DismissPaymentModal } from "../components/DismissPaymentModal";
import { CollapseSection } from "../components/CollapseSection";
import { HelpTip } from "../components/HelpTip";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowRight,
  Check,
  CheckCircle2,
  FileSpreadsheet,
  FileUp,
  FolderInput,
  Loader2,
  OctagonAlert,
  ShieldAlert,
  X,
} from "lucide-react";
import { api, ApiError } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import {
  formatDate,
  formatDateTime,
  formatUsd,
  heldPaymentReason,
} from "../lib/format";
import type {
  DashboardRecoveryResponse,
  ImportEntityCounts,
  ImportResultResponse,
  UnmatchedPayment,
} from "../types/api";

const EXPECTED_FILES = [
  {
    key: "accounts",
    filename: "accounts.csv",
    step: 1,
    description: "Hospital accounts & locations",
  },
  {
    key: "claims",
    filename: "claims.csv",
    step: 2,
    description: "Denied claims, billed/expected amounts & dates",
  },
  {
    key: "payments",
    filename: "payments.csv",
    step: 3,
    description: "Verified payments (auto-linked by hospital + claim #)",
  },
  {
    key: "activities",
    filename: "activities.csv",
    step: 4,
    description: "Historical calls, emails, chats & notes",
  },
];

const QUARANTINE_QUERY_KEY = ["dashboard", "quarantine"] as const;

function classifyFileName(name: string): string | null {
  const lower = name.toLowerCase();
  if (lower.includes("account")) return "accounts";
  if (lower.includes("claim")) return "claims";
  if (lower.includes("payment")) return "payments";
  if (lower.includes("activit")) return "activities";
  return null;
}

export function ImportPage() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [isDragging, setIsDragging] = useState(false);
  const [selectionError, setSelectionError] = useState<string | null>(null);
  const [result, setResult] = useState<ImportResultResponse | null>(null);
  const [paymentToAttach, setPaymentToAttach] = useState<UnmatchedPayment | null>(null);
  const [paymentToDismiss, setPaymentToDismiss] = useState<UnmatchedPayment | null>(null);

  const batchesQuery = useQuery({
    queryKey: ["import-batches"],
    queryFn: api.listImportBatches,
  });
  const latestBatch = batchesQuery.data?.[0];
  const displayedResult = result ?? latestBatch;

  const quarantineQuery = useQuery({
    queryKey: QUARANTINE_QUERY_KEY,
    queryFn: () => api.getDashboardRecovery(),
  });

  const uploadMutation = useMutation({
    mutationFn: (files: File[]) => api.uploadCsvImports(files),
    onSuccess: (res) => {
      setResult(res);
      setSelectionError(null);
      setSelectedFiles([]);
      void queryClient.invalidateQueries({ queryKey: ["claims"] });
      void queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      void queryClient.invalidateQueries({ queryKey: ["import-batches"] });
    },
  });

  const dirMutation = useMutation({
    mutationFn: () => api.importDirectory(),
    onSuccess: (res) => {
      setResult(res);
      setSelectionError(null);
      void queryClient.invalidateQueries({ queryKey: ["claims"] });
      void queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      void queryClient.invalidateQueries({ queryKey: ["import-batches"] });
    },
  });

  const quarantinedPayments = quarantineQuery.data?.unmatched_payments ?? [];

  function removeFromQuarantine(paymentId: string) {
    const removePayment = (payments: UnmatchedPayment[]) =>
      payments.filter((payment) => payment.id !== paymentId);
    setPaymentToAttach((current) => current?.id === paymentId ? null : current);
    setPaymentToDismiss((current) => current?.id === paymentId ? null : current);
    setResult((current) => current && {
      ...current,
      unmatched_payments: removePayment(current.unmatched_payments),
    });
    queryClient.setQueryData<DashboardRecoveryResponse>(QUARANTINE_QUERY_KEY, (current) =>
      current && {
        ...current,
        unmatched_payments: removePayment(current.unmatched_payments),
      },
    );
    // Prefix invalidation includes the live quarantine query.
    void queryClient.invalidateQueries({ queryKey: ["dashboard"] });
  }

  function handlePaymentAttached(paymentId: string, claimId: number) {
    removeFromQuarantine(paymentId);
    void queryClient.invalidateQueries({ queryKey: ["claims"] });
    void queryClient.invalidateQueries({ queryKey: ["claim", String(claimId)] });
    void queryClient.invalidateQueries({ queryKey: ["import-batches"] });
  }

  function addFiles(incoming: FileList | File[]) {
    setSelectionError(null);
    const list = Array.from(incoming);
    const csvOnly = list.filter((f) => f.name.toLowerCase().endsWith(".csv"));
    if (csvOnly.length !== list.length) {
      setSelectionError("Only .csv files can be imported.");
    }

    setSelectedFiles((prev) => {
      const byName = new Map<string, File>();
      for (const f of prev) byName.set(f.name.toLowerCase(), f);
      for (const f of csvOnly) byName.set(f.name.toLowerCase(), f);
      const merged = Array.from(byName.values());
      if (merged.length > 4) {
        setSelectionError(
          "You can upload up to 4 CSV files at once (accounts, claims, payments, activities).",
        );
        return merged.slice(0, 4);
      }
      return merged;
    });
  }

  function handleFileInputChange(e: ChangeEvent<HTMLInputElement>) {
    if (e.target.files && e.target.files.length > 0) {
      addFiles(e.target.files);
      e.target.value = "";
    }
  }

  function handleDrop(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setIsDragging(false);
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      addFiles(e.dataTransfer.files);
    }
  }

  function removeFile(name: string) {
    setSelectedFiles((prev) => prev.filter((f) => f.name !== name));
    setSelectionError(null);
  }

  function handleRunImport() {
    if (selectedFiles.length === 0) {
      setSelectionError("Select 1 to 4 CSV files to import.");
      return;
    }
    uploadMutation.mutate(selectedFiles);
  }

  const activeError =
    selectionError ??
    (uploadMutation.isError
      ? uploadMutation.error instanceof ApiError
        ? uploadMutation.error.detail
        : "Import failed. Check the CSV files and try again."
      : dirMutation.isError
        ? dirMutation.error instanceof ApiError
          ? dirMutation.error.detail
          : "Could not import the local sample data folder."
        : null);

  const filenameCategories = selectedFiles.map((file) =>
    classifyFileName(file.name),
  );
  const hasDuplicateCategory = EXPECTED_FILES.some(
    ({ key }) =>
      filenameCategories.filter((category) => category === key).length > 1,
  );
  const isBusy = uploadMutation.isPending || dirMutation.isPending;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="page-head tone-hold">
          <p className="kicker">Intake</p>
          <div className="flex items-center gap-1.5">
            <h1 className="text-xl font-semibold tracking-tight text-ink">
              Import Data
            </h1>
            <HelpTip topic="import.drop" />
          </div>
        </div>

        {user?.role === "admin" && (
          <button
            type="button"
            onClick={() => dirMutation.mutate()}
            disabled={isBusy}
            className="inline-flex items-center gap-2 border border-line-strong bg-surface px-3.5 py-2 text-sm font-medium text-ink-soft transition-colors hover:bg-lift disabled:opacity-60"
          >
            {dirMutation.isPending ? (
              <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin text-accent-fg" />
            ) : (
              <FolderInput aria-hidden="true" className="h-4 w-4 text-dim" />
            )}
            <span>Import Sample Data</span>
          </button>
        )}
      </div>

      {/* Upload Workspace */}
      <div className="grid gap-6 lg:grid-cols-12">
        <section className=" border border-line bg-surface p-6 lg:col-span-7" data-tour="import-drop">
          <div
            onDragOver={(e) => {
              e.preventDefault();
              setIsDragging(true);
            }}
            onDragLeave={() => setIsDragging(false)}
            onDrop={handleDrop}
            onClick={() => fileInputRef.current?.click()}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                fileInputRef.current?.click();
              }
            }}
            className={[
              "flex cursor-pointer flex-col items-center justify-center border-2 border-dashed px-6 py-10 text-center transition-colors",
              isDragging
                ? "border-accent bg-accent-soft/70"
                : "border-line-strong bg-lift/80 hover:border-accent hover:bg-accent-soft/30",
            ].join(" ")}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept=".csv,text/csv"
              multiple
              onChange={handleFileInputChange}
              className="hidden"
            />
            <div className="flex h-12 w-12 items-center justify-center rounded-full bg-accent-soft text-accent-fg">
              <FileUp aria-hidden="true" className="h-6 w-6" />
            </div>
            <p className="mt-3 text-sm font-semibold text-ink">
              Drop 1–4 CSV files here, or click to browse
            </p>
            <p className="mt-1 text-xs text-dim">
              If a file has an unfamiliar name, the server uses its columns to
              identify the file type.
            </p>
          </div>

          {activeError && (
            <div
              role="alert"
              className="mt-4 flex items-start gap-2.5 border border-critical/30 bg-critical-soft px-4 py-3 text-sm text-critical"
            >
              <OctagonAlert aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-critical" />
              <span>{activeError}</span>
            </div>
          )}

          {hasDuplicateCategory && (
            <div
              role="status"
              className="mt-4 flex items-start gap-2.5 border border-warn/30 bg-warn-soft px-4 py-3 text-sm text-warn"
            >
              <AlertTriangle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
              <span>
                Some filenames suggest the same file type. You can still import
                them and the server will check.
              </span>
            </div>
          )}

          {/* Selected Files List */}
          {selectedFiles.length > 0 && (
            <div className="mt-5 space-y-2">
              <div className="flex items-center justify-between">
                <h2 className="text-xs font-semibold uppercase tracking-wide text-dim">
                  Queued Files ({selectedFiles.length}/4)
                </h2>
                <button
                  type="button"
                  onClick={() => setSelectedFiles([])}
                  disabled={isBusy}
                  className="text-xs font-medium text-dim hover:text-critical"
                >
                  Clear all
                </button>
              </div>
              <ul className="divide-y divide-line border border-line bg-surface">
                {selectedFiles.map((file) => {
                  const category = classifyFileName(file.name);
                  return (
                    <li
                      key={file.name}
                      className="flex items-center justify-between gap-3 px-3.5 py-2.5"
                    >
                      <div className="flex items-center gap-2.5 min-w-0">
                        <FileSpreadsheet aria-hidden="true" className="h-4 w-4 shrink-0 text-ok" />
                        <div className="min-w-0">
                          <div className="truncate text-sm font-medium text-ink">
                            {file.name}
                          </div>
                          <div className="text-xs text-dim">
                            {(file.size / 1024).toFixed(1)} KB
                            {category
                              ? ` · Filename suggests ${category}`
                              : " · Type checked during import"}
                          </div>
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => removeFile(file.name)}
                        disabled={isBusy}
                        aria-label={`Remove ${file.name}`}
                        className="rounded-md p-1.5 text-dim hover:bg-critical-soft hover:text-critical"
                      >
                        <X aria-hidden="true" className="h-4 w-4" />
                      </button>
                    </li>
                  );
                })}
              </ul>
            </div>
          )}

          <div className="mt-5 flex flex-wrap items-center justify-between gap-3">
            <span className="text-xs text-dim">
              Re-importing existing claim numbers or payment references updates
              them without creating duplicates.
            </span>
            <button
              type="button"
              onClick={handleRunImport}
              disabled={isBusy || selectedFiles.length === 0}
              className="inline-flex items-center gap-2 bg-accent px-5 py-2.5 text-sm font-semibold text-on-accent transition-colors hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-50"
            >
              {uploadMutation.isPending ? (
                <>
                  <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" />
                  <span>Importing CSVs…</span>
                </>
              ) : (
                <>
                  <FileUp aria-hidden="true" className="h-4 w-4" />
                  <span>
                    Import{" "}
                    {selectedFiles.length > 0
                      ? `${selectedFiles.length} ${selectedFiles.length === 1 ? "File" : "Files"}`
                      : "CSV Files"}
                  </span>
                </>
              )}
            </button>
          </div>
        </section>

        {/* Expected Order Checklist */}
        <CollapseSection
          id="import-processing-rules"
          title="Processing Order & Rules"
          className="self-start border border-line bg-surface p-6 lg:col-span-5"
        >
          <p className="mt-1 text-xs leading-relaxed text-dim">
            Upload any combination of 1 to 4 CSVs in a single batch. The server
            automatically sorts and processes them in this order:
          </p>

          <ol className="mt-4 space-y-2.5">
            {EXPECTED_FILES.map((slot) => {
              const queued = selectedFiles.some(
                (f) => classifyFileName(f.name) === slot.key,
              );
              return (
                <li
                  key={slot.key}
                  className={[
                    "flex items-start gap-3 border p-3 transition-colors",
                    queued
                      ? "border-ok/30 bg-ok-soft/50"
                      : "border-line bg-canvas/60",
                  ].join(" ")}
                >
                  <div
                    className={[
                      "flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-bold",
                      queued
                        ? "bg-ok text-on-accent"
                        : "bg-lift text-ink-soft",
                    ].join(" ")}
                  >
                    {queued ? <Check aria-hidden="true" className="h-3.5 w-3.5" /> : slot.step}
                  </div>
                  <div>
                    <div className="font-mono text-xs font-semibold text-ink">
                      {slot.filename}
                    </div>
                    <div className="mt-0.5 text-xs text-muted">
                      {slot.description}
                    </div>
                  </div>
                </li>
              );
            })}
          </ol>

          <div className="mt-4 border border-accent/30 bg-accent-soft p-3 text-xs leading-relaxed text-accent-fg">
            <strong>Auto-linking payments:</strong> Any payment whose hospital +
            normalized claim number does not exist yet is safely quarantined
            (never counted in paid totals) and auto-linked if the matching claim
            is imported later.
          </div>
        </CollapseSection>
      </div>

      {/* Import Result Summary */}
      {!displayedResult && batchesQuery.isError && (
        <p role="alert" className="text-sm text-critical">
          Could not load the latest import.{" "}
          <button
            type="button"
            className="underline"
            onClick={() => void batchesQuery.refetch()}
          >
            Try again
          </button>
        </p>
      )}
      {displayedResult && (
        <section className="space-y-6">
          <div className=" border border-ok/30 bg-surface p-6 ">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2.5">
                <CheckCircle2 aria-hidden="true" className="h-5 w-5 text-ok" />
                <div>
                  <h2 className="text-base font-semibold text-ink">
                    {result ? "Import Complete" : "Latest Import"}
                  </h2>
                  <p className="text-xs text-dim">
                    {displayedResult.message ??
                      (displayedResult.files_processed.length > 0
                        ? `Processed: ${displayedResult.files_processed.join(", ")}`
                        : "Batch completed successfully.")}
                  </p>
                  {!result && latestBatch?.created_at && (
                    <p className="text-xs text-dim">
                      {formatDateTime(latestBatch.created_at)}
                    </p>
                  )}
                </div>
              </div>

              <Link
                to="/work-queue"
                className="inline-flex items-center gap-1.5 bg-accent px-3.5 py-2 text-xs font-semibold text-on-accent hover:bg-accent-hover"
              >
                <span>Open Work Queue</span>
                <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
              </Link>
            </div>

            {/* Entity Counts Grid */}
            <div className="mt-5 max-w-3xl divide-y divide-line border-y border-line">
              <CountCard
                label="Accounts"
                counts={displayedResult.counts.accounts}
              />
              <CountCard
                label="Claims"
                counts={displayedResult.counts.claims}
              />
              <CountCard
                label="Payments"
                counts={displayedResult.counts.payments}
              />
              <CountCard
                label="Activities"
                counts={displayedResult.counts.activities}
              />
            </div>

            {/* Payment Linking Strip */}
            <div className="mt-4 grid gap-3 sm:grid-cols-2">
              <div className="flex items-center justify-between border border-ok/30 bg-ok-soft/60 px-4 py-3 text-sm">
                <span className="font-medium text-ok">
                  Auto-linked previously unmatched payments
                </span>
                <span className="text-lg font-bold tabular-nums text-ok">
                  {displayedResult.counts.auto_linked_payments}
                </span>
              </div>
              <div className="flex items-center justify-between border border-warn/30 bg-warn-soft/60 px-4 py-3 text-sm">
                <span className="font-medium text-warn">
                  Quarantined unmatched payments
                </span>
                <span className="text-lg font-bold tabular-nums text-warn">
                  {displayedResult.counts.unmatched_payments}
                </span>
              </div>
            </div>

            <CollapseSection
              id="import-issues"
              title={`Import Issues (${displayedResult.warnings.length})`}
              defaultOpen={displayedResult.warnings.length > 0}
              className="mt-4 border border-line bg-surface p-4"
            >
              {displayedResult.warnings.length > 0 ? (
                <ul className="list-disc space-y-1 pl-5 text-xs text-warn">
                  {displayedResult.warnings.map((warning, index) => (
                    <li key={index}>{warning}</li>
                  ))}
                </ul>
              ) : (
                <p className="text-xs text-muted">No import issues.</p>
              )}
            </CollapseSection>
          </div>
        </section>
      )}

      {/* Live Quarantined Unmatched Payments Table */}
      <section className="overflow-hidden border border-line bg-surface ">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-6 py-4">
          <div className="flex items-center gap-2">
            <ShieldAlert aria-hidden="true" className="h-5 w-5 text-warn" />
            <div>
              <div className="flex items-center gap-1.5">
                <h2 className="text-base font-semibold text-ink">
                  Quarantined Unmatched Payments
                </h2>
                <HelpTip topic="import.quarantine" />
              </div>
              <p className="text-xs text-dim">
                Held outside verified recovery totals until they are linked to
                a claim.
              </p>
            </div>
          </div>
          <span className="rounded-full bg-warn-soft px-2.5 py-0.5 text-xs font-semibold text-warn ring-1 ring-inset ring-warn/30 tabular-nums">
            {quarantinedPayments.length} quarantined
          </span>
        </div>

        {quarantineQuery.isLoading && quarantinedPayments.length === 0 ? (
          <div className="px-6 py-8 text-center text-xs text-dim">
            Checking quarantined payments…
          </div>
        ) : quarantineQuery.isError && quarantinedPayments.length === 0 ? (
          <p role="alert" className="px-6 py-8 text-center text-sm text-critical">
            Could not refresh quarantined payments.{" "}
            <button type="button" className="underline" onClick={() => void quarantineQuery.refetch()}>
              Try again
            </button>
          </p>
        ) : quarantinedPayments.length === 0 ? (
          <div className="bg-ok-soft/40 px-6 py-10 text-center text-sm text-muted">
            <span className="mx-auto mb-2 flex h-10 w-10 items-center justify-center rounded-full bg-ok-soft text-ok">
              <CheckCircle2 aria-hidden="true" className="h-5 w-5" />
            </span>
            No quarantined unmatched payments right now.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-line text-left text-sm">
              <thead className="bg-canvas text-xs font-semibold uppercase tracking-wide text-dim">
                <tr>
                  <th scope="col" className="py-3 pr-3 pl-6">
                    Reference
                  </th>
                  <th scope="col" className="px-3 py-3">
                    Hospital ID
                  </th>
                  <th scope="col" className="px-3 py-3">
                    Claim #
                  </th>
                  <th scope="col" className="px-3 py-3">
                    Payment Date
                  </th>
                  <th scope="col" className="px-3 py-3 text-right">
                    Amount
                  </th>
                  <th scope="col" className="py-3 pr-6 pl-3">
                    Reason
                  </th>
                  <th scope="col" className="py-3 pr-6 pl-3">
                    Actions
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line bg-surface">
                {quarantinedPayments.map((pmt) => (
                  <tr key={pmt.id} className="hover:bg-warn-soft/40">
                    <td className="py-3 pr-3 pl-6 font-mono text-xs font-semibold text-ink">
                      {pmt.reference}
                    </td>
                    <td className="px-3 py-3 font-medium text-ink-soft">
                      {pmt.account_id}
                    </td>
                    <td className="px-3 py-3 font-mono text-xs text-ink-soft">
                      {pmt.claim_number}
                    </td>
                    <td className="px-3 py-3 text-muted whitespace-nowrap">
                      {formatDate(pmt.payment_date)}
                    </td>
                    <td className="px-3 py-3 text-right font-semibold tabular-nums text-warn whitespace-nowrap">
                      {formatUsd(pmt.amount_cents)}
                    </td>
                    <td className="py-3 pr-6 pl-3 text-xs text-muted">
                      {pmt.hold_flags.length > 1 ? (
                        <ul className="list-disc space-y-0.5 pl-4">
                          {pmt.hold_flags.map((flag) => (
                            <li key={flag}>{heldPaymentReason([flag])}</li>
                          ))}
                        </ul>
                      ) : (
                        pmt.reason
                      )}
                    </td>
                    <td className="py-3 pr-6 pl-3">
                      <div className="flex flex-wrap gap-2">
                        <button
                          type="button"
                          onClick={() => setPaymentToAttach(pmt)}
                          aria-label={`Attach payment ${pmt.reference}`}
                          className="border border-line-strong px-3 py-1.5 text-xs font-semibold text-accent-fg hover:bg-accent-soft"
                        >
                          Attach
                        </button>
                        <button
                          type="button"
                          onClick={() => setPaymentToDismiss(pmt)}
                          aria-label={`Dismiss payment ${pmt.reference} as duplicate`}
                          className="border border-line-strong px-3 py-1.5 text-xs font-semibold whitespace-nowrap text-muted hover:bg-lift"
                        >
                          Dismiss as duplicate
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      {paymentToAttach && (
        <AttachPaymentModal
          key={paymentToAttach.id}
          payment={paymentToAttach}
          onClose={() => setPaymentToAttach(null)}
          onAttached={(claimId) => handlePaymentAttached(paymentToAttach.id, claimId)}
        />
      )}
      {paymentToDismiss && (
        <DismissPaymentModal
          key={paymentToDismiss.id}
          payment={paymentToDismiss}
          onClose={() => setPaymentToDismiss(null)}
          onDismissed={() => removeFromQuarantine(paymentToDismiss.id)}
        />
      )}
    </div>
  );
}

function CountCard({
  label,
  counts,
}: {
  label: string;
  counts: ImportEntityCounts;
}) {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)_auto] items-baseline gap-x-5 gap-y-1 py-2 sm:grid-cols-[8rem_5rem_minmax(0,1fr)]">
      <div className="text-sm font-medium text-ink">
        {label}
      </div>
      <div className="text-right font-mono text-sm font-semibold tabular-nums text-ink">
        {counts.processed}
      </div>
      <div className="col-span-2 flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted tabular-nums sm:col-span-1">
        <span className="text-ok font-medium">+{counts.inserted} new</span>
        {counts.updated > 0 && (
          <span className="text-accent-fg font-medium">
            {counts.updated} updated
          </span>
        )}
        {counts.skipped > 0 && (
          <span className="text-dim">{counts.skipped} skipped</span>
        )}
      </div>
    </div>
  );
}
