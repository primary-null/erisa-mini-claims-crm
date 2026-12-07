export type UserRole = 'analyst' | 'admin' | string;

export interface User {
  id: number | string;
  email: string;
  name: string;
  role: UserRole;
}

export interface HealthResponse {
  status: string;
  db_ok: boolean;
  llm_configured: boolean;
}

export type ClaimView = 'today' | 'exceptions' | 'expired' | 'closed';

export type ClaimStatus =
  | 'New'
  | 'In Review'
  | 'Appealed'
  | 'Paid'
  | 'Denied - Final';

export const CLAIM_STATUSES: ClaimStatus[] = [
  'New',
  'In Review',
  'Appealed',
  'Paid',
  'Denied - Final',
];

export type ActivityType = 'Call' | 'Email' | 'Chat' | 'Note';

export const ACTIVITY_TYPES: ActivityType[] = ['Call', 'Email', 'Chat', 'Note'];

export interface DataQualityFlag {
  code: string;
  label: string;
  severity: 'error' | 'warning' | 'info';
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
  summary: WorkQueueSummary;
  accounts: AccountOption[];
  payers: PayerOption[];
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

export interface UpdateActivityPayload {
  type?: ActivityType;
  note?: string;
  activity_date?: string;
  edit_reason?: string;
}

export interface UpdateStatusPayload {
  status: ClaimStatus | string;
  reason?: string;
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
    recovery_rate_pct: number;
    open_claims_count: number;
    paid_claims_count: number;
    critical_claims_count: number;
    unmatched_payments_count: number;
    unmatched_payments_cents: number;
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

export interface ClaimsQueryParams {
  view: ClaimView;
  account_id?: string;
  payer_id?: string;
  status?: string;
  q?: string;
  has_flags?: boolean;
  page?: number;
  page_size?: number;
}
