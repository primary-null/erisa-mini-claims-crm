import { useRef, useState, type ChangeEvent, type DragEvent } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  FileSpreadsheet,
  FolderInput,
  Loader2,
  ShieldAlert,
  Trash2,
  Upload,
} from 'lucide-react';
import { api, ApiError } from '../lib/api';
import { formatDate, formatUsd } from '../lib/format';
import type { ImportEntityCounts, ImportResultResponse } from '../types/api';

const EXPECTED_FILES = [
  {
    key: 'accounts',
    filename: 'accounts.csv',
    step: 1,
    description: 'Hospital accounts & locations',
  },
  {
    key: 'claims',
    filename: 'claims.csv',
    step: 2,
    description: 'Denied claims, billed/expected amounts & dates',
  },
  {
    key: 'payments',
    filename: 'payments.csv',
    step: 3,
    description: 'Verified payments (auto-linked by hospital + claim #)',
  },
  {
    key: 'activities',
    filename: 'activities.csv',
    step: 4,
    description: 'Historical calls, emails, chats & notes',
  },
];

function classifyFileName(name: string): string | null {
  const lower = name.toLowerCase();
  if (lower.includes('account')) return 'accounts';
  if (lower.includes('claim')) return 'claims';
  if (lower.includes('payment')) return 'payments';
  if (lower.includes('activit')) return 'activities';
  return null;
}

export function ImportPage() {
  const queryClient = useQueryClient();
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [isDragging, setIsDragging] = useState(false);
  const [selectionError, setSelectionError] = useState<string | null>(null);
  const [result, setResult] = useState<ImportResultResponse | null>(null);

  const quarantineQuery = useQuery({
    queryKey: ['dashboard', 'quarantine'],
    queryFn: () => api.getDashboardRecovery(),
  });

  const uploadMutation = useMutation({
    mutationFn: (files: File[]) => api.uploadCsvImports(files),
    onSuccess: (res) => {
      setResult(res);
      setSelectionError(null);
      setSelectedFiles([]);
      void queryClient.invalidateQueries({ queryKey: ['claims'] });
      void queryClient.invalidateQueries({ queryKey: ['claims-overview'] });
      void queryClient.invalidateQueries({ queryKey: ['dashboard'] });
    },
  });

  const dirMutation = useMutation({
    mutationFn: () => api.importDirectory('data/'),
    onSuccess: (res) => {
      setResult(res);
      setSelectionError(null);
      void queryClient.invalidateQueries({ queryKey: ['claims'] });
      void queryClient.invalidateQueries({ queryKey: ['claims-overview'] });
      void queryClient.invalidateQueries({ queryKey: ['dashboard'] });
    },
  });

  const quarantinedPayments =
    result && result.unmatched_payments.length > 0
      ? result.unmatched_payments
      : (quarantineQuery.data?.unmatched_payments ?? []);

  function addFiles(incoming: FileList | File[]) {
    setSelectionError(null);
    const list = Array.from(incoming);
    const csvOnly = list.filter((f) => f.name.toLowerCase().endsWith('.csv'));
    if (csvOnly.length !== list.length) {
      setSelectionError('Only .csv files can be imported.');
    }

    setSelectedFiles((prev) => {
      const byName = new Map<string, File>();
      for (const f of prev) byName.set(f.name.toLowerCase(), f);
      for (const f of csvOnly) byName.set(f.name.toLowerCase(), f);
      const merged = Array.from(byName.values());
      if (merged.length > 4) {
        setSelectionError(
          'You can upload up to 4 CSV files at once (accounts, claims, payments, activities).'
        );
        return merged.slice(0, 4);
      }
      return merged;
    });
  }

  function handleFileInputChange(e: ChangeEvent<HTMLInputElement>) {
    if (e.target.files && e.target.files.length > 0) {
      addFiles(e.target.files);
      e.target.value = '';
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
      setSelectionError('Select 1 to 4 CSV files to import.');
      return;
    }
    uploadMutation.mutate(selectedFiles);
  }

  const activeError =
    selectionError ??
    (uploadMutation.isError
      ? uploadMutation.error instanceof ApiError
        ? uploadMutation.error.detail
        : 'Import failed. Check the CSV files and try again.'
      : dirMutation.isError
        ? dirMutation.error instanceof ApiError
          ? dirMutation.error.detail
          : 'Could not import the local sample data folder.'
        : null);

  const isBusy = uploadMutation.isPending || dirMutation.isPending;

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">
            Import Data
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Upload 1 to 4 CSV exports. Files are processed in safe dependency order (accounts → claims → payments → activities) and unmatched payments are quarantined for review.
          </p>
        </div>

        <button
          type="button"
          onClick={() => dirMutation.mutate()}
          disabled={isBusy}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 shadow-2xs transition-colors hover:bg-slate-50 disabled:opacity-60"
        >
          {dirMutation.isPending ? (
            <Loader2 className="h-4 w-4 animate-spin text-blue-800" />
          ) : (
            <FolderInput className="h-4 w-4 text-slate-500" />
          )}
          <span>Import Sample data/ Folder</span>
        </button>
      </div>

      {/* Upload Workspace */}
      <div className="grid gap-6 lg:grid-cols-12">
        <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs lg:col-span-7">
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
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                fileInputRef.current?.click();
              }
            }}
            className={[
              'flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-10 text-center transition-colors',
              isDragging
                ? 'border-blue-600 bg-blue-50/70'
                : 'border-slate-300 bg-slate-50/70 hover:border-blue-400 hover:bg-blue-50/30',
            ].join(' ')}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept=".csv,text/csv"
              multiple
              onChange={handleFileInputChange}
              className="hidden"
            />
            <div className="flex h-12 w-12 items-center justify-center rounded-full bg-blue-100 text-blue-900">
              <Upload className="h-6 w-6" />
            </div>
            <p className="mt-3 text-sm font-semibold text-slate-900">
              Drop 1–4 CSV files here, or click to browse
            </p>
            <p className="mt-1 text-xs text-slate-500">
              Accepts <span className="font-mono">accounts.csv</span>,{' '}
              <span className="font-mono">claims.csv</span>,{' '}
              <span className="font-mono">payments.csv</span>, and{' '}
              <span className="font-mono">activities.csv</span>
            </p>
          </div>

          {activeError && (
            <div
              role="alert"
              className="mt-4 flex items-start gap-2.5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
              <span>{activeError}</span>
            </div>
          )}

          {/* Selected Files List */}
          {selectedFiles.length > 0 && (
            <div className="mt-5 space-y-2">
              <div className="flex items-center justify-between">
                <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Queued Files ({selectedFiles.length}/4)
                </h2>
                <button
                  type="button"
                  onClick={() => setSelectedFiles([])}
                  disabled={isBusy}
                  className="text-xs font-medium text-slate-500 hover:text-rose-700"
                >
                  Clear all
                </button>
              </div>
              <ul className="divide-y divide-slate-100 rounded-xl border border-slate-200 bg-white">
                {selectedFiles.map((file) => {
                  const category = classifyFileName(file.name);
                  return (
                    <li
                      key={file.name}
                      className="flex items-center justify-between gap-3 px-3.5 py-2.5"
                    >
                      <div className="flex items-center gap-2.5 min-w-0">
                        <FileSpreadsheet className="h-4 w-4 shrink-0 text-emerald-700" />
                        <div className="min-w-0">
                          <div className="truncate text-sm font-medium text-slate-900">
                            {file.name}
                          </div>
                          <div className="text-xs text-slate-500">
                            {(file.size / 1024).toFixed(1)} KB
                            {category ? ` · Detected as ${category}` : ' · Filename matched by server'}
                          </div>
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => removeFile(file.name)}
                        disabled={isBusy}
                        aria-label={`Remove ${file.name}`}
                        className="rounded-md p-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-700"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </li>
                  );
                })}
              </ul>
            </div>
          )}

          <div className="mt-5 flex flex-wrap items-center justify-between gap-3">
            <span className="text-xs text-slate-500">
              Re-importing existing claim numbers or payment references safely deduplicates records.
            </span>
            <button
              type="button"
              onClick={handleRunImport}
              disabled={isBusy || selectedFiles.length === 0}
              className="inline-flex items-center gap-2 rounded-lg bg-blue-900 px-5 py-2.5 text-sm font-semibold text-white shadow-2xs transition-colors hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {uploadMutation.isPending ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  <span>Importing CSVs…</span>
                </>
              ) : (
                <>
                  <Upload className="h-4 w-4" />
                  <span>
                    Import{' '}
                    {selectedFiles.length > 0
                      ? `${selectedFiles.length} ${selectedFiles.length === 1 ? 'File' : 'Files'}`
                      : 'CSV Files'}
                  </span>
                </>
              )}
            </button>
          </div>
        </section>

        {/* Expected Order Checklist */}
        <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs lg:col-span-5">
          <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-700">
            Processing Order & Rules
          </h2>
          <p className="mt-1 text-xs leading-relaxed text-slate-500">
            Upload any combination of 1 to 4 CSVs in a single batch. The server automatically sorts and processes them in this order:
          </p>

          <ol className="mt-4 space-y-2.5">
            {EXPECTED_FILES.map((slot) => {
              const queued = selectedFiles.some(
                (f) => classifyFileName(f.name) === slot.key
              );
              return (
                <li
                  key={slot.key}
                  className={[
                    'flex items-start gap-3 rounded-xl border p-3 transition-colors',
                    queued
                      ? 'border-emerald-200 bg-emerald-50/50'
                      : 'border-slate-200 bg-slate-50/60',
                  ].join(' ')}
                >
                  <div
                    className={[
                      'flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-bold',
                      queued
                        ? 'bg-emerald-600 text-white'
                        : 'bg-slate-200 text-slate-700',
                    ].join(' ')}
                  >
                    {queued ? '✓' : slot.step}
                  </div>
                  <div>
                    <div className="font-mono text-xs font-semibold text-slate-900">
                      {slot.filename}
                    </div>
                    <div className="mt-0.5 text-xs text-slate-600">
                      {slot.description}
                    </div>
                  </div>
                </li>
              );
            })}
          </ol>

          <div className="mt-4 rounded-xl border border-blue-100 bg-blue-50/60 p-3 text-xs leading-relaxed text-blue-950">
            <strong>Auto-linking payments:</strong> Any payment whose hospital + normalized claim number does not exist yet is safely quarantined (never counted in paid totals) and auto-linked if the matching claim is imported later.
          </div>
        </section>
      </div>

      {/* Import Result Summary */}
      {result && (
        <section className="space-y-6">
          <div className="rounded-2xl border border-emerald-200 bg-white p-6 shadow-xs">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2.5">
                <CheckCircle2 className="h-5 w-5 text-emerald-600" />
                <div>
                  <h2 className="text-base font-semibold text-slate-900">
                    Import Complete
                  </h2>
                  <p className="text-xs text-slate-500">
                    {result.message ??
                      (result.files_processed.length > 0
                        ? `Processed: ${result.files_processed.join(', ')}`
                        : 'Batch completed successfully.')}
                  </p>
                </div>
              </div>

              <Link
                to="/work-queue"
                className="inline-flex items-center gap-1.5 rounded-lg bg-blue-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-blue-800"
              >
                <span>Open Work Queue</span>
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </div>

            {/* Entity Counts Grid */}
            <div className="mt-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <CountCard label="Accounts" counts={result.counts.accounts} />
              <CountCard label="Claims" counts={result.counts.claims} />
              <CountCard label="Payments" counts={result.counts.payments} />
              <CountCard label="Activities" counts={result.counts.activities} />
            </div>

            {/* Payment Linking Strip */}
            <div className="mt-4 grid gap-3 sm:grid-cols-2">
              <div className="flex items-center justify-between rounded-xl border border-emerald-200 bg-emerald-50/60 px-4 py-3 text-sm">
                <span className="font-medium text-emerald-900">
                  Auto-linked previously unmatched payments
                </span>
                <span className="text-lg font-bold tabular-nums text-emerald-800">
                  {result.counts.auto_linked_payments}
                </span>
              </div>
              <div className="flex items-center justify-between rounded-xl border border-amber-200 bg-amber-50/60 px-4 py-3 text-sm">
                <span className="font-medium text-amber-900">
                  Quarantined unmatched payments
                </span>
                <span className="text-lg font-bold tabular-nums text-amber-800">
                  {result.counts.unmatched_payments}
                </span>
              </div>
            </div>

            {/* Warnings */}
            {result.warnings.length > 0 && (
              <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-4">
                <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-amber-900">
                  <AlertTriangle className="h-4 w-4 text-amber-600" />
                  <span>Import Warnings ({result.warnings.length})</span>
                </div>
                <ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-amber-900">
                  {result.warnings.map((w, idx) => (
                    <li key={idx}>{w}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </section>
      )}

      {/* Live Quarantined Unmatched Payments Table */}
      <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-6 py-4">
          <div className="flex items-center gap-2">
            <ShieldAlert className="h-5 w-5 text-amber-600" />
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                Quarantined Unmatched Payments
              </h2>
              <p className="text-xs text-slate-500">
                Held outside verified recovery totals until a matching hospital claim is imported.
              </p>
            </div>
          </div>
          <span className="rounded-full bg-amber-50 px-2.5 py-0.5 text-xs font-semibold text-amber-800 ring-1 ring-inset ring-amber-200 tabular-nums">
            {quarantinedPayments.length} quarantined
          </span>
        </div>

        {quarantineQuery.isLoading && quarantinedPayments.length === 0 ? (
          <div className="px-6 py-8 text-center text-xs text-slate-500">
            Checking quarantined payments…
          </div>
        ) : quarantinedPayments.length === 0 ? (
          <div className="px-6 py-10 text-center text-sm text-slate-500">
            <CheckCircle2 className="mx-auto mb-2 h-6 w-6 text-emerald-600" />
            No quarantined unmatched payments right now. All valid payments matched an existing claim.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
              <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wide text-slate-500">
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
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {quarantinedPayments.map((pmt) => (
                  <tr key={pmt.id} className="hover:bg-amber-50/40">
                    <td className="py-3 pr-3 pl-6 font-mono text-xs font-semibold text-slate-900">
                      {pmt.reference}
                    </td>
                    <td className="px-3 py-3 font-medium text-slate-700">
                      {pmt.account_id}
                    </td>
                    <td className="px-3 py-3 font-mono text-xs text-slate-800">
                      {pmt.claim_number}
                    </td>
                    <td className="px-3 py-3 text-slate-600 whitespace-nowrap">
                      {formatDate(pmt.payment_date)}
                    </td>
                    <td className="px-3 py-3 text-right font-semibold tabular-nums text-amber-800 whitespace-nowrap">
                      {formatUsd(pmt.amount_cents)}
                    </td>
                    <td className="py-3 pr-6 pl-3 text-xs text-slate-600">
                      {pmt.reason}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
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
    <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-4">
      <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
        {label}
      </div>
      <div className="mt-1.5 text-2xl font-bold tabular-nums text-slate-900">
        {counts.processed}
      </div>
      <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-xs text-slate-600 tabular-nums">
        <span className="text-emerald-700 font-medium">
          +{counts.inserted} new
        </span>
        {counts.updated > 0 && (
          <span className="text-blue-700 font-medium">
            {counts.updated} updated
          </span>
        )}
        {counts.skipped > 0 && (
          <span className="text-slate-500">{counts.skipped} skipped</span>
        )}
      </div>
    </div>
  );
}
