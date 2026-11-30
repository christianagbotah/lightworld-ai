'use client';

import type { AttachmentMeta, Citation, Message } from '@/lib/types';
import { cn } from '@/lib/cn';
import { BrandMark } from '@/components/BrandMark';
import { Icon } from '@/components/ui/Icon';
import { Markdown } from './Markdown';
import { CitationCard, CitationChips } from './Citations';

export interface MessageMeta {
  provider: string | null;
  grounded: boolean;
  replaced?: boolean;
}

export interface MessageBubbleProps {
  message: Message;
  meta?: MessageMeta;
  interrupted?: boolean;
  onCitationFocus: (sourceId: string) => void;
}

/** One message row: user bubble on the right, assistant bubble on the left with citations. */
export function MessageBubble({ message, meta, interrupted = false, onCitationFocus }: MessageBubbleProps) {
  if (message.role === 'user') {
    return (
      <article className="flex justify-end" aria-label="Your message">
        <div className="max-w-[85%] rounded-2xl rounded-br-md bg-brand px-4 py-2.5 sm:max-w-[75%]">
          {message.attachments !== undefined && message.attachments.length > 0 && (
            <ul data-testid="message-attachments" className="mb-1.5 flex flex-wrap gap-1.5">
              {message.attachments.map((attachment: AttachmentMeta) => (
                <li key={attachment.document_id}>
                  <span
                    data-testid="message-attachment"
                    className="inline-flex items-center gap-1 rounded-md border border-brand-ink/20 bg-brand-ink/10 px-1.5 py-0.5 text-[11px] text-brand-ink"
                    title={`Document library: ${attachment.status}`}
                  >
                    <Icon name="file" size="sm" />
                    <span className="max-w-40 truncate">{attachment.filename}</span>
                  </span>
                </li>
              ))}
            </ul>
          )}
          <div className="break-words text-sm text-brand-ink">
            <Markdown content={message.content} />
          </div>
        </div>
      </article>
    );
  }

  return (
    <article className="flex gap-3" aria-label="Assistant message">
      <span className="mt-1 flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-line bg-surface">
        <BrandMark className="h-5 w-5" />
      </span>
      <div className="min-w-0 max-w-[85%] flex-1 sm:max-w-[75%]">
        <div className="rounded-2xl rounded-tl-md border border-line bg-surface px-4 py-2.5">
          {interrupted && (
            <p
              className="mb-2 inline-flex items-center gap-1 rounded-md border border-gold/40 bg-gold/10 px-2 py-0.5 text-[11px] font-medium text-gold"
              data-testid="unverified-partial-badge"
            >
              <Icon name="alert" size="sm" />
              Unverified partial answer — never validated
            </p>
          )}
          <div className="break-words text-sm leading-relaxed text-ink">
            <Markdown content={message.content} />
          </div>
          {meta !== undefined && (
            <p className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 border-t border-line pt-2 text-[11px] text-muted">
              {meta.provider !== null && <span className="font-mono">{meta.provider}</span>}
              <span className={cn('inline-flex items-center gap-1', meta.grounded ? 'text-brand' : 'text-gold')}>
                <Icon name={meta.grounded ? 'check' : 'alert'} size="sm" />
                {meta.grounded ? 'grounded in sources' : 'not grounded'}
              </span>
              {meta.replaced === true && (
                <span className="inline-flex items-center gap-1 text-gold">
                  <Icon name="alert" size="sm" />
                  drafted answer withheld by integrity gate
                </span>
              )}
            </p>
          )}
          {interrupted && (
            <p className="mt-2 border-t border-line pt-2 text-[11px] italic text-muted">
              Response stopped before completion. This partial draft is unvalidated and must not be treated as verified information.
            </p>
          )}
        </div>
        {/* DIRECTIVE 005 Task 2: interrupted partial answers never show their
            streamed citations - unvalidated citation chips must not be
            presented as validated sources. */}
        {!interrupted && <CitationChips citations={message.citations} onCitationFocus={onCitationFocus} />}
        {!interrupted && message.citations.length > 0 && (
          <ul className="mt-2 flex flex-col gap-2">
            {message.citations.map((citation) => (
              <CitationCard
                key={`${citation.index}-${citation.source_id}-${citation.url}`}
                citation={citation}
                onCitationFocus={onCitationFocus}
              />
            ))}
          </ul>
        )}
      </div>
    </article>
  );
}

export interface StreamingBubbleProps {
  text: string;
  citations: Citation[];
  onCitationFocus: (sourceId: string) => void;
}

/** Assistant answer while it is still streaming (aria-live region). */
export function StreamingBubble({ text, citations, onCitationFocus }: StreamingBubbleProps) {
  return (
    <article className="flex gap-3" aria-label="Assistant response in progress (unverified draft)">
      <span className="mt-1 flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-line bg-surface">
        <BrandMark className="h-5 w-5" />
      </span>
      <div className="min-w-0 max-w-[85%] flex-1 sm:max-w-[75%]">
        <div className="rounded-2xl rounded-tl-md border border-line bg-surface px-4 py-2.5">
          {/* DIRECTIVE 005 Task 2: provisional streamed answers are VISIBLY
              identified as unverified drafts, not only flagged in the wire
              protocol. The badge stays until the validated done frame lands. */}
          <p
            className="mb-2 inline-flex items-center gap-1 rounded-md border border-gold/40 bg-gold/10 px-2 py-0.5 text-[11px] font-medium text-gold"
            data-testid="unverified-draft-badge"
          >
            <Icon name="alert" size="sm" />
            Unverified draft — pending validation
          </p>
          {/* The streaming text is announced incrementally to screen readers. */}
          <div aria-live="polite" className="min-h-6 break-words text-sm leading-relaxed text-ink">
            {text.length > 0 ? (
              <Markdown content={text} />
            ) : (
              <span className="inline-flex items-center gap-1 py-1" aria-hidden="true">
                <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-muted" />
                <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-muted [animation-delay:150ms]" />
                <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-muted [animation-delay:300ms]" />
              </span>
            )}
          </div>
          <CitationChips citations={citations} onCitationFocus={onCitationFocus} />
        </div>
      </div>
    </article>
  );
}
