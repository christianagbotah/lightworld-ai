'use client';

import { useEffect, useRef } from 'react';
import { Badge } from '@/components/ui/Badge';
import { ErrorState } from '@/components/ui/ErrorState';
import { Icon } from '@/components/ui/Icon';
import { IconButton } from '@/components/ui/IconButton';
import { ListSkeleton } from '@/components/ui/Skeleton';
import { useBodyScrollLock } from '@/hooks/useBodyScrollLock';
import { useDrawerFocus } from '@/hooks/useDrawerFocus';
import type { SourcesController } from '@/hooks/useSources';
import { cn } from '@/lib/cn';
import { cssEscape, formatDate } from '@/lib/format';
import type { Source } from '@/lib/types';

export interface SourcesPanelProps {
  /** Overlay open state below xl (bottom sheet on mobile, right drawer from sm). */
  overlayOpen: boolean;
  /** Static right column visibility on xl and up. */
  columnVisible: boolean;
  desktop: boolean;
  onCloseOverlay: () => void;
  sources: SourcesController;
  highlightId: string | null;
}

/**
 * Approved-source registry panel. Below xl it is an overlay (bottom sheet on
 * phones, right drawer on small tablets); on xl it is a static column. Source
 * entries flagged synthetic carry a visible SYNTHETIC FIXTURE badge.
 */
export function SourcesPanel({
  overlayOpen,
  columnVisible,
  desktop,
  onCloseOverlay,
  sources,
  highlightId,
}: SourcesPanelProps) {
  const closeRef = useDrawerFocus<HTMLButtonElement>(overlayOpen, !desktop);
  const listRef = useRef<HTMLDivElement>(null);
  useBodyScrollLock(overlayOpen && !desktop);

  // When a citation is clicked, scroll the matching source into view.
  useEffect(() => {
    if (highlightId === null || listRef.current === null) return;
    const selector = `[data-source-id="${cssEscape(highlightId)}"]`;
    const element = listRef.current.querySelector<HTMLElement>(selector);
    element?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }, [highlightId]);

  const anySynthetic = sources.sources.some((source) => source.synthetic);

  return (
    <aside
      aria-label="Approved sources panel"
      inert={!desktop && !overlayOpen}
      className={cn(
        'flex flex-col border-line bg-surface',
        'fixed inset-x-0 bottom-0 z-40 max-h-[80dvh] rounded-t-2xl border-t shadow-2xl',
        'sm:inset-y-0 sm:right-0 sm:left-auto sm:w-[26rem] sm:max-h-none sm:rounded-none sm:border-t-0 sm:border-l',
        'transition-transform duration-200 ease-out',
        'xl:static xl:w-[22rem] xl:rounded-none xl:border-t-0 xl:border-l xl:shadow-none',
        overlayOpen ? 'translate-y-0 sm:translate-x-0' : 'translate-y-full sm:translate-y-0 sm:translate-x-full',
        'xl:translate-y-0 xl:translate-x-0',
        columnVisible ? 'xl:flex' : 'xl:hidden',
      )}
    >
      <header className="flex shrink-0 items-center gap-2 border-b border-line px-4 py-3">
        <h2 className="min-w-0 flex-1 truncate text-sm font-semibold text-ink">
          Sources
          {sources.sources.length > 0 && (
            <span className="ml-1.5 text-xs font-normal text-muted">({sources.sources.length})</span>
          )}
        </h2>
        <IconButton label="Refresh sources" icon="refresh" onClick={() => void sources.reload()} />
        {!desktop && <IconButton label="Close sources panel" icon="close" onClick={onCloseOverlay} buttonRef={closeRef} />}
      </header>

      <div ref={listRef} className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-3 py-3">
        {sources.status === 'loading' && <ListSkeleton rows={3} />}
        {sources.status === 'error' && (
          <ErrorState
            compact
            title="Could not load sources"
            detail={sources.error}
            onRetry={() => void sources.reload()}
            retryLabel="Reload sources"
          />
        )}
        {sources.status === 'idle' && sources.sources.length === 0 && (
          <p className="px-1 py-2 text-xs leading-relaxed text-muted">No sources are published yet.</p>
        )}
        {sources.sources.map((source) => (
          <SourceCard key={source.source_id} source={source} highlighted={highlightId === source.source_id} />
        ))}
        {anySynthetic && (
          <p className="mt-auto border-t border-line pt-3 text-[11px] leading-relaxed text-muted">
            Entries marked Synthetic fixture are placeholder fixtures for development. They are not yet verified
            Ghanaian data.
          </p>
        )}
      </div>
    </aside>
  );
}

function SourceCard({ source, highlighted }: { source: Source; highlighted: boolean }) {
  return (
    <article
      data-source-id={source.source_id}
      className={cn(
        'rounded-xl border p-3 transition-shadow',
        highlighted ? 'border-gold shadow-md ring-1 ring-gold' : 'border-line',
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <h3 className="min-w-0 text-sm font-medium leading-snug text-ink">{source.title}</h3>
        <a
          href={source.url}
          target="_blank"
          rel="noopener noreferrer"
          aria-label={`Open source: ${source.title}`}
          className="shrink-0 rounded p-1 text-muted transition-colors hover:text-brand"
        >
          <Icon name="external" size="sm" />
        </a>
      </div>
      <p className="mt-0.5 text-xs text-muted">{source.publisher}</p>
      <div className="mt-2 flex flex-wrap gap-1.5">
        {source.synthetic && (
          <Badge tone="gold" dot>
            Synthetic fixture
          </Badge>
        )}
        {source.approved_uses.map((use) => (
          <Badge key={use} tone="neutral">
            {use}
          </Badge>
        ))}
      </div>
      <dl className="mt-2 flex flex-col gap-0.5 text-[11px] text-muted">
        <div className="flex gap-1">
          <dt className="shrink-0">License</dt>
          <dd className="truncate font-mono">{source.license_reference}</dd>
        </div>
        <div className="flex gap-1">
          <dt className="shrink-0">Version</dt>
          <dd className="truncate">
            <span className="font-mono">{source.content_version}</span> · refreshed {formatDate(source.refreshed_at)}
          </dd>
        </div>
      </dl>
    </article>
  );
}
