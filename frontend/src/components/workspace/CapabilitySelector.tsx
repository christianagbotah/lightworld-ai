'use client';

import { useEffect, useRef, useState } from 'react';
import { Icon } from '@/components/ui/Icon';
import { Spinner } from '@/components/ui/Spinner';
import { fetchCapabilitySurface } from '@/lib/api';
import { describeError } from '@/lib/api';
import { cn } from '@/lib/cn';
import type { CapabilitySurface, ModelEntry } from '@/lib/types';
import type { RouteInfo } from '@/hooks/useChat';

export interface CapabilitySelectorProps {
  token: string | null;
  route: RouteInfo | null;
}

const CAPABILITY_ORDER = [
  'general-conversation',
  'mathematical-reasoning',
  'code-generation',
  'document-analysis',
  'evidence-research',
  'ghanaian-translation',
  'structured-data-analysis',
] as const;

/**
 * DIRECTIVE 008 Task 6: capability + model surface in the chat header.
 *
 * Honest contract: the platform router classifies every message
 * deterministically (the live decision for the last turn is shown as the
 * routing chip); the selector surfaces the SEVEN capabilities with their
 * real availability - unavailable capabilities show their refusal reason,
 * nothing is simulated as available. The model panel lists REGISTERED
 * models with their qualification status: the two hosted baselines FAILED
 * qualification (2/24 and 5/24) and no model is approved for production
 * serving - the honest serving note says exactly that.
 */
/**
 * Handlers that exist as genuine backend endpoints but are not yet
 * reachable from the chat flow (DIRECTIVE 011 Task 7: explicit
 * unavailability instead of green-dot over-promising).
 */
const API_ONLY_HANDLERS = new Set([
  'documents-intelligence',
  'documents-spreadsheet',
]);

export function CapabilitySelector({ token, route }: CapabilitySelectorProps) {
  const [open, setOpen] = useState(false);
  const [surface, setSurface] = useState<CapabilitySurface | null>(null);
  const [status, setStatus] = useState<'idle' | 'loading' | 'error'>('idle');
  const [error, setError] = useState<string | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open || token === null || surface !== null || status === 'loading') return;
    setStatus('loading');
    setError(null);
    fetchCapabilitySurface(token)
      .then((payload) => {
        setSurface(payload);
        setStatus('idle');
      })
      .catch((caught: unknown) => {
        setError(describeError(caught));
        setStatus('error');
      });
  }, [open, token, surface, status]);

  // Close on outside click.
  useEffect(() => {
    if (!open) return;
    function onPointerDown(event: PointerEvent): void {
      if (containerRef.current === null) return;
      if (!containerRef.current.contains(event.target as Node)) setOpen(false);
    }
    document.addEventListener('pointerdown', onPointerDown);
    return () => document.removeEventListener('pointerdown', onPointerDown);
  }, [open]);

  // Keyboard: Escape closes.
  useEffect(() => {
    if (!open) return;
    function onKeyDown(event: KeyboardEvent): void {
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      event.preventDefault();
      event.stopPropagation();
      setOpen(false);
    }
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [open]);

  const liveLabel =
    route === null
      ? 'Auto routing'
      : route.delegated_to_tool === true && route.tool !== null
        ? `${route.label} · ${route.tool}`
        : route.label;

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        data-testid="capability-selector-button"
        aria-expanded={open}
        aria-haspopup="true"
        aria-label="Capability and model information"
        onClick={() => setOpen((previous) => !previous)}
        className={cn(
          'inline-flex items-center gap-1.5 rounded-lg border border-line bg-surface px-2 py-1 text-[11px] font-medium text-ink transition-colors hover:bg-surface-2',
          route !== null && route.available ? 'text-brand' : route !== null ? 'text-gold' : 'text-muted',
        )}
      >
        <Icon name="grid" size="sm" />
        <span className="max-w-32 truncate" title={route?.handler ?? 'The router classifies every message automatically'}>
          {liveLabel}
        </span>
      </button>

      {open && (
        <div
          role="dialog"
          aria-label="Capability and model information"
          data-testid="capability-panel"
          className="absolute right-0 top-9 z-50 w-[19rem] rounded-xl border border-line bg-surface p-3 shadow-lg"
        >
          <p className="text-[10px] font-semibold uppercase tracking-wider text-muted">Platform capabilities</p>
          {status === 'loading' && (
            <p className="flex items-center gap-2 py-2 text-xs text-muted">
              <Spinner className="h-3 w-3" />
              Loading the honest capability matrix…
            </p>
          )}
          {status === 'error' && (
            <p data-testid="capability-error" className="py-2 text-xs text-danger">
              {error}
            </p>
          )}
          {surface !== null && (
            <ul className="mt-1 flex flex-col gap-1">
              {CAPABILITY_ORDER.map((capabilityId) => {
                const entry = surface.capabilities[capabilityId];
                if (entry === undefined) return null;
                return (
                  <li key={capabilityId} className="flex items-start gap-2 rounded-lg px-1 py-1">
                    <span
                      aria-hidden="true"
                      className={cn(
                        'mt-1 h-1.5 w-1.5 shrink-0 rounded-full',
                        entry.available ? 'bg-brand' : 'bg-gold',
                      )}
                    />
                    <div className="min-w-0 flex-1">
                      <p className="text-xs font-medium text-ink">{entry.label}</p>
                      <p className="text-[10px] text-muted">
                        {entry.available
                          ? API_ONLY_HANDLERS.has(entry.handler)
                            ? `handler: ${entry.handler} (API only — not yet reachable from chat)`
                            : `handler: ${entry.handler}`
                          : entry.refusal_reason ?? 'unavailable'}
                      </p>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
          {surface !== null && (
            <div className="mt-2 border-t border-line pt-2">
              <p className="text-[10px] font-semibold uppercase tracking-wider text-muted">Registered models</p>
              <ul className="mt-1 flex flex-col gap-1">
                {surface.models.length === 0 && (
                  <li className="text-[10px] text-muted">No models registered yet.</li>
                )}
                {surface.models.map((model: ModelEntry) => (
                  <li key={model.model_id} className="text-[10px] leading-relaxed">
                    <span className="font-medium text-ink">{model.name}</span>
                    <span className="text-muted"> · {model.status}</span>
                    {model.qualification.length > 0 && (
                      <span className="text-gold" title={model.qualification}>
                        {' '}
                        · qualification FAILED
                      </span>
                    )}
                  </li>
                ))}
              </ul>
              <p className="mt-2 text-[10px] leading-relaxed text-muted">{surface.serving.note}</p>
            </div>
          )}
          <p className="mt-2 border-t border-line pt-2 text-[10px] leading-relaxed text-muted">
            Routing is deterministic and automatic: the router classifies every message; this panel
            never switches a model on its own.
          </p>
          {route !== null && (
            <p className="mt-1 text-[10px] leading-relaxed text-muted">
              Last turn: {route.label} → {route.handler}
              {route.refusal_reason !== undefined && route.refusal_reason.length > 0
                ? ` (${route.refusal_reason})`
                : ''}
            </p>
          )}
        </div>
      )}
      {route !== null && route.available === false && open === false && (
        <span className="sr-only">
          The last request was refused: {route.refusal_reason ?? 'capability unavailable'}
        </span>
      )}
      {/* Screen-reader summary of availability for a11y. */}
      <span className="sr-only" aria-live="polite">
        {route === null ? '' : `Routed to ${route.label} via ${route.handler}.`}
      </span>
    </div>
  );
}
