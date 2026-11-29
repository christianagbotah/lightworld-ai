'use client';

import { useCallback, useEffect, useState } from 'react';
import { fetchHealthStatus } from '@/lib/api';

export type HealthStatus = 'checking' | 'online' | 'offline';

export interface HealthController {
  status: HealthStatus;
  recheck: () => void;
}

const RECHECK_INTERVAL_MS = 45_000;

/** Small sidebar indicator backed by GET /api/v1/health. */
export function useHealth(): HealthController {
  const [status, setStatus] = useState<HealthStatus>('checking');

  const check = useCallback((): void => {
    setStatus((current) => (current === 'online' ? 'online' : 'checking'));
    void fetchHealthStatus()
      .then((health) => {
        setStatus(health.status === 'ok' ? 'online' : 'offline');
      })
      .catch(() => {
        setStatus('offline');
      });
  }, []);

  useEffect(() => {
    check();
    const intervalId = window.setInterval(check, RECHECK_INTERVAL_MS);
    return () => window.clearInterval(intervalId);
  }, [check]);

  return { status, recheck: check };
}
