/**
 * Typed client for the Lightworld AI FastAPI backend.
 *
 * - Every authenticated request sends `Authorization: Bearer <token>`.
 * - JSON error bodies ({"detail": "..."}) are normalized into ApiError.
 * - Transport failures (backend down, CORS) are normalized into NetworkError.
 * - The chat endpoint returns `text/event-stream` over POST; openChatStream
 *   returns the raw Response for the SSE parser in src/lib/sse.ts.
 */
import { API_ROOT, BACKEND_URL } from './config';
import type {
  AdminBillingSummary,
  AdminTransactionRecord,
  CapabilitySurface,
  CodeFileContent,
  CodeFileHistory,
  CodeFileSummary,
  CodeProject,
  CollectedResearchSource,
  CreateReportResponse,
  DiffPreview,
  DiscoveryResponse,
  DocumentCompareResponse,
  DocumentQaResponse,
  DocumentRecord,
  DocumentSpreadsheetResponse,
  DocumentStructuredResponse,
  DocumentSummaryResponse,
  EvidenceCompareResult,
  FeedbackRecord,
  FeedbackSubmissionInput,
  LanguageDetection,
  ResearchClaimInput,
  ResearchReportSectionInput,
  ResearchSession,
  ResearchSourceRecordInput,
  ReportExportResponse,
  StaticChecksResult,
  UploadedDocument,
  HealthResponse,
  LoginResponse,
  PaymentTransaction,
  Plan,
  ReadyResponse,
  RegisterInput,
  RegisterResponse,
  SessionDetail,
  SessionSummary,
  Source,
  SubscribeResponse,
  SubscriptionResponse,
  User,
  WorkspaceDescriptor,
} from './types';

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string) {
    super(detail.length > 0 ? detail : `Request failed with HTTP ${status}.`);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

export class NetworkError extends Error {
  constructor(url: string) {
    super(
      `Cannot reach the backend at ${url}. Check that the service is running and that it allows requests from this origin (CORS).`,
    );
    this.name = 'NetworkError';
  }
}

export function isUnauthorizedError(error: unknown): boolean {
  return error instanceof ApiError && error.status === 401;
}

export function isAbortError(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError';
}

/** Maps any thrown value onto a short, human-readable message for the UI. */
export function describeError(error: unknown): string {
  if (error instanceof ApiError) {
    switch (error.status) {
      case 401:
        return 'Your session is no longer valid. Please sign in again.';
      case 403:
        return 'You do not have permission to perform this action.';
      case 404:
        return 'The requested resource was not found.';
      case 422:
        return `Invalid request: ${error.detail}`;
      case 429:
        return 'Rate limit reached. Please wait a moment and try again.';
      default:
        return error.detail.length > 0 ? error.detail : `The backend returned an unexpected error (HTTP ${error.status}).`;
    }
  }
  if (error instanceof NetworkError) return error.message;
  if (error instanceof Error && error.message.length > 0) return error.message;
  return 'Something went wrong. Please try again.';
}

interface JsonRequestInit {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  token?: string | null;
  body?: unknown;
}

function extractDetail(payload: unknown): string | null {
  if (typeof payload === 'string' && payload.length > 0) return payload;
  if (payload === null || payload === undefined || typeof payload !== 'object') return null;
  const record = payload as Record<string, unknown>;
  const detail = record.detail;
  if (typeof detail === 'string' && detail.length > 0) return detail;
  if (Array.isArray(detail)) return detail.map(describeValidationItem).join('; ');
  if (detail !== null && detail !== undefined && typeof detail === 'object') return JSON.stringify(detail);
  return null;
}

function describeValidationItem(item: unknown): string {
  if (item !== null && typeof item === 'object') {
    const record = item as Record<string, unknown>;
    const loc = Array.isArray(record.loc) ? record.loc.map(String).join('.') : '';
    const message = typeof record.msg === 'string' ? record.msg : JSON.stringify(record);
    return loc.length > 0 ? `${loc}: ${message}` : message;
  }
  return String(item);
}

async function toApiError(response: Response): Promise<ApiError> {
  let detail = '';
  try {
    const text = await response.text();
    if (text.length > 0) {
      try {
        const parsed: unknown = JSON.parse(text);
        detail = extractDetail(parsed) ?? text.slice(0, 200);
      } catch {
        detail = text.slice(0, 200);
      }
    }
  } catch {
    /* the body could not be read; keep the generic detail */
  }
  return new ApiError(response.status, detail);
}

async function requestJson<T>(path: string, init: JsonRequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' };
  if (init.token) headers.Authorization = `Bearer ${init.token}`;
  if (init.body !== undefined) headers['Content-Type'] = 'application/json';

  let response: Response;
  try {
    response = await fetch(`${API_ROOT}${path}`, {
      method: init.method ?? 'GET',
      headers,
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
    });
  } catch (error) {
    if (isAbortError(error)) throw error;
    throw new NetworkError(BACKEND_URL);
  }

  if (!response.ok) throw await toApiError(response);
  return (await response.json()) as T;
}

/* ---------- auth ---------- */

export function registerAccount(input: RegisterInput): Promise<RegisterResponse> {
  return requestJson<RegisterResponse>('/auth/register', { method: 'POST', body: input });
}

export function loginWithPassword(email: string, password: string): Promise<LoginResponse> {
  return requestJson<LoginResponse>('/auth/login', { method: 'POST', body: { email, password } });
}

export function fetchCurrentUser(token: string): Promise<User> {
  return requestJson<User>('/auth/me', { token });
}

/** DIRECTIVE 006 Task 1: profile management (display name). */
export function updateProfile(token: string, displayName: string): Promise<User> {
  return requestJson<User>('/auth/me', {
    method: 'PATCH',
    token,
    body: { display_name: displayName },
  });
}

/** DIRECTIVE 006 Task 1: password change; revokes every other session. */
export function changePassword(token: string, currentPassword: string, newPassword: string): Promise<{ status: string; sessions_revoked: boolean }> {
  return requestJson('/auth/me/password', {
    method: 'POST',
    token,
    body: { current_password: currentPassword, new_password: newPassword },
  });
}

/** DIRECTIVE 006 Task 1: password recovery request (enumeration-proof). */
export function requestPasswordRecovery(email: string): Promise<{ status: string; detail: string }> {
  return requestJson('/auth/recovery/request', {
    method: 'POST',
    body: { email },
  });
}

/** DIRECTIVE 006 Task 1: consume a one-shot reset token. */
export function resetPasswordWithToken(token: string, newPassword: string): Promise<{ status: string }> {
  return requestJson('/auth/recovery/reset', {
    method: 'POST',
    body: { token, new_password: newPassword },
  });
}

/* ---------- sessions ---------- */

export function listSessions(token: string): Promise<SessionSummary[]> {
  return requestJson<SessionSummary[]>('/sessions', { token });
}

export function createSession(token: string, input: { title?: string }): Promise<SessionSummary> {
  return requestJson<SessionSummary>('/sessions', { method: 'POST', token, body: input });
}

export function fetchSessionDetail(token: string, sessionId: string): Promise<SessionDetail> {
  return requestJson<SessionDetail>(`/sessions/${encodeURIComponent(sessionId)}`, { token });
}

export async function deleteSession(token: string, sessionId: string): Promise<void> {
  let response: Response;
  try {
    response = await fetch(`${API_ROOT}/sessions/${encodeURIComponent(sessionId)}`, {
      method: 'DELETE',
      headers: { Authorization: `Bearer ${token}` },
    });
  } catch (error) {
    if (isAbortError(error)) throw error;
    throw new NetworkError(BACKEND_URL);
  }
  if (response.status === 404) return; // already gone; treat as deleted
  if (!response.ok) throw await toApiError(response);
}

/* ---------- sources & ops ---------- */

export function listSources(token: string): Promise<Source[]> {
  return requestJson<Source[]>('/sources', { token });
}

export function fetchHealthStatus(): Promise<HealthResponse> {
  return requestJson<HealthResponse>('/health');
}

export function fetchReadiness(): Promise<ReadyResponse> {
  return requestJson<ReadyResponse>('/ready');
}

/* ---------- chat (SSE over POST) ---------- */
export async function openChatStream(
  token: string,
  sessionId: string,
  message: string,
  signal?: AbortSignal,
  attachmentKinds?: string[],
  attachmentDocumentIds?: string[],
): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(`${API_ROOT}/chat`, {
      method: 'POST',
      headers: {
        Accept: 'text/event-stream',
        'Content-Type': 'application/json',
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({
        session_id: sessionId,
        message,
        ...(attachmentKinds !== undefined && attachmentKinds.length > 0
          ? { attachment_kinds: attachmentKinds }
          : {}),
        // DIRECTIVE 009 Task 4 / DIRECTIVE 011 Task 6: real document ids
        // resolve against the tenant's own library; the backend derives the
        // verified evidence context from the documents themselves.
        ...(attachmentDocumentIds !== undefined && attachmentDocumentIds.length > 0
          ? { attachment_document_ids: attachmentDocumentIds }
          : {}),
      }),
      signal,
    });
  } catch (error) {
    if (isAbortError(error)) throw error;
    throw new NetworkError(BACKEND_URL);
  }
  if (!response.ok) throw await toApiError(response);
  return response;
}

/* ---------- DIRECTIVE 008 Task 6: capability surface + attachments ---------- */

export function fetchCapabilitySurface(token: string): Promise<CapabilitySurface> {
  return requestJson<CapabilitySurface>('/routing/capabilities', { token });
}

/** Upload one attachment through the REAL document pipeline (scan,
 * quarantine, provenance). Returns the document record on success. */
export async function uploadDocument(
  token: string,
  file: File,
): Promise<UploadedDocument> {
  const body = new FormData();
  body.append('file', file);
  let response: Response;
  try {
    response = await fetch(`${API_ROOT}/documents`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
      body,
    });
  } catch (error) {
    if (isAbortError(error)) throw error;
    throw new NetworkError(BACKEND_URL);
  }
  if (!response.ok) throw await toApiError(response);
  return (await response.json()) as UploadedDocument;
}

/* ---------- DIRECTIVE 006 Task 1: billing & subscription ---------- */

export function listPlans(token: string): Promise<Plan[]> {
  return requestJson<Plan[]>('/billing/plans', { token });
}

export function fetchSubscription(token: string): Promise<SubscriptionResponse> {
  return requestJson<SubscriptionResponse>('/billing/subscription', { token });
}

export function subscribeToPlan(token: string, planCode: string, idempotencyKey?: string): Promise<SubscribeResponse> {
  return requestJson<SubscribeResponse>('/billing/subscribe', {
    method: 'POST',
    token,
    body: idempotencyKey === undefined ? { plan_code: planCode } : { plan_code: planCode, idempotency_key: idempotencyKey },
  });
}

/** Sandbox settlement confirmation (development/staging only; the backend
 * refuses in production until the Hubtel contract is verified). */
export function confirmSandboxSettlement(token: string, reference: string): Promise<{ transaction: PaymentTransaction }> {
  return requestJson<{ transaction: PaymentTransaction }>(
    `/billing/checkout/${encodeURIComponent(reference)}/confirm`,
    { method: 'POST', token },
  );
}

export function cancelCheckout(token: string, reference: string): Promise<{ transaction: PaymentTransaction }> {
  return requestJson<{ transaction: PaymentTransaction }>(
    `/billing/checkout/${encodeURIComponent(reference)}/cancel`,
    { method: 'POST', token },
  );
}

export function cancelSubscription(token: string): Promise<{ subscription: SubscriptionResponse['subscription'] }> {
  return requestJson('/billing/cancel', { method: 'POST', token });
}

/** Tenant payment ledger (tenant admin only). */
export function listTransactions(token: string): Promise<PaymentTransaction[]> {
  return requestJson<PaymentTransaction[]>('/billing/transactions', { token });
}

/* ---------- DIRECTIVE 006 Task 1: administrative billing dashboard ---------- */

export function fetchAdminBillingSummary(token: string): Promise<AdminBillingSummary> {
  return requestJson<AdminBillingSummary>('/admin/billing/summary', { token });
}

export function fetchAdminBillingTransactions(token: string): Promise<AdminTransactionRecord[]> {
  return requestJson<AdminTransactionRecord[]>('/admin/billing/transactions', { token });
}

/* ---------- DIRECTIVE 006 Task 3: AI workspace registry ---------- */

export function listWorkspaces(token: string): Promise<WorkspaceDescriptor[]> {
  return requestJson<WorkspaceDescriptor[]>('/workspaces', { token });
}

/* ---------- DIRECTIVE 011 Task 6: document library + analysis ---------- */

/** The tenant's full document library (tenant-isolated on every query). */
export function listDocuments(token: string): Promise<DocumentRecord[]> {
  return requestJson<DocumentRecord[]>('/documents', { token });
}

/** Deterministic extractive summary over the parsed document text. */
export function summarizeDocument(token: string, documentId: string): Promise<DocumentSummaryResponse> {
  return requestJson<DocumentSummaryResponse>(`/documents/${encodeURIComponent(documentId)}/summary`, {
    method: 'POST',
    token,
  });
}

/** Structured data analysis (CSV/XLSX; other kinds refuse honestly with 409). */
export function fetchDocumentStructured(token: string, documentId: string): Promise<DocumentStructuredResponse> {
  return requestJson<DocumentStructuredResponse>(`/documents/${encodeURIComponent(documentId)}/structured`, { token });
}

/** Spreadsheet calculation analysis (xlsx only; other kinds refuse with 409). */
export function fetchDocumentSpreadsheet(token: string, documentId: string): Promise<DocumentSpreadsheetResponse> {
  return requestJson<DocumentSpreadsheetResponse>(`/documents/${encodeURIComponent(documentId)}/spreadsheet`, { token });
}

/** Deterministic comparison against another document in the same tenant. */
export function compareDocuments(token: string, documentId: string, otherDocumentId: string): Promise<DocumentCompareResponse> {
  return requestJson<DocumentCompareResponse>(`/documents/${encodeURIComponent(documentId)}/compare`, {
    method: 'POST',
    token,
    body: { other_document_id: otherDocumentId },
  });
}

/** Document question answering; `model_qa.available` is the honest verdict. */
export function askDocument(token: string, documentId: string, question: string): Promise<DocumentQaResponse> {
  return requestJson<DocumentQaResponse>(`/documents/${encodeURIComponent(documentId)}/question`, {
    method: 'POST',
    token,
    body: { question },
  });
}

/* ---------- DIRECTIVE 011 Task 6: feedback + incident reporting ---------- */

export function submitFeedback(token: string, input: FeedbackSubmissionInput): Promise<FeedbackRecord> {
  return requestJson<FeedbackRecord>('/feedback', { method: 'POST', token, body: input });
}

/** The signed-in user's own submissions (newest first). */
export function listMyFeedback(token: string): Promise<FeedbackRecord[]> {
  return requestJson<FeedbackRecord[]>('/feedback', { token });
}

/* ---------- DIRECTIVE 011 Task 6: Lumi Code workspace ---------- */

export function listCodeProjects(token: string): Promise<CodeProject[]> {
  return requestJson<CodeProject[]>('/code/projects', { token });
}

export function createCodeProject(token: string, input: { name: string; description?: string }): Promise<CodeProject> {
  return requestJson<CodeProject>('/code/projects', { method: 'POST', token, body: input });
}

export function listCodeFiles(token: string, projectId: string): Promise<CodeFileSummary[]> {
  return requestJson<CodeFileSummary[]>(`/code/projects/${encodeURIComponent(projectId)}/files`, { token });
}

export function fetchCodeFileContent(token: string, projectId: string, path: string): Promise<CodeFileContent> {
  return requestJson<CodeFileContent>(
    `/code/projects/${encodeURIComponent(projectId)}/files/content?path=${encodeURIComponent(path)}`,
    { token },
  );
}

/** Creates or updates a file at `path` (PUT is write-through). */
export function writeCodeFile(token: string, projectId: string, path: string, content: string, language?: string): Promise<CodeFileSummary> {
  return requestJson<CodeFileSummary>(
    `/code/projects/${encodeURIComponent(projectId)}/files?path=${encodeURIComponent(path)}`,
    { method: 'PUT', token, body: language !== undefined && language.length > 0 ? { content, language } : { content } },
  );
}

export function deleteCodeFile(token: string, projectId: string, path: string): Promise<{ status: string; path: string }> {
  return requestJson<{ status: string; path: string }>(
    `/code/projects/${encodeURIComponent(projectId)}/files?path=${encodeURIComponent(path)}`,
    { method: 'DELETE', token },
  );
}

export function fetchCodeFileHistory(token: string, projectId: string, path: string): Promise<CodeFileHistory> {
  return requestJson<CodeFileHistory>(
    `/code/projects/${encodeURIComponent(projectId)}/files/history?path=${encodeURIComponent(path)}`,
    { token },
  );
}

/** Deterministic static validation (parse-level; the source is never executed). */
export function runCodeStaticChecks(token: string, projectId: string, path: string): Promise<StaticChecksResult> {
  return requestJson<StaticChecksResult>(`/code/projects/${encodeURIComponent(projectId)}/static-checks`, {
    method: 'POST',
    token,
    body: { path },
  });
}

/** Unified diff preview of the file against a stored revision (or empty). */
export function diffCodeFile(token: string, projectId: string, path: string, baseRevision: number | null): Promise<DiffPreview> {
  return requestJson<DiffPreview>(
    `/code/projects/${encodeURIComponent(projectId)}/files/diff?path=${encodeURIComponent(path)}`,
    { method: 'POST', token, body: { base_revision: baseRevision } },
  );
}

/** Standalone language detection on arbitrary text (bounded). */
export function detectCodeLanguage(token: string, content: string, path: string): Promise<LanguageDetection> {
  return requestJson<LanguageDetection>(`/code/detect-language?path=${encodeURIComponent(path)}`, {
    method: 'POST',
    body: { content },
  });
}

/* ---------- DIRECTIVE 011 Task 6: Lumi Research workspace ---------- */

export function listResearchSessions(token: string): Promise<ResearchSession[]> {
  return requestJson<ResearchSession[]>('/research/sessions', { token });
}

export function createResearchSession(token: string, input: { title: string; topic?: string }): Promise<ResearchSession> {
  return requestJson<ResearchSession>('/research/sessions', { method: 'POST', token, body: input });
}

/** Deterministic discovery over the approved registry; unavailable adapters
 * refuse honestly and are returned in `unavailable_adapters`. */
export function discoverResearchSources(token: string, sessionId: string, query: string, limit: number = 10): Promise<DiscoveryResponse> {
  return requestJson<DiscoveryResponse>(`/research/sessions/${encodeURIComponent(sessionId)}/discover`, {
    method: 'POST',
    token,
    body: { query, limit },
  });
}

export function addResearchSource(token: string, sessionId: string, source: ResearchSourceRecordInput): Promise<{ source_id: string; title: string; credibility_tier: string; credibility_verified: boolean }> {
  return requestJson(`/research/sessions/${encodeURIComponent(sessionId)}/sources`, {
    method: 'POST',
    token,
    body: source,
  });
}

/** The session's collected sources with credibility + freshness metadata. */
export function listResearchSources(token: string, sessionId: string): Promise<{ session_id: string; sources: CollectedResearchSource[] }> {
  return requestJson(`/research/sessions/${encodeURIComponent(sessionId)}/sources`, { token });
}

/** Deterministic evidence comparison with conflict detection. */
export function compareResearchEvidence(token: string, sessionId: string, claims: ResearchClaimInput[]): Promise<EvidenceCompareResult> {
  return requestJson<EvidenceCompareResult>(`/research/sessions/${encodeURIComponent(sessionId)}/evidence/compare`, {
    method: 'POST',
    token,
    body: { claims },
  });
}

/** Assemble a research report (operator text + deterministic inventory). */
export function createResearchReport(token: string, sessionId: string, input: { title: string; sections: ResearchReportSectionInput[] }): Promise<CreateReportResponse> {
  return requestJson<CreateReportResponse>(`/research/sessions/${encodeURIComponent(sessionId)}/reports`, {
    method: 'POST',
    token,
    body: input,
  });
}

/** Deterministic markdown export of an assembled report. */
export function exportResearchReport(token: string, sessionId: string, reportId: string): Promise<ReportExportResponse> {
  return requestJson<ReportExportResponse>(
    `/research/sessions/${encodeURIComponent(sessionId)}/reports/${encodeURIComponent(reportId)}/export?format=markdown`,
    { token },
  );
}
