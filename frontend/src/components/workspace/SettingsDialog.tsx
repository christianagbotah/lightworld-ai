'use client';

import { useCallback, useEffect, useState } from 'react';
import { Dialog } from '@/components/ui/Dialog';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { Icon } from '@/components/ui/Icon';
import { IconButton } from '@/components/ui/IconButton';
import { useTheme } from '@/components/ThemeProvider';
import { describeError, fetchHealthStatus, fetchReadiness } from '@/lib/api';
import { BACKEND_URL } from '@/lib/config';
import { cn } from '@/lib/cn';
import type { HealthResponse, ReadyResponse } from '@/lib/types';

export interface SettingsDialogProps {
  open: boolean;
  onClose: () => void;
  /** Clears the stored access token and signs out. */
  onClearCredentials: () => void;
}

/** Settings: backend endpoint, theme, system status, local credentials. */
export function SettingsDialog({ open, onClose, onClearCredentials }: SettingsDialogProps) {
  const { theme, setTheme } = useTheme();
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [ready, setReady] = useState<ReadyResponse | null>(null);
  const [diagError, setDiagError] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);

  const runDiagnostics = useCallback(async (): Promise<void> => {
    setChecking(true);
    setDiagError(null);
    const results = await Promise.allSettled([fetchHealthStatus(), fetchReadiness()]);
    const healthResult = results[0];
    const readyResult = results[1];
    setHealth(healthResult.status === 'fulfilled' ? healthResult.value : null);
    setReady(readyResult.status === 'fulfilled' ? readyResult.value : null);
    const failed = results.find((result) => result.status === 'rejected');
    setDiagError(failed !== undefined && failed.status === 'rejected' ? describeError(failed.reason) : null);
    setChecking(false);
  }, []);

  useEffect(() => {
    if (open) void runDiagnostics();
  }, [open, runDiagnostics]);

  const themeButtonClass = (active: boolean): string =>
    cn(
      'inline-flex h-11 items-center justify-center gap-2 rounded-lg border text-sm font-medium transition-colors',
      active ? 'border-brand bg-brand-soft text-brand' : 'border-line text-muted hover:border-line-strong hover:text-ink',
    );

  return (
    <Dialog open={open} onClose={onClose} title="Settings">
      <div className="flex flex-col gap-6">
        <section className="flex flex-col gap-2">
          <h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Backend connection</h3>
          <div>
            <label htmlFor="backend-url" className="sr-only">
              Backend URL
            </label>
            <input
              id="backend-url"
              readOnly
              value={BACKEND_URL}
              className="h-10 w-full rounded-lg border border-line bg-canvas px-3 font-mono text-xs text-muted"
            />
          </div>
          <p className="text-[11px] leading-relaxed text-muted">
            Configured by the NEXT_PUBLIC_BACKEND_URL environment variable. Restart the dev server after changing
            it.
          </p>
        </section>

        <section className="flex flex-col gap-2">
          <h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Appearance</h3>
          <div className="grid grid-cols-2 gap-2">
            <button type="button" aria-pressed={theme === 'light'} onClick={() => setTheme('light')} className={themeButtonClass(theme === 'light')}>
              <Icon name="sun" size="sm" />
              Light
            </button>
            <button type="button" aria-pressed={theme === 'dark'} onClick={() => setTheme('dark')} className={themeButtonClass(theme === 'dark')}>
              <Icon name="moon" size="sm" />
              Dark
            </button>
          </div>
          <p className="text-[11px] text-muted">Saved to localStorage on this device (lightworld_theme).</p>
        </section>

        <section className="flex flex-col gap-2">
          <h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">System status</h3>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <Badge tone={health?.status === 'ok' ? 'green' : 'red'}>
              health: {health !== null ? health.status : 'unreachable'}
            </Badge>
            <Badge tone={ready?.status === 'ok' ? 'green' : 'red'}>
              ready: {ready !== null ? ready.status : 'unreachable'}
            </Badge>
            <IconButton label="Re-run backend checks" icon="refresh" size="sm" onClick={() => void runDiagnostics()} />
            {checking && <span className="text-[11px] text-muted">checking…</span>}
          </div>
          {diagError !== null && <p className="text-[11px] text-danger">{diagError}</p>}
          {ready !== null && (
            <details className="rounded-lg border border-line bg-canvas p-2">
              <summary className="cursor-pointer text-[11px] text-muted">Readiness checks (raw)</summary>
              <pre className="mt-2 overflow-x-auto font-mono text-[10px] leading-relaxed text-muted">
                {JSON.stringify(ready.checks ?? {}, null, 2)}
              </pre>
            </details>
          )}
        </section>

        <section className="flex flex-col gap-2 border-t border-line pt-4">
          <h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Local data</h3>
          <p className="text-[11px] leading-relaxed text-muted">
            This browser stores your access token (lightworld_token) and theme choice. Clearing credentials removes
            the token and signs you out; no conversation data is stored locally.
          </p>
          <div>
            <Button variant="danger" onClick={onClearCredentials}>
              <Icon name="logout" />
              Clear local credentials and sign out
            </Button>
          </div>
        </section>
      </div>
    </Dialog>
  );
}
