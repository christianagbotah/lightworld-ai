'use client';

import type { Citation } from '@/lib/types';
import { Badge } from '@/components/ui/Badge';
import { Icon } from '@/components/ui/Icon';

export interface CitationInteraction {
  onCitationFocus: (sourceId: string) => void;
}

/** Numbered [1] [2] chips rendered after an answer; clicking focuses the source panel. */
export function CitationChips({ citations, onCitationFocus }: CitationInteraction & { citations: Citation[] }) {
  if (citations.length === 0) return null;
  return (
    <div className="mt-2 flex flex-wrap items-center gap-1.5">
      <span className="text-[10px] font-semibold uppercase tracking-wider text-muted">Citations</span>
      {citations.map((citation) => (
        <button
          key={`${citation.index}-${citation.source_id}`}
          type="button"
          onClick={() => onCitationFocus(citation.source_id)}
          aria-label={`Open citation ${citation.index}: ${citation.title}`}
          className="rounded-full border border-line bg-surface px-2 py-0.5 font-mono text-[11px] text-gold transition-colors hover:border-gold"
        >
          [{citation.index}]
        </button>
      ))}
    </div>
  );
}

/** Full citation card under an assistant message. */
export function CitationCard({
  citation,
  onCitationFocus,
}: CitationInteraction & { citation: Citation }) {
  const scorePercent = Number.isFinite(citation.score) ? `${Math.round(citation.score * 100)}%` : null;
  return (
    <li className="rounded-xl border border-line bg-surface p-3">
      <div className="flex items-start justify-between gap-2">
        <button
          type="button"
          onClick={() => onCitationFocus(citation.source_id)}
          className="min-w-0 text-left text-xs font-medium leading-snug text-ink transition-colors hover:text-brand"
        >
          <span className="font-mono text-gold">[{citation.index}]</span> {citation.title}
        </button>
        <a
          href={citation.url}
          target="_blank"
          rel="noopener noreferrer"
          aria-label={`Open source: ${citation.title}`}
          className="shrink-0 rounded p-1 text-muted transition-colors hover:text-brand"
        >
          <Icon name="external" size="sm" />
        </a>
      </div>
      {citation.excerpt.length > 0 && (
        <details className="mt-2">
          <summary className="cursor-pointer text-[11px] text-muted transition-colors hover:text-ink">
            Show excerpt
          </summary>
          <p className="mt-1 whitespace-pre-wrap break-words text-[11px] leading-relaxed text-muted">
            {citation.excerpt}
          </p>
        </details>
      )}
      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        {citation.synthetic && (
          <Badge tone="gold" dot>
            Synthetic fixture
          </Badge>
        )}
        {scorePercent !== null && <Badge tone="neutral">{scorePercent} match</Badge>}
      </div>
      <p className="mt-1.5 font-mono text-[10px] text-muted">license: {citation.license_reference}</p>
    </li>
  );
}
