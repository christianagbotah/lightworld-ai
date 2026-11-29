'use client';

import { useCallback, useEffect, useState } from 'react';
import { describeError, isUnauthorizedError, listSources } from '@/lib/api';
import type { Source } from '@/lib/types';
import type { LoadStatus } from './useSessions';

export interface SourcesController {
  sources: Source[];
  status: LoadStatus;
  error: string | null;
  reload: () => Promise<void>;
}

/** Approved-source registry: GET /api/v1/sources (the right-hand panel). */
export function useSources(token: string | null, onUnauthorized: () => void): SourcesController {
  const [sources, setSources] = useState<Source[]>([]);
  const [status, setStatus] = useState<LoadStatus>('idle');
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async (): Promise<void> => {
    if (token === null) {
      setSources([]);
      setStatus('idle');
      setError(null);
      return;
    }
    setStatus('loading');
    try {
      const list = await listSources(token);
      setSources(list);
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

  return { sources, status, error, reload };
}
