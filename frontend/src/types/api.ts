import type { GuideState } from "../lib/guide";
export type UserRole = "analyst" | "lead" | "admin" | string;

export interface DeskPlan {
  key: "desk" | "recovery" | string;
  label: string;
  can_upgrade: boolean;
}

export interface DeskLayoutPayload {
  left: "work-queue" | "dashboard" | "import";
  right: "work-queue" | "dashboard" | "import";
}

export type Horsepower = "desk" | "work" | "bulk" | "zdr";

export interface LlmSlot {
  provider: ModelProvider;
  model: string;
}

export interface LlmAlloc {
  horsepower: Horsepower;
  primary: LlmSlot | null;
  secondary: LlmSlot | null;
}

export interface User {
  id: number | string;
  email: string;
  name: string;
  role: UserRole;
  desk_layout?: DeskLayoutPayload | null;
  llm_alloc?: LlmAlloc | null;
  /** Tour and tip progress; absent when the API predates the in-app guide. */
  guide?: GuideState;
}

export function isAdmin(user: { role?: string } | null | undefined): boolean {
  return user?.role === "admin";
}

export interface AdminUser {
  id: number;
  email: string;
  name: string;
  role: string;
  is_active: boolean;
  desk_layout?: DeskLayoutPayload | null;
  llm_alloc?: LlmAlloc | null;
}

export interface AdminOverview {
  users: AdminUser[];
  analyst_count: number;
  lead_count: number;
  admin_count: number;
  plan: DeskPlan;
}

export interface HealthResponse {
  status: string;
  db_ok: boolean;
  llm_configured: boolean;
}

export type ClaimView = "today" | "exceptions" | "expired" | "closed";

export type ClaimStatus =
  "New" | "In Review" | "Appealed" | "Paid" | "Denied - Final";

export const CLAIM_STATUSES: ClaimStatus[] = [
  "New",
  "In Review",
  "Appealed",
  "Paid",
  "Denied - Final",
];

export type ActivityType = "Call" | "Email" | "Chat" | "Note";

export const ACTIVITY_TYPES: ActivityType[] = ["Call", "Email", "Chat", "Note"];

export interface DataQualityFlag {
  code: string;
  label: string;
  severity: "error" | "warning" | "info";
  message?: string;
}

export interface AccountOption {
  id: string;
  name: string;
  city?: string | null;
  state?: string | null;
}

export interface PayerOption {
  id: string;
  name: string;
}

export interface ClaimSummaryItem {
  id: string;
  account_id: string;
  hospital_name: string;
  claim_number: string;
  normalized_claim_number: string;
  patient_ref: string | null;
  payer_id: string | null;
  payer_name: string | null;
  date_of_service: string | null;
  denial_date: string | null;
  denial_received_date: string | null;
  appeal_deadline: string | null;
  days_until_deadline: number | null;
  next_follow_up: string | null;
  denial_reason: string | null;
  status: ClaimStatus | string;
  billed_amount_cents: number;
  expected_amount_cents: number;
  paid_amount_cents: number;
  remaining_owed_cents: number;
  flags: DataQualityFlag[];
  has_flags: boolean;
  is_expired: boolean;
  needs_date_check: boolean;
  created_at: string | null;
  updated_at: string | null;
  version: number;
  /** Per-user desk pin. Undefined until the backend sends it. */
  pinned?: boolean;
}

export interface WorkQueueSummary {
  critical_14d_count: number;
  needs_date_check_count: number;
  open_balance_cents: number;
  data_alerts_count: number;
  view_counts?: Partial<Record<ClaimView, number>>;
}

export interface ClaimsListResponse {
  items: ClaimSummaryItem[];
  total: number;
  page: number;
  page_size: number;
  /** User's pins across every queue view. Omitted on older backends. */
  pinned_count?: number;
  summary: WorkQueueSummary;
  accounts: AccountOption[];
  payers: PayerOption[];
}

export interface AttachPaymentPayload {
  claim_id: number;
  reason: string;
  /** Required for a row held as a reversal, a $0.00 payment, or a blank reference. */
  confirm_held?: boolean;
  /** Real payment date (YYYY-MM-DD); required for a row held for an unreadable date. */
  payment_date?: string;
}

export interface DismissPaymentPayload {
  /** Why this held row is a confirmed duplicate (required). */
  reason: string;
  /** Optional id of the payment this row repeats. */
  duplicate_of_payment_id?: number;
}

export interface DismissedPayment {
  id: number;
  claim_id: null;
  is_unmatched: true;
  dismissed_at: string;
  dismissal_reason: string;
  duplicate_of_payment_id?: number | null;
}

export interface AttachedPayment {
  id: number;
  claim_id: number;
  account_id: string;
  raw_claim_number: string;
  normalized_claim_number: string;
  payment_date: string;
  amount_cents: number;
  reference_raw: string;
  reference_normalized: string;
  is_unmatched: false;
  data_quality_flags?: string[];
}

export interface PaymentRecord {
  id: string;
  account_id: string;
  claim_number: string;
  payment_date: string | null;
  amount_cents: number;
  reference: string;
  reference_normalized?: string;
  matched: boolean;
  created_at?: string | null;
}

export interface ActivityRevision {
  id: string;
  activity_id: string;
  previous_type?: ActivityType | string | null;
  previous_note: string;
  previous_activity_date?: string | null;
  edit_reason?: string | null;
  edited_by: string;
  edited_at: string;
}

export interface ActivityItem {
  id: string;
  claim_id: string;
  type: ActivityType;
  note: string;
  activity_date: string;
  author_name: string;
  created_at: string | null;
  updated_at: string | null;
  revisions: ActivityRevision[];
}

export interface StatusHistoryItem {
  id: string;
  from_status: string | null;
  to_status: string;
  reason?: string | null;
  changed_by: string;
  changed_at: string;
}

export interface ClaimDetail extends ClaimSummaryItem {
  hospital_city?: string | null;
  hospital_state?: string | null;
  payments: PaymentRecord[];
  activities: ActivityItem[];
  status_history: StatusHistoryItem[];
}

export interface CreateActivityPayload {
  type: ActivityType;
  note: string;
  activity_date?: string;
}

export interface CallPayerPayload {
  to_e164: string;
  from_e164?: string;
}

export interface TextPayerPayload extends CallPayerPayload {
  body: string;
}

export interface CommsActionResponse {
  ok: boolean;
  provider: string;
  provider_sid: string | null;
  status: string;
  activity_id: number | null;
  comms_event_id: number;
}

export interface CommsEvent {
  id: number;
  claim_id: number;
  user_id: number | null;
  activity_id: number | null;
  channel: "voice" | "sms";
  direction: "out" | "in";
  e164_from: string;
  e164_to: string;
  provider: string;
  provider_sid: string | null;
  status: string;
  created_at: string;
}

export interface UpdateActivityPayload {
  type?: ActivityType;
  note?: string;
  activity_date?: string;
  edit_reason?: string;
}

export interface UpdateStatusPayload {
  status: ClaimStatus | string;
  reason?: string;
  confirm_zero_cash?: boolean;
  expected_version?: number;
}

export interface AiSummaryResponse {
  summary: string;
  bullets: string[];
  next_steps: string[];
  verified_status?: string | null;
  verified_paid_amount_cents?: number | null;
  phi_redacted: boolean;
  read_only: boolean;
  model?: string | null;
  generated_at?: string | null;
}

export interface RecoveryTimePoint {
  month: string;
  label: string;
  recovered_cents: number;
  expected_cents?: number;
  claim_count?: number;
}

export interface HospitalRecoveryPoint {
  account_id: string;
  hospital_name: string;
  recovered_cents: number;
  expected_cents: number;
  remaining_owed_cents: number;
  claim_count: number;
}

export interface PayerRecoveryPoint {
  payer_id: string;
  payer_name: string;
  recovered_cents: number;
  expected_cents: number;
  remaining_owed_cents: number;
  claim_count: number;
}

export interface DashboardRecoveryResponse {
  month: string | null;
  available_months: string[];
  kpis: {
    total_recovered_cents: number;
    this_month_recovered_cents: number;
    total_matched_payment_count: number;
    total_expected_cents: number;
    total_billed_cents: number;
    open_balance_cents: number;
    open_claims_count: number;
    paid_claims_count: number;
    critical_claims_count: number;
    unmatched_payments_count: number;
    /** Gross amount held: absolute values, so a reversal never lowers it. */
    unmatched_payments_cents: number;
    held_reversal_count: number;
    /** Held reversals as a positive magnitude. */
    held_reversal_cents: number;
  };
  over_time: RecoveryTimePoint[];
  by_hospital: HospitalRecoveryPoint[];
  by_payer: PayerRecoveryPoint[];
  unmatched_payments: UnmatchedPayment[];
}

export interface AiNarrativeResponse {
  narrative: string;
  highlights: string[];
  phi_redacted: boolean;
  read_only: boolean;
  model?: string | null;
  generated_at?: string | null;
}

export interface UnmatchedPayment {
  id: string;
  account_id: string;
  claim_number: string;
  payment_date: string | null;
  amount_cents: number;
  reference: string;
  reason: string;
  /** Import hold flags (e.g. NEGATIVE_PAYMENT). Empty: waiting only for a matching claim. */
  hold_flags: string[];
}

export interface ImportEntityCounts {
  processed: number;
  inserted: number;
  updated: number;
  skipped: number;
  quarantined?: number;
}

export interface ImportResultResponse {
  files_processed: string[];
  counts: {
    accounts: ImportEntityCounts;
    claims: ImportEntityCounts;
    payments: ImportEntityCounts;
    activities: ImportEntityCounts;
    auto_linked_payments: number;
    unmatched_payments: number;
  };
  unmatched_payments: UnmatchedPayment[];
  warnings: string[];
  message?: string;
}

export interface ImportBatchResponse extends ImportResultResponse {
  id: number;
  source: string;
  status: string;
  summary: Record<string, unknown>;
  created_at: string;
  issues: {
    id: number;
    file_name: string;
    row_number: number | null;
    severity: string;
    code: string;
    entity_key: string | null;
    message: string;
  }[];
}

export interface ClaimsQueryParams {
  view: ClaimView;
  account_id?: string;
  payer_id?: string;
  status?: string;
  q?: string;
  has_flags?: boolean;
  pinned?: boolean;
  page?: number;
  page_size?: number;
}

export interface PinResponse {
  pinned: boolean;
  claim_id: number | string;
}

/** True only when the server said so; an older backend without pins reads as unpinned. */
export function isPinned(claim: { pinned?: boolean } | null | undefined): boolean {
  return claim?.pinned === true;
}

/** Work-queue URL flag for the pinned filter: `?pinned=1` (also accepts `true`). */
export function parsePinnedParam(raw: string | null): boolean {
  return raw === "1" || raw === "true";
}

export type ModelProvider = "local" | "zdr";
export type ModelTier = "compact" | "work" | "bulk";

export interface LocalModel {
  name: string;
  source: ModelProvider;
  tier: ModelTier | null;
  parameter_size: string | null;
  size_bytes: number | null;
  family: string | null;
  fits_vram_hint: boolean;
  icon_hint: "cpu" | "gpu" | "cloud";
  last_seen_at: string | null;
}

export interface LocalModels {
  provider: ModelProvider;
  selected_model: string;
  zdr_configured: boolean;
  llm_reachable: boolean | null;
  catalog: LocalModel[];
  cache: {
    persisted: boolean;
    ollama_tags_cached: boolean;
    ttl_seconds: number;
    catalog_refreshed_at: string | null;
  };
}

export interface LocalRuntime {
  provider?: ModelProvider;
  llm_configured: boolean;
  llm_reachable: boolean | null;
  llm_model: string | null;
  llm_timeout_seconds: number;
  warmup_recommended: boolean;
  ollama_detected: boolean;
  cache?: Record<string, unknown> | null;
  hardware?: Record<string, unknown> | null;
}

export interface LocalWarmupResponse {
  ok: boolean;
  llm_model: string | null;
  warm: boolean;
  error?: string | null;
  load_duration_ms?: number | null;
  total_duration_ms?: number | null;
  eval_count?: number | null;
}
