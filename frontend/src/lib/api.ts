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
  HealthResponse,
  LoginResponse,
  ReadyResponse,
  RegisterInput,
  RegisterResponse,
  SessionDetail,
  SessionSummary,
  Source,
  User,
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
  method?: 'GET' | 'POST' | 'DELETE';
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
      body: JSON.stringify({ session_id: sessionId, message }),
      signal,
    });
  } catch (error) {
    if (isAbortError(error)) throw error;
    throw new NetworkError(BACKEND_URL);
  }
  if (!response.ok) throw await toApiError(response);
  return response;
}
