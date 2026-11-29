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
}

/** SSE frame payload: event "done". */
export interface StreamDone {
  message_id: string;
  content: string;
  citations: Citation[];
  provider: string;
  grounded: boolean;
}

/** SSE frame payload: event "error". */
export interface StreamErrorPayload {
  detail: string;
}
