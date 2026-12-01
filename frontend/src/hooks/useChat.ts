'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import {
  createSession,
  describeError,
  fetchSessionDetail,
  isAbortError,
  isUnauthorizedError,
  openChatStream,
} from '@/lib/api';
import { coerceCitation, coerceCitationList, readSseFrames, safeJsonParse } from '@/lib/sse';
import { deriveTitle, uid } from '@/lib/format';
import type { AttachmentMeta, Citation, Message, SessionSummary, StreamDone } from '@/lib/types';
import type { LoadStatus } from './useSessions';

export interface MessageMeta {
  provider: string | null;
  grounded: boolean;
  replaced: boolean;
}

export interface ChatController {
  sessionId: string | null;
  messages: Message[];
  loadStatus: LoadStatus;
  loadError: string | null;
  streaming: boolean;
  streamText: string;
  streamCitations: Citation[];
  sendError: string | null;
  canRetry: boolean;
  partial: Message | null;
  meta: Record<string, MessageMeta>;
  send: (text: string, attachments?: AttachmentMeta[]) => void;
  retry: () => void;
  stop: () => void;
  reloadSession: () => void;
  /** The most recent capability-routing decision surfaced by the backend
   * (SSE "route" frame) - DIRECTIVE 008 Task 6 honest routing indicator. */
  route: RouteInfo | null;
}

export interface RouteInfo {
  capability: string;
  label: string;
  handler: string;
  available: boolean;
  delegated_to_tool?: boolean;
  tool?: string | null;
  refusal_reason?: string;
  confidence?: number;
}

interface UseChatOptions {
  token: string | null;
  sessionId: string | null;
  onUnauthorized: () => void;
  onSessionCreated: (session: SessionSummary) => void;
  onActivity: () => void;
}

interface ValidatedDone {
  message_id: string;
  content: string;
  citations: Citation[];
  provider: string | null;
  grounded: boolean;
  replaced: boolean;
}

/**
 * Chat state machine for the active conversation.
 *
 * - Loads GET /api/v1/sessions/{id} when the active session changes.
 * - Lazily creates a session (POST /api/v1/sessions) before the first message
 *   of a new conversation.
 * - Streams the answer from POST /api/v1/chat (SSE over POST) token by token,
 *   collecting citation frames and finalizing on the "done" frame. Delta
 *   frames are explicitly PROVISIONAL: a "replaced" frame withdraws them
 *   (the backend withheld an unverified drafted answer) and only the done
 *   frame's content is presented as the final answer.
 * - Failures render as a retryable banner; 401s propagate to onUnauthorized.
 */
export function useChat(options: UseChatOptions): ChatController {
  const { sessionId } = options;

  // Latest-value refs so long-running async code never sees stale options.
  const optionsRef = useRef(options);
  optionsRef.current = options;

  const [messages, setMessages] = useState<Message[]>([]);
  const [loadStatus, setLoadStatus] = useState<LoadStatus>('idle');
  const [loadError, setLoadError] = useState<string | null>(null);
  const [streaming, setStreaming] = useState(false);
  const [streamText, setStreamText] = useState('');
  const [streamCitations, setStreamCitations] = useState<Citation[]>([]);
  const [sendError, setSendError] = useState<string | null>(null);
  const [canRetry, setCanRetry] = useState(false);
  const [partial, setPartial] = useState<Message | null>(null);
  const [meta, setMeta] = useState<Record<string, MessageMeta>>({});
  const [route, setRoute] = useState<RouteInfo | null>(null);

  const streamingRef = useRef(false);
  const abortRef = useRef<AbortController | null>(null);
  const loadedIdRef = useRef<string | null>(null);
  const pendingLoadRef = useRef<string | null>(null);
  const activeStreamSessionRef = useRef<string | null>(null);
  const streamTextRef = useRef('');
  const streamCitationsRef = useRef<Citation[]>([]);
  const failedRef = useRef<{ text: string; keepBubble: boolean } | null>(null);

  const resetEmpty = useCallback((): void => {
    loadedIdRef.current = null;
    setMessages([]);
    setLoadStatus('idle');
    setLoadError(null);
    setPartial(null);
    setSendError(null);
    setCanRetry(false);
    setStreamText('');
    setStreamCitations([]);
    setRoute(null);
    streamTextRef.current = '';
    streamCitationsRef.current = [];
  }, []);

  const loadSession = useCallback(async (id: string): Promise<void> => {
    const token = optionsRef.current.token;
    if (token === null) return;
    setLoadStatus('loading');
    setLoadError(null);
    setPartial(null);
    setSendError(null);
    setCanRetry(false);
    try {
      const detail = await fetchSessionDetail(token, id);
      loadedIdRef.current = id;
      setMessages(detail.messages);
      // DIRECTIVE 005 Task 2: rebuild the per-message verification metadata
      // from the SERVER-PERSISTED state so reloaded conversations keep the
      // grounded/provider lines. Persisted interrupted marker messages
      // render with the unverified-partial treatment, never as validated
      // answers.
      const restoredMeta: Record<string, MessageMeta> = {};
      for (const message of detail.messages) {
        if (message.role !== 'assistant') continue;
        if (message.interrupted === true || message.grounded == null) {
          // Interrupted partials and legacy messages without a verdict stay
          // unmeta'd: the bubble renders without any verified/grounded line.
          continue;
        }
        restoredMeta[message.message_id] = {
          provider: typeof message.provider === 'string' ? message.provider : null,
          grounded: message.grounded === true,
          replaced: false,
        };
      }
      setMeta(restoredMeta);
      setLoadStatus('idle');
    } catch (err) {
      loadedIdRef.current = id;
      setMessages([]);
      if (isUnauthorizedError(err)) {
        optionsRef.current.onUnauthorized();
        return;
      }
      setLoadStatus('error');
      setLoadError(describeError(err));
    }
  }, []);

  // React to the active session changing: load it, or abort an in-flight
  // stream when the user switched away mid-answer.
  useEffect(() => {
    if (streamingRef.current) {
      if (sessionId !== activeStreamSessionRef.current) {
        pendingLoadRef.current = sessionId;
        abortRef.current?.abort();
      }
      return;
    }
    if (sessionId === null) {
      resetEmpty();
      return;
    }
    if (sessionId !== loadedIdRef.current) void loadSession(sessionId);
  }, [sessionId, loadSession, resetEmpty]);

  const runSend = useCallback(
    async (
      text: string,
      runOpts: { suppressUserBubble?: boolean } = {},
      attachments?: AttachmentMeta[],
    ): Promise<void> => {
      const content = text.trim();
      const token = optionsRef.current.token;
      if (content.length === 0 || token === null || streamingRef.current) return;

      setSendError(null);
      setCanRetry(false);
      setPartial(null);
      failedRef.current = null;

      const userMessage: Message = {
        message_id: uid('local-user'),
        role: 'user',
        content,
        citations: [],
        created_at: new Date().toISOString(),
        attachments,
      };
      if (runOpts.suppressUserBubble !== true) {
        setMessages((previous) => [...previous, userMessage]);
      }

      streamingRef.current = true;
      setStreaming(true);
      streamTextRef.current = '';
      streamCitationsRef.current = [];
      setStreamText('');
      setStreamCitations([]);

      const controller = new AbortController();
      abortRef.current = controller;

      let sessionUsedId = optionsRef.current.sessionId;
      let reachedStream = false;
      let done: ValidatedDone | null = null;
      let failureDetail: string | null = null;
      let replacedNotified = false;

      const appendText = (chunk: string): void => {
        streamTextRef.current += chunk;
        setStreamText(streamTextRef.current);
      };
      const pushCitation = (citation: Citation): void => {
        streamCitationsRef.current = [...streamCitationsRef.current, citation];
        setStreamCitations(streamCitationsRef.current);
      };

      try {
        if (sessionUsedId === null) {
          // New conversation: create the session, then tell the workspace.
          const summary = await createSession(token, { title: deriveTitle(content) });
          sessionUsedId = summary.session_id;
          activeStreamSessionRef.current = sessionUsedId;
          optionsRef.current.onSessionCreated(summary);
        } else {
          activeStreamSessionRef.current = sessionUsedId;
        }

        // DIRECTIVE 009 Task 4 / DIRECTIVE 011 Task 6: the REAL document ids
        // ride with the request (the backend resolves them against the
        // tenant's own library and turns the verified text into evidence
        // context). Only documents the library reports as ready are sent:
        // the backend refuses quarantined/pending attachments, and the
        // client-side kinds stay advisory for routing only.
        const attachmentKinds = (attachments ?? []).map((item) => item.kind);
        const attachmentDocumentIds = (attachments ?? [])
          .filter((item) => item.status === 'ready')
          .map((item) => item.document_id);
        const response = await openChatStream(
          token,
          sessionUsedId,
          content,
          controller.signal,
          attachmentKinds,
          attachmentDocumentIds,
        );
        reachedStream = true;

        const contentType = response.headers.get('content-type') ?? '';
        if (contentType.includes('application/json')) {
          // Defensive: some deployments may answer with a JSON body instead of SSE.
          const payload = safeJsonParse<Partial<StreamDone>>(await response.text());
          done = validateDone(payload);
          if (done === null) failureDetail = 'The backend answered with an unexpected format.';
        } else {
          for await (const frame of readSseFrames(response)) {
            if (controller.signal.aborted) break;
            if (frame.event === 'route') {
              // DIRECTIVE 008 Task 6: the honest routing decision for this
              // turn (capability, handler, availability, refusal reason).
              const decision = safeJsonParse<Partial<RouteInfo>>(frame.data);
              if (decision !== null && typeof decision.capability === 'string') {
                setRoute({
                  capability: decision.capability,
                  label: typeof decision.label === 'string' ? decision.label : decision.capability,
                  handler: typeof decision.handler === 'string' ? decision.handler : '',
                  available: decision.available !== false,
                  delegated_to_tool: decision.delegated_to_tool === true,
                  tool: typeof decision.tool === 'string' ? decision.tool : null,
                  refusal_reason:
                    typeof decision.refusal_reason === 'string' ? decision.refusal_reason : undefined,
                  confidence: typeof decision.confidence === 'number' ? decision.confidence : undefined,
                });
              }
            } else if (frame.event === 'delta') {
              const delta = safeJsonParse<{ content: unknown }>(frame.data);
              if (delta !== null && typeof delta.content === 'string') appendText(delta.content);
            } else if (frame.event === 'citation') {
              const citation = coerceCitation(safeJsonParse<unknown>(frame.data));
              if (citation !== null) pushCitation(citation);
            } else if (frame.event === 'done') {
              const payload = safeJsonParse<Partial<StreamDone>>(frame.data);
              done = validateDone(payload);
              if (done === null) failureDetail = 'The completed answer could not be read.';
              break;
            } else if (frame.event === 'replaced') {
              // DIRECTIVE 004-C: the backend withheld the drafted answer.
              // Withdraw the provisional text immediately; only the done
              // frame's server-generated notice may be presented.
              replacedNotified = true;
              streamTextRef.current = '';
              setStreamText('');
              streamCitationsRef.current = [];
              setStreamCitations([]);
            } else if (frame.event === 'error') {
              const payload = safeJsonParse<{ detail: unknown }>(frame.data);
              failureDetail =
                payload !== null && typeof payload.detail === 'string' && payload.detail.length > 0
                  ? payload.detail
                  : 'The backend reported an error while answering.';
              break;
            }
            // Unknown events are ignored per the SSE contract.
          }
        }
      } catch (error) {
        if (isAbortError(error) || controller.signal.aborted) {
          // user pressed Stop, or the active session changed mid-stream
        } else if (isUnauthorizedError(error)) {
          optionsRef.current.onUnauthorized();
        } else {
          failureDetail ??= describeError(error);
        }
      }

      const finishedContent = streamTextRef.current;
      const finishedCitations = streamCitationsRef.current;
      const aborted = controller.signal.aborted;
      const stillViewing = sessionUsedId !== null && sessionUsedId === optionsRef.current.sessionId;

      if (done !== null && stillViewing) {
        const completed = done;
        const assistant: Message = {
          message_id: completed.message_id,
          role: 'assistant',
          content: completed.content,
          citations: completed.citations,
          created_at: new Date().toISOString(),
        };
        setMessages((previous) => [...previous, assistant]);
        setMeta((previous) => ({
          ...previous,
          [completed.message_id]: {
            provider: completed.provider,
            grounded: completed.grounded,
            replaced: completed.replaced || replacedNotified,
          },
        }));
        setStreamText('');
        setStreamCitations([]);
        optionsRef.current.onActivity();
      } else {
        if (aborted) {
          // Keep whatever streamed so far as an interrupted partial answer.
          if (stillViewing && finishedContent.length > 0) {
            setPartial({
              message_id: uid('partial-assistant'),
              role: 'assistant',
              content: finishedContent,
              citations: finishedCitations,
              created_at: new Date().toISOString(),
            });
          }
          if (sessionUsedId !== null) optionsRef.current.onActivity();
        } else {
          if (failureDetail === null) failureDetail = 'The answer stream ended before completion.';
          setSendError(failureDetail);
          setCanRetry(true);
          failedRef.current = {
            text: content,
            keepBubble: reachedStream || runOpts.suppressUserBubble === true,
          };
          if (!reachedStream && runOpts.suppressUserBubble !== true) {
            // the request never reached the backend; drop the optimistic bubble
            setMessages((previous) => previous.filter((item) => item.message_id !== userMessage.message_id));
          }
          if (finishedContent.length > 0 && stillViewing) {
            setPartial({
              message_id: uid('partial-assistant'),
              role: 'assistant',
              content: finishedContent,
              citations: finishedCitations,
              created_at: new Date().toISOString(),
            });
          }
          if (sessionUsedId !== null) optionsRef.current.onActivity();
        }
      }

      // finally-equivalent bookkeeping (kept inline for clarity of the flow)
      streamingRef.current = false;
      abortRef.current = null;
      setStreaming(false);
      const pending = pendingLoadRef.current;
      pendingLoadRef.current = null;
      const current = optionsRef.current.sessionId;
      if (pending !== null && pending === current) {
        void loadSession(pending);
      } else if (current === null) {
        resetEmpty();
      }
    },
    [loadSession, resetEmpty],
  );

  const send = useCallback(
    (text: string, attachments?: AttachmentMeta[]): void => {
      void runSend(text, {}, attachments);
    },
    [runSend],
  );

  const retry = useCallback((): void => {
    const failed = failedRef.current;
    if (failed === null) return;
    void runSend(failed.text, { suppressUserBubble: failed.keepBubble });
  }, [runSend]);

  const stop = useCallback((): void => {
    abortRef.current?.abort();
  }, []);

  const reloadSession = useCallback((): void => {
    const id = optionsRef.current.sessionId;
    if (id === null) return;
    loadedIdRef.current = null;
    void loadSession(id);
  }, [loadSession]);

  return {
    sessionId,
    messages,
    loadStatus,
    loadError,
    streaming,
    streamText,
    streamCitations,
    sendError,
    canRetry,
    partial,
    meta,
    send,
    retry,
    stop,
    reloadSession,
    route,
  };
}

function validateDone(payload: Partial<StreamDone> | null): ValidatedDone | null {
  if (payload === null) return null;
  if (typeof payload.message_id !== 'string' || payload.message_id.length === 0) return null;
  if (typeof payload.content !== 'string') return null;
  return {
    message_id: payload.message_id,
    content: payload.content,
    citations: coerceCitationList(payload.citations),
    provider: typeof payload.provider === 'string' ? payload.provider : null,
    grounded: payload.grounded === true,
    replaced: payload.replaced === true,
  };
}
