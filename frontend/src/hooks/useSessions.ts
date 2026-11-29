'use client';

import { useCallback, useEffect, useState } from 'react';
import { deleteSession, describeError, isUnauthorizedError, listSessions } from '@/lib/api';
import type { SessionSummary } from '@/lib/types';

export type LoadStatus = 'idle' | 'loading' | 'error';

export interface SessionsController {
  sessions: SessionSummary[];
  status: LoadStatus;
  error: string | null;
  mutationError: string | null;
  reload: () => Promise<void>;
  upsert: (session: SessionSummary) => void;
  remove: (sessionId: string) => void;
  clearMutationError: () => void;
}

function byUpdatedDesc(a: SessionSummary, b: SessionSummary): number {
  const timeA = Date.parse(a.updated_at);
  const timeB = Date.parse(b.updated_at);
  const safeA = Number.isNaN(timeA) ? 0 : timeA;
  const safeB = Number.isNaN(timeB) ? 0 : timeB;
  return safeB - safeA;
}

/** Conversation history list: GET /api/v1/sessions, plus create/delete mutations. */
export function useSessions(token: string | null, onUnauthorized: () => void): SessionsController {
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [status, setStatus] = useState<LoadStatus>('idle');
  const [error, setError] = useState<string | null>(null);
  const [mutationError, setMutationError] = useState<string | null>(null);

  const reload = useCallback(async (): Promise<void> => {
    if (token === null) {
      setSessions([]);
      setStatus('idle');
      setError(null);
      return;
    }
    setStatus('loading');
    try {
      const list = await listSessions(token);
      setSessions([...list].sort(byUpdatedDesc));
      setStatus('idle');
      setError(null);
    } catch (err) {
      if (isUnauthorizedError(err)) {
        onUnauthorized();
        return;
      }
      setStatus('error');
      setError(describeError(err));
    }
  }, [token, onUnauthorized]);

  useEffect(() => {
    void reload();
  }, [reload]);

  const upsert = useCallback((session: SessionSummary): void => {
    setSessions((previous) => {
      const rest = previous.filter((item) => item.session_id !== session.session_id);
      return [session, ...rest].sort(byUpdatedDesc);
    });
  }, []);

  const remove = useCallback(
    (sessionId: string): void => {
      if (token === null) return;
      void (async () => {
        try {
          await deleteSession(token, sessionId);
          setSessions((previous) => previous.filter((item) => item.session_id !== sessionId));
          setMutationError(null);
        } catch (err) {
          if (isUnauthorizedError(err)) {
            onUnauthorized();
            return;
          }
          setMutationError(describeError(err));
        }
      })();
    },
    [token, onUnauthorized],
  );

  const clearMutationError = useCallback((): void => {
    setMutationError(null);
  }, []);

  return { sessions, status, error, mutationError, reload, upsert, remove, clearMutationError };
}
