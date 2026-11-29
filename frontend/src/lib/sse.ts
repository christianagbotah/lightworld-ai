/**
 * Manual SSE parsing for the chat endpoint.
 *
 * POST /api/v1/chat answers with HTTP 200 and `text/event-stream`, so the
 * browser EventSource API cannot be used (it is GET-only). This module reads
 * the response ReadableStream by hand, buffers chunks, splits frames on blank
 * lines, and yields `{event, data}` frames to the consumer.
 *
 * Frame shape produced by the backend:
 *   event: delta\n     data: {"content":"...", "provisional":true}
 *   event: citation\ndata: { ...Citation }
 *   event: replaced\ndata: {"code":"unverified_answer_withheld", ...}
 *   event: done\n     data: { message_id, content, citations, provider, grounded, replaced }
 *   event: error\n    data: {"detail":"..."}
 *
 * DIRECTIVE 004-C: delta frames are explicitly provisional; a "replaced"
 * frame withdraws them when the backend's integrity gate withholds the
 * drafted answer, and only the done frame's content is final.
 */
import type { Citation } from './types';

export interface SseFrame {
  event: string;
  data: string;
}

const FRAME_BOUNDARY = /\r\n\r\n|\n\n|\r\r/;

export async function* readSseFrames(response: Response): AsyncGenerator<SseFrame, void, void> {
  if (response.body === null) {
    throw new Error('The chat response has no body to stream.');
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let match = FRAME_BOUNDARY.exec(buffer);
      while (match !== null) {
        const raw = buffer.slice(0, match.index);
        buffer = buffer.slice(match.index + match[0].length);
        const frame = parseFrame(raw);
        if (frame !== null) yield frame;
        match = FRAME_BOUNDARY.exec(buffer);
      }
    }
    buffer += decoder.decode();
    if (buffer.trim().length > 0) {
      const frame = parseFrame(buffer);
      if (frame !== null) yield frame;
    }
  } finally {
    try {
      await reader.cancel();
    } catch {
      /* the stream may already be closed */
    }
    reader.releaseLock();
  }
}

/** Parses one raw SSE frame (the text between two blank-line boundaries). */
function parseFrame(raw: string): SseFrame | null {
  let event = 'message';
  const dataLines: string[] = [];
  for (const line of raw.split(/\r\n|\r|\n/)) {
    if (line.length === 0 || line.startsWith(':')) continue; // separator / comment
    const colon = line.indexOf(':');
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? '' : line.slice(colon + 1);
    if (value.startsWith(' ')) value = value.slice(1);
    if (field === 'event') {
      event = value.trim();
    } else if (field === 'data') {
      dataLines.push(value);
    }
    // "id" and "retry" fields are not used by this backend and are ignored.
  }
  if (dataLines.length === 0) return null;
  return { event, data: dataLines.join('\n') };
}

/** JSON.parse that never throws; returns null on malformed payloads. */
export function safeJsonParse<T>(text: string): T | null {
  try {
    return JSON.parse(text) as T;
  } catch {
    return null;
  }
}

/** Runtime validation for a citation frame / done.citations entry (never crash on bad payloads). */
export function coerceCitation(value: unknown): Citation | null {
  if (typeof value !== 'object' || value === null) return null;
  const record = value as Record<string, unknown>;
  const { index, source_id, title, url, license_reference, synthetic, excerpt, score } = record;
  if (typeof index !== 'number') return null;
  if (typeof source_id !== 'string' || source_id.length === 0) return null;
  if (typeof title !== 'string') return null;
  if (typeof url !== 'string') return null;
  if (typeof license_reference !== 'string') return null;
  if (typeof synthetic !== 'boolean') return null;
  if (typeof excerpt !== 'string') return null;
  if (typeof score !== 'number') return null;
  return { index, source_id, title, url, license_reference, synthetic, excerpt, score };
}

export function coerceCitationList(value: unknown): Citation[] {
  if (!Array.isArray(value)) return [];
  const citations: Citation[] = [];
  for (const entry of value) {
    const citation = coerceCitation(entry);
    if (citation !== null) citations.push(citation);
  }
  return citations;
}
