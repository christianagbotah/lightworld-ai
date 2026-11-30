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
