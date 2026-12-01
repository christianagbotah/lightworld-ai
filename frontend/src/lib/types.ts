/**
 * Typed contract for the Lightworld AI FastAPI backend (v1).
 * Kept in sync with docs/ARCHITECTURE.md in the repository root.
 */

export type ChatRole = 'user' | 'assistant';

export interface Citation {
  index: number;
  source_id: string;
  title: string;
  url: string;
  license_reference: string;
  synthetic: boolean;
  excerpt: string;
  score: number;
}

export interface Message {
  message_id: string;
  role: ChatRole;
  content: string;
  citations: Citation[];
  created_at: string;
  /** Server-persisted verification state (present on messages loaded
   * from the session history; local optimistic messages omit them). */
  provider?: string | null;
  grounded?: boolean | null;
  /** True for persisted interrupted-stream marker messages: partial
   * unvalidated drafts recorded when a stream was cut off mid-flight. */
  interrupted?: boolean;
  /** Attachments uploaded for this turn through the document pipeline
   * (client-side metadata; the files persist in the tenant document
   * library with full provenance - DIRECTIVE 008 Task 6). */
  attachments?: AttachmentMeta[];
}

export interface SessionSummary {
  session_id: string;
  title: string;
  created_at: string;
  updated_at: string;
  message_count: number;
}

export interface SessionDetail extends SessionSummary {
  messages: Message[];
}

export interface Source {
  source_id: string;
  title: string;
  publisher: string;
  url: string;
  license_reference: string;
  approved_uses: string[];
  synthetic: boolean;
  content_version: string;
  refreshed_at: string;
}

export interface User {
  user_id: string;
  tenant_id: string;
  email: string;
  display_name: string;
  role: string;
}

export interface LoginResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: User;
}

export interface RegisterResponse {
  user_id: string;
  tenant_id: string;
  email: string;
  display_name: string;
}

export interface RegisterInput {
  email: string;
  password: string;
  display_name: string;
}

export interface HealthResponse {
  status: string;
}

export interface ReadyResponse {
  status: string;
  checks?: Record<string, unknown> | unknown[];
}

/** SSE frame payload: event "delta". */
export interface StreamDelta {
  content: string;
  /** DIRECTIVE 004-C: deltas are explicitly provisional until the done frame confirms them. */
  provisional?: boolean;
}

/** SSE frame payload: event "replaced" (drafted answer withheld by the integrity gate). */
export interface StreamReplacedPayload {
  code: string;
  provisional_characters?: number;
  violations?: number;
}

/** SSE frame payload: event "done". */
export interface StreamDone {
  message_id: string;
  content: string;
  citations: Citation[];
  provider: string;
  grounded: boolean;
  /** True when the drafted answer was rejected and replaced by a server-generated notice. */
  replaced?: boolean;
}

/** SSE frame payload: event "error". */
export interface StreamErrorPayload {
  detail: string;
}

/* ---------- DIRECTIVE 006 Task 1: commercial application ---------- */

export interface Plan {
  code: string;
  name: string;
  daily_chat_messages: number;
  price_ghs_month: number;
  description: string;
}

export interface SubscriptionState {
  subscription_id: string | null;
  plan: string | null;
  status: 'none' | 'pending' | 'active' | 'cancelled';
  payment_provider: string | null;
  sandbox: boolean;
  checkout_reference: string | null;
  entitlement_active: boolean;
  current_period_start: string | null;
  current_period_end: string | null;
}

export interface TransactionStatusHistoryEntry {
  from: string;
  to: string;
  actor: string;
  reason: string;
  at: string;
}

export interface PaymentTransaction {
  transaction_id: string;
  reference: string;
  plan_code: string;
  provider: string;
  amount_ghs: number;
  currency: string;
  status: 'pending' | 'confirmed' | 'failed' | 'expired' | 'cancelled' | 'refunded';
  settlement_verified: boolean;
  settlement_channel: string | null;
  status_history: TransactionStatusHistoryEntry[];
  expires_at: string | null;
  settled_at: string | null;
  created_at: string | null;
  sandbox: boolean;
}

export interface UsageState {
  used_today: number;
  quota: number;
  remaining: number;
}

export interface SubscriptionResponse {
  subscription: SubscriptionState;
  pending_subscription: SubscriptionState | null;
  usage: UsageState;
}

export interface SubscribeResponse {
  subscription: SubscriptionState;
  plan: Plan;
  transaction?: PaymentTransaction;
  settlement_required: boolean;
  settlement_hint?: string;
  checkout?: { reference: string; redirect_url: string; sandbox: boolean; provider: string };
}

export interface AdminBillingSummary {
  transactions_by_status: Record<string, number>;
  settled_ghs_this_month: number;
  refunded_ghs_total: number;
  currency: string;
  active_entitlements_by_plan: Record<string, number>;
  note: string;
}

export interface AdminTransactionRecord extends PaymentTransaction {
  tenant_id: string;
}

/* ---------- Task 3: AI workspace registry (honest availability) ---------- */

export type WorkspaceAvailability = 'available' | 'partial' | 'unavailable';

export interface WorkspaceDescriptor {
  id: string;
  name: string;
  tagline: string;
  availability: WorkspaceAvailability;
  availability_label: string;
}

/* ---------- DIRECTIVE 008 Task 6: attachments + capability surface ---------- */

/** One attachment uploaded through the document pipeline for a chat turn. */
export interface AttachmentMeta {
  document_id: string;
  filename: string;
  /** Lower-case file kind (pdf, xlsx, ...) used for capability routing. */
  kind: string;
  status: string;
}

/** The honest capability matrix from GET /routing/capabilities. */
export interface CapabilityEntry {
  label: string;
  available: boolean;
  handler: string;
  refusal_reason?: string;
}

export interface ModelEntry {
  model_id: string;
  name: string;
  family: string;
  status: string;
  weights_source: string;
  license_reference: string;
  qualification: string;
}

export interface CapabilitySurface {
  capabilities: Record<string, CapabilityEntry>;
  models: ModelEntry[];
  serving: { provider: string; note: string };
}

/** The document-library record returned by the upload pipeline. */
export interface UploadedDocument {
  document_id: string;
  filename: string;
  kind: string;
  size_bytes: number;
  sha256: string;
  status: string;
  quarantine_reason: string;
  scan_performed: boolean;
  scan_clean: boolean | null;
}

/* ---------- DIRECTIVE 011 Task 6: document library + analysis ---------- */

/** The full tenant document record (GET /documents, POST /documents). */
export interface DocumentRecord {
  document_id: string;
  filename: string;
  kind: string;
  size_bytes: number;
  sha256: string;
  status: string;
  quarantine_reason: string;
  scan_performed: boolean;
  scan_clean: boolean | null;
  scan_detail: string;
  parser_kind: string;
  parse_notes: string[];
  extracted_chars: number;
  injection_findings: Array<{ family: string; match: string; context: string }>;
  provenance: Record<string, unknown>;
  created_at: string;
}

/** Deterministic extractive summary (POST /documents/{id}/summary). */
export interface DocumentSummaryResponse {
  document_id: string;
  summary: string[];
  method: string;
  computed: boolean;
  note: string;
}

/** Column statistics from structured extraction (CSV/XLSX only). */
export interface StructuredColumnStat {
  dtype?: string;
  stats?: { count: number; sum?: number; min?: number; max?: number; mean?: number };
  non_empty?: number;
}

/** Structured data analysis (GET /documents/{id}/structured). */
export interface DocumentStructuredResponse {
  method: string;
  kind: string;
  headers?: string[];
  row_count?: number;
  truncated?: boolean;
  columns?: Record<string, StructuredColumnStat>;
  sheets?: Record<string, { headers: string[]; row_count: number; truncated: boolean; columns: Record<string, StructuredColumnStat> }>;
  note: string;
}

/** Spreadsheet calculation analysis (GET /documents/{id}/spreadsheet, xlsx only). */
export interface DocumentSpreadsheetResponse {
  method: string;
  kind: string;
  sheets: Record<string, {
    scanned_cells: number;
    numeric_stats: { count: number; sum?: number; min?: number; max?: number; mean?: number };
    formula_count_reported: number;
    formulas: Array<{ cell: string; formula: string; cached_value: unknown }>;
    formulas_without_cached_value: number;
    capped: boolean;
  }>;
  note: string;
}

/** Deterministic document comparison (POST /documents/{id}/compare). */
export interface DocumentCompareResponse {
  method: string;
  documents: {
    a: { document_id: string; filename: string; kind: string; size_bytes: number; sha256: string; parser_kind: string };
    b: { document_id: string; filename: string; kind: string; size_bytes: number; sha256: string; parser_kind: string };
  };
  same_kind: boolean;
  size_delta_bytes: number;
  extracted_chars: { a: number; b: number };
  word_overlap: { jaccard: number; shared_terms: number; only_in_a: string[]; only_in_b: string[] };
  unified_diff: { excerpt: string; truncated: boolean };
  note: string;
}

/** Document question answering (POST /documents/{id}/question). The
 * `model_qa.available` flag is the backend's honest provider verdict.
 * When no provider is wired the keyword lookup is spread at the TOP
 * LEVEL (matches/question_terms); with a provider it is nested under
 * `keyword_lookup`. Both shapes are honoured here. */
export interface DocumentQaResponse {
  document_id: string;
  method?: string;
  matches?: Array<{ score: number; excerpt: string }>;
  question_terms?: string[];
  note?: string;
  keyword_lookup?: { matches: Array<{ score: number; excerpt: string }>; question_terms: string[] };
  model_qa: {
    available: boolean;
    reason?: string;
    method?: string;
    provider?: string;
    answer?: string;
    grounded?: boolean;
    violations?: string[];
    consistent?: boolean;
  };
}

/* ---------- DIRECTIVE 011 Task 6: feedback + incident reporting ---------- */

export type FeedbackKind = 'feedback' | 'incident';
export type FeedbackSeverity = 'low' | 'normal' | 'high' | 'critical';
export type FeedbackStatus = 'open' | 'acknowledged' | 'resolved' | 'declined';

export interface FeedbackSubmissionInput {
  kind: FeedbackKind;
  category: string;
  message: string;
  severity?: FeedbackSeverity;
  session_id?: string | null;
}

export interface FeedbackRecord {
  id: string;
  kind: FeedbackKind;
  category: string;
  severity: FeedbackSeverity;
  message: string;
  session_id: string | null;
  status: FeedbackStatus;
  admin_response: string;
  created_at: string;
  updated_at: string;
}

/* ---------- DIRECTIVE 011 Task 6: Lumi Code workspace ---------- */

export interface CodeProject {
  project_id: string;
  name: string;
  description: string;
  primary_language: string;
  file_count: number;
  created_at: string;
  updated_at: string;
}

export interface CodeFileSummary {
  path: string;
  language: string;
  language_evidence: string;
  revision: number;
  size_bytes: number;
  updated_at: string;
}

export interface CodeFileContent {
  path: string;
  language: string;
  revision: number;
  content: string;
}

export interface CodeFileHistory {
  path: string;
  revisions: Array<{ revision: number; created_at: string }>;
}

export interface StaticCheckEntry {
  check: string;
  passed: boolean;
  line: number;
  detail: string;
}

export interface StaticChecksResult {
  path: string;
  method: string;
  language: string;
  checks: StaticCheckEntry[];
  passed: boolean | null;
  note: string;
}

export interface DiffPreview {
  path: string;
  current_revision: number;
  patch: string;
  additions: number;
  deletions: number;
  truncated: boolean;
  changed: boolean;
  method: string;
}

export interface LanguageDetection {
  path: string;
  language: string;
  evidence: string;
  method: string;
}

/* ---------- DIRECTIVE 011 Task 6: Lumi Research workspace ---------- */

export interface ResearchSession {
  session_id: string;
  title: string;
  topic: string;
  status: string;
  created_at: string;
}

export interface DiscoveredResearchSource {
  url: string;
  title: string;
  publisher: string;
  source_type: string;
  credibility_tier: string;
  credibility_verified: boolean;
  license_reference: string;
  adapter: string;
  notes: string;
}

export interface DiscoveryResponse {
  session_id: string;
  query: string;
  results: DiscoveredResearchSource[];
  unavailable_adapters: string[];
  note: string;
}

export interface ResearchSourceRecordInput {
  url: string;
  title: string;
  publisher: string;
  source_type: string;
  credibility_tier: string;
  credibility_verified: boolean;
  credibility_notes: string;
  license_reference: string;
}

export interface CollectedResearchSource {
  source_id: string;
  title: string;
  publisher: string;
  url: string;
  source_type: string;
  credibility_tier: string;
  credibility_verified: boolean;
  credibility_notes: string;
  license_reference: string;
  retrieved_at: string;
  freshness: string;
}

export interface ResearchClaimInput {
  statement: string;
  source_ref: string;
  value: string;
}

export interface EvidenceCompareResult {
  session_id: string;
  method: string;
  claims_total: number;
  statements_compared: number;
  conflicts: Array<{ statement: string; positions: Array<{ value: string; sources: string[] }> }>;
  agreements: Array<{ statement: string; value: string; sources: string[] }>;
  note: string;
}

export interface ResearchReportSectionInput {
  title: string;
  text: string;
}

export interface ResearchReport {
  title: string;
  session: string;
  sections: ResearchReportSectionInput[];
  evidence_summary: {
    source_count: number;
    verified_count: number;
    freshness_counts: Record<string, number>;
    inventory: Array<{
      title: string;
      publisher: string;
      url: string;
      credibility_tier: string;
      credibility_verified: boolean;
      freshness: string;
      license: string;
    }>;
    citations: string[];
  };
  assembly_method: string;
  note: string;
}

export interface CreateReportResponse {
  report_id: string;
  report: ResearchReport;
}

export interface ReportExportResponse {
  format: string;
  content: string;
}
