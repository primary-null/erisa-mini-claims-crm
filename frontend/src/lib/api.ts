import {
  computeDaysUntil,
  formatMonthLabel,
  heldPaymentReason,
  humanizeFlagCode,
} from "./format";
import type {
  AccountOption,
  ActivityItem,
  ActivityRevision,
  ActivityType,
  AdminOverview,
  AdminUser,
  AiNarrativeResponse,
  AiSummaryResponse,
  CallPayerPayload,
  ClaimDetail,
  ClaimsListResponse,
  ClaimsQueryParams,
  ClaimSummaryItem,
  CommsActionResponse,
  CommsEvent,
  CreateActivityPayload,
  DashboardRecoveryResponse,
  DataQualityFlag,
  DeskLayoutPayload,
  HealthResponse,
  HospitalRecoveryPoint,
  ImportBatchResponse,
  ImportEntityCounts,
  ImportResultResponse,
  Horsepower,
  LlmAlloc,
  LlmSlot,
  LocalModels,
  LocalRuntime,
  ModelProvider,
  LocalWarmupResponse,
  PayerOption,
  PayerRecoveryPoint,
  PaymentRecord,
  PinResponse,
  RecoveryTimePoint,
  StatusHistoryItem,
  TextPayerPayload,
  UnmatchedPayment,
  UpdateActivityPayload,
  UpdateStatusPayload,
  AttachedPayment,
  AttachPaymentPayload,
  DismissedPayment,
  DismissPaymentPayload,
  User,
  WorkQueueSummary,
} from "../types/api";

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");

export class ApiError extends Error {
  status: number;
  detail: string;
  body: unknown;

  constructor(status: number, detail: string, body?: unknown) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.body = body;
  }
}

type AnyRecord = Record<string, unknown>;

function asRecord(value: unknown): AnyRecord {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as AnyRecord)
    : {};
}

function asArray(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function asString(value: unknown, fallback = ""): string {
  if (typeof value === "string") return value;
  if (typeof value === "number") return String(value);
  return fallback;
}

function asNullableString(value: unknown): string | null {
  if (typeof value === "string") {
    const trimmed = value.trim();
    return trimmed.length > 0 ? trimmed : null;
  }
  if (typeof value === "number") return String(value);
  return null;
}

function asNumber(value: unknown, fallback = 0): number {
  if (typeof value === "number" && !Number.isNaN(value)) return value;
  if (typeof value === "string" && value.trim() !== "") {
    const parsed = Number(value);
    if (!Number.isNaN(parsed)) return parsed;
  }
  return fallback;
}

function asNullableNumber(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null;
  const n = asNumber(value, Number.NaN);
  return Number.isNaN(n) ? null : n;
}

function asBoolean(value: unknown, fallback = false): boolean {
  if (typeof value === "boolean") return value;
  return fallback;
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const url = `${API_BASE}${path}`;
  const headers = new Headers(options.headers);
  const isFormData = options.body instanceof FormData;
  if (!isFormData && options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  let response: Response;
  try {
    response = await fetch(url, {
      ...options,
      headers,
      credentials: "include",
    });
  } catch {
    throw new ApiError(
      0,
      "Unable to reach the claims server. Check that the backend is running on http://127.0.0.1:8000.",
    );
  }

  const contentType = response.headers.get("content-type") ?? "";
  let body: unknown = null;
  if (response.status !== 204) {
    if (contentType.includes("application/json")) {
      body = await response.json().catch(() => null);
    } else {
      const text = await response.text().catch(() => "");
      body = text || null;
    }
  }

  if (!response.ok) {
    const rec = asRecord(body);
    let detail =
      asNullableString(rec.detail) ??
      asNullableString(asRecord(rec.detail).error) ??
      asNullableString(rec.message) ??
      asNullableString(rec.error);

    if (!detail && Array.isArray(rec.detail)) {
      const first = asRecord(rec.detail[0]);
      detail = asNullableString(first.msg) ?? "Validation error.";
    }
    if (!detail && typeof body === "string" && body.trim()) {
      detail = body.trim().slice(0, 240);
    }
    if (!detail) {
      detail =
        response.status === 401
          ? "Your session has expired. Please sign in again."
          : response.status === 422
            ? "Please check the required fields and try again."
            : `Request failed (HTTP ${response.status}).`;
    }
    throw new ApiError(response.status, detail, body);
  }

  return body as T;
}

function normalizeLlmSlot(raw: unknown): LlmSlot | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    return null;
  }
  const rec = raw as Record<string, unknown>;
  const provider = rec.provider === "zdr" ? "zdr" : rec.provider === "local" ? "local" : null;
  const model = typeof rec.model === "string" ? rec.model.trim() : "";
  if (!provider || !model) return null;
  return { provider, model };
}

function normalizeLlmAlloc(raw: unknown): LlmAlloc | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    return null;
  }
  const rec = raw as Record<string, unknown>;
  const horsepower = rec.horsepower;
  if (
    horsepower !== "desk" &&
    horsepower !== "work" &&
    horsepower !== "bulk" &&
    horsepower !== "zdr"
  ) {
    return null;
  }
  return {
    horsepower: horsepower as Horsepower,
    primary: normalizeLlmSlot(rec.primary),
    secondary: normalizeLlmSlot(rec.secondary),
  };
}

function normalizeDeskLayout(raw: unknown): DeskLayoutPayload | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    return null;
  }
  const rec = raw as Record<string, unknown>;
  const left = rec.left;
  const right = rec.right;
  const allowed = new Set(["work-queue", "dashboard", "import"]);
  if (typeof left !== "string" || typeof right !== "string") {
    return null;
  }
  if (!allowed.has(left) || !allowed.has(right) || left === right) {
    return null;
  }
  return {
    left: left as DeskLayoutPayload["left"],
    right: right as DeskLayoutPayload["right"],
  };
}

function normalizeUser(raw: unknown): User {
  const outer = asRecord(raw);
  const rec = outer.user ? asRecord(outer.user) : outer;
  const email = asString(rec.email);
  const fallbackName = email ? email.split("@")[0] : "Analyst";
  return {
    id: (rec.id as string | number) ?? email ?? "user",
    email,
    name:
      asNullableString(rec.name) ??
      asNullableString(rec.full_name) ??
      fallbackName,
    role: asString(rec.role, "analyst"),
    desk_layout: normalizeDeskLayout(rec.desk_layout),
    llm_alloc: normalizeLlmAlloc(rec.llm_alloc),
  };
}

function normalizeFlag(raw: unknown): DataQualityFlag {
  if (typeof raw === "string") {
    return humanizeFlagCode(raw);
  }
  const rec = asRecord(raw);
  const code = asString(rec.code ?? rec.flag ?? rec.type, "data_alert");
  const base = humanizeFlagCode(code);
  const sev = asString(rec.severity, base.severity);
  return {
    code,
    label:
      asNullableString(rec.label) ?? asNullableString(rec.title) ?? base.label,
    severity:
      sev === "error" || sev === "warning" || sev === "info"
        ? sev
        : base.severity,
    message:
      asNullableString(rec.message) ??
      asNullableString(rec.description) ??
      undefined,
  };
}

function normalizeClaimSummary(raw: unknown): ClaimSummaryItem {
  const rec = asRecord(raw);
  const account = asRecord(rec.account);
  const payer = asRecord(rec.payer);

  const billed = asNumber(rec.billed_amount_cents ?? rec.billed_cents, 0);
  const expected = asNumber(rec.expected_amount_cents ?? rec.expected_cents, 0);
  const paid = asNumber(
    rec.paid_amount_cents ?? rec.verified_paid_cents ?? rec.paid_cents,
    0,
  );
  const remaining =
    rec.remaining_owed_cents !== undefined
      ? asNumber(rec.remaining_owed_cents, Math.max(0, expected - paid))
      : Math.max(0, expected - paid);

  const rawFlags = asArray(rec.flags ?? rec.data_quality_flags ?? rec.alerts);
  const flags = rawFlags.map(normalizeFlag);

  const appealDeadline = asNullableString(
    rec.appeal_deadline ?? rec.appeal_deadline_date,
  );
  const daysUntil =
    asNullableNumber(rec.days_until_deadline ?? rec.days_remaining) ??
    computeDaysUntil(appealDeadline);

  const denialReceivedDate = asNullableString(rec.denial_received_date);
  const needsDateCheck =
    rec.needs_date_check !== undefined
      ? asBoolean(rec.needs_date_check)
      : !appealDeadline ||
        !denialReceivedDate ||
        flags.some((f) => /date|deadline|sentinel/i.test(f.code));

  const isExpired =
    rec.is_expired !== undefined
      ? asBoolean(rec.is_expired)
      : daysUntil !== null && daysUntil < 0;

  const rawPayerName =
    asNullableString(rec.payer_name) ?? asNullableString(payer.name) ?? null;
  const isUnknownPayer =
    asBoolean(payer.is_unknown, false) ||
    (rawPayerName !== null && rawPayerName.toLowerCase() === "unknown payer");

  return {
    id: asString(rec.id),
    account_id: asString(rec.account_id ?? account.account_id ?? account.id),
    hospital_name:
      asNullableString(rec.hospital_name) ??
      asNullableString(account.hospital_name) ??
      asNullableString(account.name) ??
      asString(rec.account_id, "Unknown Hospital"),
    claim_number: asString(rec.claim_number ?? rec.raw_claim_number),
    normalized_claim_number: asString(
      rec.normalized_claim_number ?? rec.claim_number ?? rec.raw_claim_number,
    ),
    patient_ref: asNullableString(rec.patient_ref),
    payer_id: asNullableString(rec.payer_id ?? payer.id),
    payer_name: isUnknownPayer ? null : rawPayerName,
    date_of_service: asNullableString(rec.date_of_service),
    denial_date: asNullableString(rec.denial_date),
    denial_received_date: denialReceivedDate,
    appeal_deadline: appealDeadline,
    days_until_deadline: daysUntil,
    next_follow_up: asNullableString(rec.next_follow_up),
    denial_reason: asNullableString(rec.denial_reason),
    status: asString(rec.status, "New"),
    billed_amount_cents: billed,
    expected_amount_cents: expected,
    paid_amount_cents: paid,
    remaining_owed_cents: remaining,
    flags,
    has_flags:
      rec.has_flags !== undefined ? asBoolean(rec.has_flags) : flags.length > 0,
    is_expired: isExpired,
    needs_date_check: needsDateCheck,
    created_at: asNullableString(rec.created_at),
    updated_at: asNullableString(rec.updated_at),
    version: asNumber(rec.version, 0),
    pinned: typeof rec.pinned === "boolean" ? rec.pinned : undefined,
  };
}

function normalizePayment(raw: unknown): PaymentRecord {
  const rec = asRecord(raw);
  return {
    id: asString(rec.id ?? rec.reference_normalized ?? rec.reference),
    account_id: asString(rec.account_id),
    claim_number: asString(
      rec.claim_number ?? rec.normalized_claim_number ?? rec.raw_claim_number,
    ),
    payment_date: asNullableString(rec.payment_date),
    amount_cents: asNumber(rec.amount_cents, 0),
    reference: asString(
      rec.reference ?? rec.reference_raw ?? rec.reference_normalized,
      "—",
    ),
    reference_normalized:
      asNullableString(rec.reference_normalized) ?? undefined,
    matched:
      rec.is_unmatched !== undefined
        ? !asBoolean(rec.is_unmatched, false)
        : rec.matched !== undefined
          ? asBoolean(rec.matched, true)
          : true,
    created_at: asNullableString(rec.created_at),
  };
}

function asNameString(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : null;
}

function normalizeRevision(raw: unknown, activityId: string): ActivityRevision {
  const rec = asRecord(raw);
  const user = asRecord(rec.user);
  const editor = asRecord(rec.editor);
  const source = asNullableString(rec.source);

  const editedBy =
    asNameString(rec.edited_by_name) ??
    asNameString(rec.edited_by) ??
    asNameString(rec.editor_name) ??
    asNameString(user.full_name) ??
    asNameString(user.name) ??
    asNameString(editor.full_name) ??
    asNameString(editor.name) ??
    (source === "import" ? "CSV Import" : "Analyst");

  return {
    id: asString(
      rec.id,
      `${activityId}-${Math.random().toString(36).slice(2, 7)}`,
    ),
    activity_id: asString(rec.activity_id, activityId),
    previous_type: asNullableString(rec.previous_type ?? rec.old_type),
    previous_note: asString(rec.previous_note ?? rec.old_note ?? rec.note),
    previous_activity_date: asNullableString(
      rec.previous_activity_date ?? rec.old_activity_date,
    ),
    edit_reason: asNullableString(rec.edit_reason ?? rec.reason),
    edited_by: editedBy,
    edited_at: asString(rec.edited_at ?? rec.created_at),
  };
}

function normalizeActivity(raw: unknown): ActivityItem {
  const rec = asRecord(raw);
  const id = asString(rec.id);
  const rawType = asString(rec.type, "Note");
  const validType: ActivityType =
    rawType === "Call" ||
    rawType === "Email" ||
    rawType === "Chat" ||
    rawType === "Note"
      ? rawType
      : "Note";
  const rawRevs = asArray(rec.revisions ?? rec.activity_revisions);
  const user = asRecord(rec.user);
  const source = asNullableString(rec.source);

  return {
    id,
    claim_id: asString(rec.claim_id),
    type: validType,
    note: asString(rec.note),
    activity_date: asString(rec.activity_date ?? rec.created_at),
    author_name:
      asNameString(rec.author_name) ??
      asNameString(rec.author) ??
      asNameString(user.full_name) ??
      asNameString(user.name) ??
      (source === "import" ? "CSV Import" : "Analyst"),
    created_at: asNullableString(rec.created_at),
    updated_at: asNullableString(rec.updated_at),
    revisions: rawRevs.map((rev) => normalizeRevision(rev, id)),
  };
}

function normalizeStatusHistory(raw: unknown): StatusHistoryItem {
  const rec = asRecord(raw);
  const fromStatus = asNullableString(
    rec.previous_status ?? rec.from_status ?? rec.old_status,
  );
  const toStatus = asString(rec.new_status ?? rec.to_status ?? rec.status);
  const changedByUserId = asNullableString(rec.changed_by_user_id);
  const source = asNullableString(rec.source);
  const user = asRecord(rec.user);

  const changedBy =
    asNameString(rec.changed_by_name) ??
    asNameString(rec.changed_by) ??
    asNameString(user.full_name) ??
    asNameString(user.name) ??
    (source === "import" ||
    (source !== "manual" &&
      changedByUserId === null &&
      Boolean(fromStatus || toStatus))
      ? "CSV Import"
      : "Analyst");

  return {
    id: asString(rec.id, Math.random().toString(36).slice(2, 8)),
    from_status: fromStatus,
    to_status: toStatus,
    reason: asNullableString(rec.reason),
    changed_by: changedBy,
    changed_at: asString(rec.changed_at ?? rec.created_at),
  };
}

function normalizeEntityCounts(raw: unknown): ImportEntityCounts {
  const rec = asRecord(raw);
  const inserted = asNumber(rec.inserted ?? rec.created ?? rec.added, 0);
  const updated = asNumber(rec.updated ?? rec.merged, 0);
  const skipped = asNumber(rec.skipped ?? rec.duplicates ?? rec.ignored, 0);
  const quarantined = asNumber(rec.quarantined ?? rec.unmatched, 0);
  const processed = asNumber(
    rec.processed ?? rec.total ?? rec.rows,
    inserted + updated + skipped + quarantined,
  );
  return { processed, inserted, updated, skipped, quarantined };
}

export const api = {
  async health(): Promise<HealthResponse> {
    const raw = asRecord(await request<unknown>("/health"));
    return {
      status: asString(raw.status, "ok"),
      db_ok: asBoolean(raw.db_ok ?? raw.db ?? raw.database_ok, true),
      llm_configured: asBoolean(raw.llm_configured ?? raw.llm_available, false),
    };
  },

  async login(email: string, password: string): Promise<User> {
    const raw = await request<unknown>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
    return normalizeUser(raw);
  },

  async logout(): Promise<void> {
    await request<unknown>("/api/auth/logout", { method: "POST" });
  },

  async me(): Promise<User> {
    const raw = await request<unknown>("/api/auth/me");
    return normalizeUser(raw);
  },

  async patchMe(payload: { desk_layout: DeskLayoutPayload }): Promise<User> {
    const raw = await request<unknown>("/api/auth/me", {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
    return normalizeUser(raw);
  },

  async getAdminOverview(): Promise<AdminOverview> {
    const rec = asRecord(await request<unknown>("/api/admin/overview"));
    const users: AdminUser[] = asArray(rec.users).map((row) => {
      const item = asRecord(row);
      return {
        id: asNumber(item.id, 0),
        email: asString(item.email),
        name: asString(item.full_name ?? item.name),
        role: asString(item.role),
        is_active: asBoolean(item.is_active, true),
        desk_layout: normalizeDeskLayout(item.desk_layout),
        llm_alloc: normalizeLlmAlloc(item.llm_alloc),
      };
    });
    return {
      users,
      analyst_count: asNumber(rec.analyst_count, 0),
      lead_count: asNumber(rec.lead_count, 0),
      admin_count: asNumber(rec.admin_count, 0),
      plan: {
        key: asString(asRecord(rec.plan).key, "desk"),
        label: asString(asRecord(rec.plan).label, "Desk"),
        can_upgrade: asBoolean(asRecord(rec.plan).can_upgrade, false),
      },
    };
  },

  async patchAdminUser(
    userId: number,
    payload: {
      role?: string;
      is_active?: boolean;
      desk_layout?: DeskLayoutPayload | null;
      llm_alloc?: LlmAlloc | null;
    },
  ): Promise<AdminUser> {
    const item = asRecord(
      await request<unknown>(`/api/admin/users/${userId}`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      }),
    );
    return {
      id: asNumber(item.id, 0),
      email: asString(item.email),
      name: asString(item.full_name ?? item.name),
      role: asString(item.role),
      is_active: asBoolean(item.is_active, true),
      desk_layout: normalizeDeskLayout(item.desk_layout),
      llm_alloc: normalizeLlmAlloc(item.llm_alloc),
    };
  },

  async upgradeDeskPlan(): Promise<{
    key: string;
    label: string;
    can_upgrade: boolean;
  }> {
    const rec = asRecord(
      await request<unknown>("/api/admin/plan/upgrade", { method: "POST" }),
    );
    return {
      key: asString(rec.key, "recovery"),
      label: asString(rec.label, "Recovery"),
      can_upgrade: asBoolean(rec.can_upgrade, false),
    };
  },

  async listClaims(params: ClaimsQueryParams): Promise<ClaimsListResponse> {
    const sp = new URLSearchParams();
    sp.set("view", params.view);
    if (params.account_id) sp.set("account_id", params.account_id);
    if (params.payer_id) sp.set("payer_id", params.payer_id);
    if (params.status) sp.set("status", params.status);
    if (params.q && params.q.trim()) sp.set("q", params.q.trim());
    if (params.has_flags) sp.set("has_flags", "true");
    if (params.pinned) sp.set("pinned", "true");
    if (params.page) sp.set("page", String(params.page));
    if (params.page_size) sp.set("page_size", String(params.page_size));

    const raw = await request<unknown>(`/api/claims?${sp.toString()}`);

    const rawItems = Array.isArray(raw)
      ? raw
      : asArray(
          asRecord(raw).items ?? asRecord(raw).claims ?? asRecord(raw).results,
        );
    const items = rawItems.map(normalizeClaimSummary);
    const rec = asRecord(raw);
    const sum = asRecord(rec.summary ?? rec.stats ?? rec.kpis);
    const countsRec = asRecord(
      rec.view_counts ?? rec.tab_counts ?? sum.view_counts,
    );

    const openStatuses = new Set(["New", "In Review", "Appealed"]);
    const fallbackCritical = items.filter(
      (c) =>
        openStatuses.has(c.status) &&
        c.days_until_deadline !== null &&
        c.days_until_deadline >= 0 &&
        c.days_until_deadline <= 14,
    ).length;
    const fallbackNeedsDate = items.filter((c) => c.needs_date_check).length;
    const fallbackOpenBalance = items
      .filter((c) => openStatuses.has(c.status))
      .reduce((acc, c) => acc + c.remaining_owed_cents, 0);
    const fallbackDataAlerts = items.filter((c) => c.has_flags).length;

    const summary: WorkQueueSummary = {
      critical_14d_count: asNumber(
        sum.critical_14d_count ?? sum.critical_count ?? sum.critical_14d,
        fallbackCritical,
      ),
      needs_date_check_count: asNumber(
        sum.needs_date_check_count ??
          sum.missing_deadline_count ??
          sum.needs_date_check,
        fallbackNeedsDate,
      ),
      open_balance_cents: asNumber(
        sum.open_balance_cents ??
          sum.total_open_balance_cents ??
          sum.remaining_owed_cents,
        fallbackOpenBalance,
      ),
      data_alerts_count: asNumber(
        sum.data_alerts_count ?? sum.flagged_count ?? sum.data_alerts,
        fallbackDataAlerts,
      ),
      view_counts:
        Object.keys(countsRec).length > 0
          ? {
              today: asNullableNumber(countsRec.today) ?? undefined,
              exceptions: asNullableNumber(countsRec.exceptions) ?? undefined,
              expired: asNullableNumber(countsRec.expired) ?? undefined,
              closed: asNullableNumber(countsRec.closed) ?? undefined,
            }
          : undefined,
    };

    const filtersRec = asRecord(rec.filters ?? rec.facets);
    const rawAccounts = asArray(rec.accounts ?? filtersRec.accounts);
    const rawPayers = asArray(rec.payers ?? filtersRec.payers);

    const accountMap = new Map<string, AccountOption>();
    for (const a of rawAccounts) {
      const ar = asRecord(a);
      const id = asString(ar.account_id ?? ar.id);
      if (id) {
        accountMap.set(id, {
          id,
          name: asString(ar.hospital_name ?? ar.name, id),
          city: asNullableString(ar.city),
          state: asNullableString(ar.state),
        });
      }
    }
    for (const item of items) {
      if (item.account_id && !accountMap.has(item.account_id)) {
        accountMap.set(item.account_id, {
          id: item.account_id,
          name: item.hospital_name,
        });
      }
    }

    const payerMap = new Map<string, PayerOption>();
    for (const p of rawPayers) {
      const pr = asRecord(p);
      const id = asString(pr.payer_id ?? pr.id ?? pr.name);
      const name = asString(pr.payer_name ?? pr.name, id);
      if (id) payerMap.set(id, { id, name });
    }
    for (const item of items) {
      const pid = item.payer_id ?? item.payer_name;
      if (pid && item.payer_name && !payerMap.has(pid)) {
        payerMap.set(pid, { id: pid, name: item.payer_name });
      }
    }

    return {
      items,
      total: asNumber(rec.total ?? rec.total_count, items.length),
      page: asNumber(rec.page, params.page ?? 1),
      page_size: asNumber(rec.page_size, params.page_size ?? 25),
      pinned_count: asNullableNumber(rec.pinned_count) ?? undefined,
      summary,
      accounts: Array.from(accountMap.values()).sort((a, b) =>
        a.name.localeCompare(b.name),
      ),
      payers: Array.from(payerMap.values()).sort((a, b) =>
        a.name.localeCompare(b.name),
      ),
    };
  },

  async getClaim(claimId: string): Promise<ClaimDetail> {
    const raw = await request<unknown>(
      `/api/claims/${encodeURIComponent(claimId)}`,
    );
    const outer = asRecord(raw);
    const claimRec = outer.claim ? asRecord(outer.claim) : outer;
    const base = normalizeClaimSummary(claimRec);
    const account = asRecord(claimRec.account ?? outer.account);

    const payments = asArray(outer.payments ?? claimRec.payments).map(
      normalizePayment,
    );
    const activities = asArray(outer.activities ?? claimRec.activities).map(
      normalizeActivity,
    );
    const statusHistory = asArray(
      outer.status_history ?? claimRec.status_history,
    ).map(normalizeStatusHistory);

    return {
      ...base,
      hospital_city: asNullableString(claimRec.hospital_city ?? account.city),
      hospital_state: asNullableString(
        claimRec.hospital_state ?? account.state,
      ),
      payments,
      activities,
      status_history: statusHistory,
    };
  },

  async createActivity(
    claimId: string,
    payload: CreateActivityPayload,
  ): Promise<ActivityItem> {
    const raw = await request<unknown>(
      `/api/claims/${encodeURIComponent(claimId)}/activities`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
    const rec = asRecord(raw);
    return normalizeActivity(rec.activity ?? rec);
  },

  async callPayer(claimId: string, payload: CallPayerPayload): Promise<CommsActionResponse> {
    return request(`/api/claims/${encodeURIComponent(claimId)}/comms/call`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  async textPayer(claimId: string, payload: TextPayerPayload): Promise<CommsActionResponse> {
    return request(`/api/claims/${encodeURIComponent(claimId)}/comms/sms`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  async listComms(claimId: string): Promise<CommsEvent[]> {
    return request(`/api/claims/${encodeURIComponent(claimId)}/comms`);
  },

  async updateActivity(
    activityId: string,
    payload: UpdateActivityPayload,
  ): Promise<ActivityItem> {
    const raw = await request<unknown>(
      `/api/activities/${encodeURIComponent(activityId)}`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      },
    );
    const rec = asRecord(raw);
    return normalizeActivity(rec.activity ?? rec);
  },

  async pinClaim(claimId: string): Promise<PinResponse> {
    return request<PinResponse>(
      `/api/claims/${encodeURIComponent(claimId)}/pin`,
      { method: "POST", body: JSON.stringify({}) },
    );
  },

  async unpinClaim(claimId: string): Promise<PinResponse> {
    return request<PinResponse>(
      `/api/claims/${encodeURIComponent(claimId)}/pin`,
      { method: "DELETE" },
    );
  },

  async attachPayment(
    paymentId: string,
    payload: AttachPaymentPayload,
  ): Promise<AttachedPayment> {
    return request<AttachedPayment>(
      `/api/payments/${encodeURIComponent(paymentId)}/attach`,
      { method: "POST", body: JSON.stringify(payload) },
    );
  },

  async dismissPayment(
    paymentId: string,
    payload: DismissPaymentPayload,
  ): Promise<DismissedPayment> {
    return request<DismissedPayment>(
      `/api/payments/${encodeURIComponent(paymentId)}/dismiss`,
      { method: "POST", body: JSON.stringify(payload) },
    );
  },

  async updateClaimStatus(
    claimId: string,
    payload: UpdateStatusPayload,
  ): Promise<ClaimDetail> {
    const raw = await request<unknown>(
      `/api/claims/${encodeURIComponent(claimId)}/status`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
    const outer = asRecord(raw);
    const claimRec = outer.claim ? asRecord(outer.claim) : outer;
    const base = normalizeClaimSummary(claimRec);
    return {
      ...base,
      payments: asArray(outer.payments ?? claimRec.payments).map(
        normalizePayment,
      ),
      activities: asArray(outer.activities ?? claimRec.activities).map(
        normalizeActivity,
      ),
      status_history: asArray(
        outer.status_history ?? claimRec.status_history,
      ).map(normalizeStatusHistory),
    };
  },

  async generateClaimAiSummary(claimId: string): Promise<AiSummaryResponse> {
    const raw = asRecord(
      await request<unknown>(
        `/api/claims/${encodeURIComponent(claimId)}/ai-summary`,
        {
          method: "POST",
        },
      ),
    );
    const summaryText =
      asNullableString(raw.summary) ??
      asNullableString(raw.narrative) ??
      asNullableString(raw.content) ??
      "";
    const bullets = asArray(raw.bullets ?? raw.key_points ?? raw.highlights)
      .map((item) => asString(item))
      .filter(Boolean);
    const nextSteps = asArray(raw.next_steps ?? raw.recommended_actions)
      .map((item) => asString(item))
      .filter(Boolean);

    return {
      summary: summaryText,
      bullets,
      next_steps: nextSteps,
      verified_status: asNullableString(raw.verified_status),
      verified_paid_amount_cents: asNullableNumber(
        raw.verified_paid_amount_cents,
      ),
      phi_redacted: asBoolean(raw.phi_redacted, true),
      read_only: asBoolean(raw.read_only, true),
      model: asNullableString(raw.model),
      generated_at: asNullableString(raw.generated_at),
    };
  },

  async getDashboardRecovery(
    month?: string,
  ): Promise<DashboardRecoveryResponse> {
    const qs = month ? `?month=${encodeURIComponent(month)}` : "";
    const raw = asRecord(
      await request<unknown>(`/api/dashboard/recovery${qs}`),
    );
    const kpisRec = asRecord(raw.kpis ?? raw.summary ?? raw.totals ?? raw);
    const quarantineRec = asRecord(raw.unmatched_quarantine);

    const overTimeRaw = asArray(
      raw.recovery_over_time ??
        raw.over_time ??
        raw.monthly_recovery ??
        raw.by_month ??
        raw.series,
    );
    const overTime: RecoveryTimePoint[] = overTimeRaw.map((entry) => {
      const r = asRecord(entry);
      const m = asString(r.month ?? r.period ?? r.date);
      return {
        month: m,
        label: asNullableString(r.label) ?? formatMonthLabel(m),
        recovered_cents: asNumber(
          r.amount_cents ?? r.recovered_cents ?? r.paid_amount_cents,
          0,
        ),
        expected_cents:
          asNullableNumber(r.expected_cents ?? r.expected_amount_cents) ??
          undefined,
        claim_count:
          asNullableNumber(
            r.payment_count ?? r.claim_count ?? r.payments_count,
          ) ?? undefined,
      };
    });

    const byHospitalRaw = asArray(
      raw.by_hospital ?? raw.by_account ?? raw.hospitals,
    );
    const byHospital: HospitalRecoveryPoint[] = byHospitalRaw.map((entry) => {
      const r = asRecord(entry);
      const recovered = asNumber(
        r.amount_cents ?? r.recovered_cents ?? r.paid_amount_cents,
        0,
      );
      const expected = asNumber(r.expected_cents ?? r.expected_amount_cents, 0);
      return {
        account_id: asString(r.account_id ?? r.id),
        hospital_name: asString(r.hospital_name ?? r.name ?? r.account_id),
        recovered_cents: recovered,
        expected_cents: expected,
        remaining_owed_cents: asNumber(
          r.remaining_owed_cents ?? r.open_balance_cents,
          0,
        ),
        claim_count: asNumber(r.payment_count ?? r.claim_count ?? r.claims, 0),
      };
    });

    const byPayerRaw = asArray(raw.by_payer ?? raw.payers);
    const byPayer: PayerRecoveryPoint[] = byPayerRaw.map((entry) => {
      const r = asRecord(entry);
      const recovered = asNumber(
        r.amount_cents ?? r.recovered_cents ?? r.paid_amount_cents,
        0,
      );
      const expected = asNumber(r.expected_cents ?? r.expected_amount_cents, 0);
      return {
        payer_id: asString(r.payer_id ?? r.id ?? r.payer_name),
        payer_name: asString(r.payer_name ?? r.name, "Unknown Payer"),
        recovered_cents: recovered,
        expected_cents: expected,
        remaining_owed_cents: asNumber(
          r.remaining_owed_cents ?? r.open_balance_cents,
          0,
        ),
        claim_count: asNumber(r.payment_count ?? r.claim_count ?? r.claims, 0),
      };
    });

    const unmatchedItems: UnmatchedPayment[] = asArray(
      quarantineRec.items ?? raw.unmatched_payments,
    ).map((entry, idx) => {
      const r = asRecord(entry);
      const holdFlags = asArray(r.data_quality_flags).map((f) => asString(f)).filter(Boolean);
      return {
        id: asString(r.id ?? r.reference_normalized, `unmatched-${idx}`),
        account_id: asString(r.account_id, "—"),
        claim_number: asString(
          r.normalized_claim_number ?? r.raw_claim_number ?? r.claim_number,
          "—",
        ),
        payment_date: asNullableString(r.payment_date),
        amount_cents: asNumber(r.amount_cents, 0),
        reference: asString(
          r.reference_normalized ?? r.reference_raw ?? r.reference,
          "—",
        ),
        reason: asNullableString(r.reason ?? r.error) ?? heldPaymentReason(holdFlags),
        hold_flags: holdFlags,
      };
    });

    const totalRecovered = asNumber(
      kpisRec.total_matched_recovered_cents ??
        kpisRec.total_recovered_cents ??
        kpisRec.recovered_cents ??
        kpisRec.paid_amount_cents,
      overTime.reduce((sum, item) => sum + item.recovered_cents, 0),
    );
    const thisMonthRecovered = asNumber(kpisRec.this_month_recovered_cents, 0);
    const totalExpected = asNumber(
      kpisRec.total_expected_cents ??
        kpisRec.expected_cents ??
        kpisRec.expected_amount_cents,
      byHospital.reduce((sum, item) => sum + item.expected_cents, 0),
    );
    const openBalance = asNumber(
      kpisRec.open_remaining_owed_cents ??
        kpisRec.open_balance_cents ??
        kpisRec.remaining_owed_cents,
      Math.max(0, totalExpected - totalRecovered),
    );
    const denominator =
      totalExpected > 0 ? totalExpected : totalRecovered + openBalance;
    const computedRate =
      denominator > 0
        ? Math.round((totalRecovered / denominator) * 1000) / 10
        : 0;

    const resolvedMonth = asNullableString(raw.month ?? month ?? null);
    const availableMonthsSet = new Set<string>(
      asArray(raw.available_months ?? raw.months)
        .map((m) => asString(m))
        .filter(Boolean),
    );
    for (const pt of overTime) {
      if (pt.month) availableMonthsSet.add(pt.month);
    }
    if (resolvedMonth && resolvedMonth !== "all")
      availableMonthsSet.add(resolvedMonth);
    const availableMonths = Array.from(availableMonthsSet).sort().reverse();

    return {
      month: resolvedMonth,
      available_months: availableMonths,
      kpis: {
        total_recovered_cents: totalRecovered,
        this_month_recovered_cents: thisMonthRecovered,
        total_matched_payment_count: asNumber(
          kpisRec.total_matched_payment_count,
          overTime.reduce((sum, pt) => sum + (pt.claim_count ?? 0), 0),
        ),
        total_expected_cents: totalExpected,
        total_billed_cents: asNumber(
          kpisRec.total_billed_cents ?? kpisRec.billed_amount_cents,
          0,
        ),
        open_balance_cents: openBalance,
        recovery_rate_pct: asNumber(kpisRec.recovery_rate_pct, computedRate),
        open_claims_count: asNumber(
          kpisRec.open_claims_count ?? kpisRec.open_claims,
          0,
        ),
        paid_claims_count: asNumber(
          kpisRec.paid_claims_count ?? kpisRec.paid_claims,
          0,
        ),
        critical_claims_count: asNumber(
          kpisRec.critical_claims_count ?? kpisRec.critical_14d_count,
          0,
        ),
        unmatched_payments_count: asNumber(
          quarantineRec.count ?? kpisRec.unmatched_payments_count,
          unmatchedItems.length,
        ),
        unmatched_payments_cents: asNumber(
          quarantineRec.total_amount_cents ?? kpisRec.unmatched_payments_cents,
          unmatchedItems.reduce((sum, p) => sum + Math.abs(p.amount_cents), 0),
        ),
        held_reversal_count: asNumber(quarantineRec.held_reversal_count, 0),
        held_reversal_cents: asNumber(quarantineRec.held_reversal_cents, 0),
      },
      over_time: overTime,
      by_hospital: byHospital,
      by_payer: byPayer,
      unmatched_payments: unmatchedItems,
    };
  },

  async generateDashboardAiNarrative(
    month?: string,
  ): Promise<AiNarrativeResponse> {
    const raw = asRecord(
      await request<unknown>("/api/dashboard/ai-narrative", {
        method: "POST",
        body: JSON.stringify(month ? { month } : {}),
      }),
    );
    return {
      narrative:
        asNullableString(raw.narrative) ??
        asNullableString(raw.summary) ??
        asNullableString(raw.content) ??
        "",
      highlights: asArray(raw.highlights ?? raw.bullets ?? raw.key_points)
        .map((item) => asString(item))
        .filter(Boolean),
      phi_redacted: asBoolean(raw.phi_redacted, true),
      read_only: asBoolean(raw.read_only, true),
      model: asNullableString(raw.model),
      generated_at: asNullableString(raw.generated_at),
    };
  },

  async listImportBatches(): Promise<ImportBatchResponse[]> {
    type ImportBatchPayload = Pick<
      ImportBatchResponse,
      | "id"
      | "source"
      | "status"
      | "files_processed"
      | "summary"
      | "created_at"
      | "issues"
    >;
    const batches = await request<ImportBatchPayload[]>("/api/imports/batches");
    return batches.map((batch) => ({
      ...batch,
      ...normalizeImportResult(batch, []),
    }));
  },

  async uploadCsvImports(files: File[]): Promise<ImportResultResponse> {
    const formData = new FormData();
    for (const file of files) {
      formData.append("files", file, file.name);
    }
    const raw = asRecord(
      await request<unknown>("/api/imports", {
        method: "POST",
        body: formData,
      }),
    );
    return normalizeImportResult(
      raw,
      files.map((f) => f.name),
    );
  },

  async importDirectory(path?: string): Promise<ImportResultResponse> {
    const raw = asRecord(
      await request<unknown>("/api/imports/dir", {
        method: "POST",
        body: JSON.stringify(path ? { path } : {}),
      }),
    );
    return normalizeImportResult(raw, []);
  },

  getLocalModels(): Promise<LocalModels> {
    return request<LocalModels>("/api/local/models");
  },

  selectLocalModel(selection: { provider: ModelProvider; model: string }): Promise<LocalModels> {
    return request<LocalModels>("/api/local/models/select", {
      method: "POST",
      body: JSON.stringify(selection),
    });
  },

  async getLocalRuntime(): Promise<LocalRuntime> {
    const raw = asRecord(await request<unknown>("/api/local/runtime"));
    return {
      provider: raw.provider === "zdr" ? "zdr" : "local",
      llm_configured: asBoolean(raw.llm_configured, false),
      llm_reachable: typeof raw.llm_reachable === "boolean" ? raw.llm_reachable : null,
      llm_model: asNullableString(raw.llm_model),
      llm_timeout_seconds: asNumber(raw.llm_timeout_seconds, 120),
      ollama_detected: asBoolean(raw.ollama_detected, false),
      warmup_recommended: asBoolean(raw.warmup_recommended, false),
      cache:
        raw.cache && typeof raw.cache === "object" && !Array.isArray(raw.cache)
          ? (raw.cache as Record<string, unknown>)
          : null,
      hardware:
        raw.hardware &&
        typeof raw.hardware === "object" &&
        !Array.isArray(raw.hardware)
          ? (raw.hardware as Record<string, unknown>)
          : null,
    };
  },

  async warmupLocalRuntime(): Promise<LocalWarmupResponse> {
    const raw = asRecord(
      await request<unknown>("/api/local/warmup", {
        method: "POST",
      }),
    );
    return {
      ok: asBoolean(raw.ok, false),
      llm_model: asNullableString(raw.llm_model),
      warm: asBoolean(raw.warm, false),
      error: asNullableString(raw.error) ?? undefined,
      load_duration_ms:
        typeof raw.load_duration_ms === "number" ? raw.load_duration_ms : null,
      total_duration_ms:
        typeof raw.total_duration_ms === "number" ? raw.total_duration_ms : null,
      eval_count: typeof raw.eval_count === "number" ? raw.eval_count : null,
    };
  },
};

function normalizeImportResult(
  raw: AnyRecord,
  fallbackFiles: string[],
): ImportResultResponse {
  const countsRec = asRecord(raw.counts ?? raw.results ?? raw.summary ?? raw);
  const hasFlatSummary =
    "accounts_inserted" in countsRec ||
    "claims_inserted" in countsRec ||
    "payments_matched" in countsRec;

  const accountsCounts: ImportEntityCounts = hasFlatSummary
    ? {
        inserted: asNumber(countsRec.accounts_inserted, 0),
        updated: asNumber(countsRec.accounts_updated, 0),
        skipped: 0,
        processed:
          asNumber(countsRec.accounts_inserted, 0) +
          asNumber(countsRec.accounts_updated, 0),
      }
    : normalizeEntityCounts(countsRec.accounts);

  const claimsCounts: ImportEntityCounts = hasFlatSummary
    ? {
        inserted: asNumber(countsRec.claims_inserted, 0),
        updated: asNumber(countsRec.claims_updated, 0),
        skipped:
          asNumber(countsRec.claims_skipped_stale, 0) +
          asNumber(countsRec.claims_skipped_error, 0),
        processed:
          asNumber(countsRec.claims_inserted, 0) +
          asNumber(countsRec.claims_updated, 0) +
          asNumber(countsRec.claims_skipped_stale, 0) +
          asNumber(countsRec.claims_skipped_error, 0),
      }
    : normalizeEntityCounts(countsRec.claims);

  const paymentsCounts: ImportEntityCounts = hasFlatSummary
    ? {
        inserted: asNumber(countsRec.payments_matched, 0),
        // Reconciled rows and earlier rows corrected in place by a re-send.
        updated:
          asNumber(countsRec.payments_reconciled, 0) +
          asNumber(countsRec.payments_corrected, 0),
        skipped: asNumber(countsRec.payments_skipped_duplicate, 0),
        quarantined: asNumber(countsRec.payments_unmatched, 0),
        processed:
          asNumber(countsRec.payments_matched, 0) +
          asNumber(countsRec.payments_unmatched, 0) +
          asNumber(countsRec.payments_skipped_duplicate, 0) +
          asNumber(countsRec.payments_corrected, 0),
      }
    : normalizeEntityCounts(countsRec.payments);

  const activitiesCounts: ImportEntityCounts = hasFlatSummary
    ? {
        inserted: asNumber(countsRec.activities_inserted, 0),
        updated: 0,
        skipped: asNumber(countsRec.activities_skipped_duplicate, 0),
        processed:
          asNumber(countsRec.activities_inserted, 0) +
          asNumber(countsRec.activities_skipped_duplicate, 0),
      }
    : normalizeEntityCounts(countsRec.activities);

  const rawUnmatched = asArray(
    raw.unmatched_payments ??
      raw.quarantined_payments ??
      asRecord(raw.payments).unmatched_payments,
  );

  const unmatchedPayments: UnmatchedPayment[] = rawUnmatched.map(
    (item, idx) => {
      const r = asRecord(item);
      const holdFlags = asArray(r.data_quality_flags).map((f) => asString(f)).filter(Boolean);
      return {
        id: asString(
          r.id ?? r.reference_normalized ?? r.reference,
          `unmatched-${idx}`,
        ),
        account_id: asString(r.account_id, "—"),
        claim_number: asString(
          r.normalized_claim_number ?? r.raw_claim_number ?? r.claim_number,
          "—",
        ),
        payment_date: asNullableString(r.payment_date),
        amount_cents: asNumber(r.amount_cents, 0),
        reference: asString(
          r.reference_normalized ?? r.reference_raw ?? r.reference,
          "—",
        ),
        reason:
          asNullableString(r.reason ?? r.error ?? r.quarantine_reason) ??
          heldPaymentReason(holdFlags),
        hold_flags: holdFlags,
      };
    },
  );

  const filesProcessed = asArray(raw.files_processed ?? raw.files)
    .map((f) => asString(f))
    .filter(Boolean);

  const rawIssues = asArray(raw.issues ?? raw.warnings ?? raw.errors);
  const warnings = rawIssues
    .map((w) => {
      if (typeof w === "string") return w;
      const r = asRecord(w);
      const file = asNullableString(r.file_name);
      const row = asNullableNumber(r.row_number);
      const msg = asString(r.message ?? r.code);
      if (!msg) return "";
      const prefix = file ? `${file}${row ? ` (row ${row})` : ""}: ` : "";
      return `${prefix}${msg}`;
    })
    .filter(Boolean);

  return {
    files_processed: filesProcessed.length > 0 ? filesProcessed : fallbackFiles,
    counts: {
      accounts: accountsCounts,
      claims: claimsCounts,
      payments: paymentsCounts,
      activities: activitiesCounts,
      auto_linked_payments: asNumber(
        countsRec.payments_reconciled ??
          countsRec.auto_linked_payments ??
          raw.auto_linked_payments ??
          countsRec.linked_payments,
        0,
      ),
      unmatched_payments: asNumber(
        countsRec.payments_unmatched ??
          countsRec.unmatched_payments ??
          raw.unmatched_payments_count ??
          unmatchedPayments.length,
        unmatchedPayments.length,
      ),
    },
    unmatched_payments: unmatchedPayments,
    warnings,
    message: asNullableString(raw.message) ?? undefined,
  };
}
