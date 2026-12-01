'use client';

import { useCallback, useEffect, useState } from 'react';
import { Badge } from '@/components/ui/Badge';
import { Banner } from '@/components/ui/Banner';
import { Button } from '@/components/ui/Button';
import { Spinner } from '@/components/ui/Spinner';
import { describeError, listWorkspaces } from '@/lib/api';
import type { WorkspaceDescriptor, WorkspaceAvailability } from '@/lib/types';

export interface WorkspacesPanelProps {
  token: string;
  /** Opens the corresponding surface for an available workspace. */
  onOpenWorkspace: (workspaceId: string) => void;
}

function tone(availability: WorkspaceAvailability): 'green' | 'gold' | 'red' {
  if (availability === 'available') return 'green';
  if (availability === 'partial') return 'gold';
  return 'red';
}

/**
 * DIRECTIVE 006 Task 3: the Lumi workspace registry with HONEST
 * availability. Unimplemented workspaces are visibly labelled unavailable
 * with the concrete reason - they are never simulated as working services.
 */
export function WorkspacesPanel({ token, onOpenWorkspace }: WorkspacesPanelProps) {
  const [workspaces, setWorkspaces] = useState<WorkspaceDescriptor[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<WorkspaceDescriptor | null>(null);

  const reload = useCallback(async (): Promise<void> => {
    setLoading(true);
    setError(null);
    try {
      setWorkspaces(await listWorkspaces(token));
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void reload();
  }, [reload]);

  if (loading) {
    return (
      <div className="flex items-center justify-center py-6">
        <Spinner />
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      {error !== null && <Banner tone="error" message={error} onDismiss={() => void reload()} />}
      <Banner
        tone="info"
        message="Availability labels are computed from the live backend state. Anything not implemented is shown as unavailable - Lightworld never simulates an AI service."
      />
      <ul className="grid gap-2 sm:grid-cols-2" aria-label="Lumi workspaces">
        {(workspaces ?? []).map((workspace) => (
          <li key={workspace.id}>
            <button
              type="button"
              onClick={() => setSelected(workspace)}
              className="flex h-full w-full flex-col gap-1.5 rounded-xl border border-line bg-surface p-3 text-left transition-colors hover:border-line-strong"
            >
              <span className="flex items-center justify-between gap-2">
                <span className="text-sm font-semibold text-ink">{workspace.name}</span>
                <Badge tone={tone(workspace.availability)}>{workspace.availability}</Badge>
              </span>
              <span className="text-[11px] leading-relaxed text-muted">{workspace.tagline}</span>
            </button>
          </li>
        ))}
      </ul>

      {selected !== null && (
        <section className="flex flex-col gap-2 rounded-xl border border-line bg-surface-2 p-4" aria-live="polite">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-sm font-semibold text-ink">{selected.name}</h3>
            <Badge tone={tone(selected.availability)}>{selected.availability}</Badge>
          </div>
          <p className="text-xs leading-relaxed text-muted">{selected.availability_label}</p>
          {selected.availability === 'available' && (
            <div>
              <Button size="sm" variant="primary" onClick={() => onOpenWorkspace(selected.id)}>
                Open {selected.name}
              </Button>
            </div>
          )}
          {selected.availability === 'partial' && (
            <div>
              <Button size="sm" variant="primary" onClick={() => onOpenWorkspace(selected.id)}>
                Open {selected.name}
              </Button>
              <p className="mt-1.5 text-[11px] leading-relaxed text-muted">
                The interactive workspace opens for the implemented capabilities. The
                model-dependent parts remain honestly unavailable with their reasons shown inside.
              </p>
            </div>
          )}
          {selected.availability === 'unavailable' && (
            <p className="text-[11px] italic leading-relaxed text-muted">
              This workspace is unavailable. It is labelled honestly instead of being
              simulated as a working AI service.
            </p>
          )}
        </section>
      )}
    </div>
  );
}
