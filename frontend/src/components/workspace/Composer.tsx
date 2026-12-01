'use client';

import { useEffect, useRef, useState } from 'react';
import type { KeyboardEvent as ReactKeyboardEvent } from 'react';
import { Button } from '@/components/ui/Button';
import { Icon } from '@/components/ui/Icon';
import { uploadDocument, listDocuments, describeError } from '@/lib/api';
import type { AttachmentMeta, DocumentRecord } from '@/lib/types';
import type { ChatController } from '@/hooks/useChat';

export interface ComposerProps {
  chat: ChatController;
}

interface PendingAttachment {
  filename: string;
  kind: string;
  state: 'uploading' | 'ready' | 'failed';
  /** Library picks are already-ingested documents; they are attached by id
   * and are never re-uploaded. */
  fromLibrary?: boolean;
  document?: AttachmentMeta;
  error?: string;
}

const ACCEPTED = '.pdf,.docx,.xlsx,.csv,.txt,.md,.png,.jpg,.jpeg,.gif,.webp';

function kindOf(filename: string): string {
  const dot = filename.lastIndexOf('.');
  return dot === -1 ? 'file' : filename.slice(dot + 1).toLowerCase();
}

/** Message composer: Enter sends, Shift+Enter adds a newline, Stop aborts a stream.
 * DIRECTIVE 008 Task 6: in-chat file attachments upload through the REAL
 * document pipeline (scan, quarantine, provenance).
 * DIRECTIVE 011 Task 6: documents already in the tenant library can be
 * attached directly by id - the chat request carries the REAL
 * attachment_document_ids, and the backend turns the documents' verified
 * text into the turn's evidence context. */
export function Composer({ chat }: ComposerProps) {
  const [draft, setDraft] = useState('');
  const [attachments, setAttachments] = useState<PendingAttachment[]>([]);
  const [attachmentError, setAttachmentError] = useState<string | null>(null);
  const [libraryOpen, setLibraryOpen] = useState(false);
  const [library, setLibrary] = useState<DocumentRecord[] | null>(null);
  const [libraryLoading, setLibraryLoading] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const canSend = draft.trim().length > 0 && !chat.streaming;

  // Auto-grow the textarea up to a cap.
  useEffect(() => {
    const element = textareaRef.current;
    if (element === null) return;
    element.style.height = 'auto';
    element.style.height = `${Math.min(element.scrollHeight, 176)}px`;
  }, [draft]);

  async function handleFiles(files: FileList | null): Promise<void> {
    if (files === null || files.length === 0) return;
    setAttachmentError(null);
    for (const file of Array.from(files)) {
      const kind = kindOf(file.name);
      const placeholder: PendingAttachment = { filename: file.name, kind, state: 'uploading' };
      setAttachments((previous) => [...previous, placeholder]);
      try {
        const document = await uploadDocumentWithToken(file);
        setAttachments((previous) =>
          previous.map((item) =>
            item === placeholder
              ? {
                  ...item,
                  state: 'ready',
                  document: {
                    document_id: document.document_id,
                    filename: document.filename,
                    kind: document.kind.length > 0 ? document.kind : kind,
                    status: document.status,
                  },
                }
              : item,
          ),
        );
      } catch (error) {
        setAttachments((previous) =>
          previous.map((item) =>
            item === placeholder
              ? { ...item, state: 'failed', error: describeError(error) }
              : item,
          ),
        );
        setAttachmentError(describeError(error));
      }
    }
  }

  async function openLibrary(): Promise<void> {
    const next = !libraryOpen;
    setLibraryOpen(next);
    if (!next) return;
    const token = uploadTokenRef.current;
    if (token === null || token.length === 0) {
      setAttachmentError('Sign in to attach documents from your library.');
      return;
    }
    setLibraryLoading(true);
    try {
      setLibrary(await listDocuments(token));
    } catch (error) {
      setAttachmentError(describeError(error));
    } finally {
      setLibraryLoading(false);
    }
  }

  function toggleLibraryDocument(document: DocumentRecord): void {
    setAttachmentError(null);
    setAttachments((previous) => {
      const existing = previous.find(
        (item) => item.fromLibrary === true && item.document?.document_id === document.document_id,
      );
      if (existing !== undefined) {
        return previous.filter((item) => item !== existing);
      }
      return [
        ...previous,
        {
          filename: document.filename,
          kind: document.kind,
          state: 'ready',
          fromLibrary: true,
          document: {
            document_id: document.document_id,
            filename: document.filename,
            kind: document.kind,
            status: document.status,
          },
        },
      ];
    });
  }

  function isLibraryPicked(documentId: string): boolean {
    return attachments.some(
      (item) => item.fromLibrary === true && item.document?.document_id === documentId,
    );
  }

  // The upload needs the auth token, which the ChatController does not
  // expose; the module-level hook injected by the workspace provides it.
  function uploadDocumentWithToken(file: File): ReturnType<typeof uploadDocument> {
    const token = uploadTokenRef.current;
    if (token === null || token.length === 0) {
      return Promise.reject(new Error('Sign in to attach files.'));
    }
    return uploadDocument(token, file);
  }

  function submit(): void {
    if (!canSend) return;
    const ready = attachments
      .filter((item): item is PendingAttachment & { document: AttachmentMeta } =>
        item.state === 'ready' && item.document !== undefined,
      )
      .map((item) => item.document);
    const text = draft;
    setDraft('');
    setAttachments([]);
    setAttachmentError(null);
    chat.send(text, ready.length > 0 ? ready : undefined);
  }

  function handleKeyDown(event: ReactKeyboardEvent<HTMLTextAreaElement>): void {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  }

  function removeAttachment(target: PendingAttachment): void {
    setAttachments((previous) => previous.filter((item) => item !== target));
  }

  return (
    <form
      className="shrink-0 border-t border-line bg-surface px-4 py-3"
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      <div className="mx-auto w-full max-w-3xl">
        {(attachments.length > 0 || attachmentError !== null) && (
          <ul data-testid="attachment-chips" className="mb-2 flex flex-wrap gap-2">
            {attachments.map((item) => (
              <li
                key={`${item.filename}-${item.state}-${item.document?.document_id ?? 'new'}`}
                className='contents'
              >
                <span
                  data-testid="attachment-chip"
                  className="inline-flex max-w-full items-center gap-1.5 rounded-lg border border-line bg-canvas px-2 py-1 text-[11px] text-ink"
                >
                  <Icon name={item.kind === 'xlsx' || item.kind === 'csv' ? 'grid' : 'file'} size="sm" />
                  <span className="max-w-56 truncate" title={item.filename}>
                    {item.filename}
                  </span>
                  {item.state === 'uploading' && (
                    <span className="text-muted" aria-label="Uploading attachment">
                      uploading…
                    </span>
                  )}
                  {item.state === 'ready' && item.document !== undefined && (
                    <span
                      className={
                        item.document.status === 'quarantined' ? 'text-gold' : 'text-brand'
                      }
                      title={`document library status: ${item.document.status}${
                        item.fromLibrary === true ? ' (attached from library)' : ''
                      }`}
                    >
                      {item.fromLibrary === true
                        ? 'from library'
                        : item.document.status === 'quarantined'
                          ? 'quarantined'
                          : 'in library'}
                    </span>
                  )}
                  {item.state === 'failed' && <span className="text-danger">failed</span>}
                  <button
                    type="button"
                    aria-label={`Remove attachment ${item.filename}`}
                    onClick={() => removeAttachment(item)}
                    className="ml-0.5 rounded p-0.5 text-muted transition-colors hover:text-danger"
                  >
                    <Icon name="close" size="sm" />
                  </button>
                </span>
              </li>
            ))}
            {attachmentError !== null && (
              <li>
                <p data-testid="attachment-error" className="text-[11px] text-danger">
                  {attachmentError}
                </p>
              </li>
            )}
          </ul>
        )}

        {libraryOpen && (
          <div
            data-testid="library-picker"
            className="mb-2 flex max-h-48 flex-col gap-1.5 overflow-y-auto rounded-xl border border-line bg-canvas p-2"
            aria-label="Your document library"
          >
            <p className="px-1 text-[10px] font-semibold uppercase tracking-wider text-muted">
              Attach from your document library
            </p>
            {libraryLoading && <p className="px-1 text-[11px] text-muted">Loading your documents…</p>}
            {(library ?? []).length === 0 && !libraryLoading && (
              <p className="px-1 text-[11px] text-muted">No documents in your library yet.</p>
            )}
            <ul className="flex flex-col gap-1">
              {(library ?? []).map((document) => {
                const pickable = document.status === 'ready';
                const picked = isLibraryPicked(document.document_id);
                return (
                  <li key={document.document_id}>
                    <button
                      type="button"
                      data-testid="library-document"
                      disabled={!pickable}
                      aria-pressed={picked}
                      aria-label={`Attach ${document.filename} from library`}
                      onClick={() => toggleLibraryDocument(document)}
                      className={
                        picked
                          ? 'flex w-full items-center gap-2 rounded-lg border border-brand bg-brand-soft px-2 py-1.5 text-left text-[11px] text-ink'
                          : 'flex w-full items-center gap-2 rounded-lg border border-line px-2 py-1.5 text-left text-[11px] text-ink transition-colors hover:border-line-strong disabled:opacity-50'
                      }
                    >
                      <Icon name="file" size="sm" />
                      <span className="min-w-0 flex-1 truncate">{document.filename}</span>
                      <span className="shrink-0 text-[10px] text-muted">
                        {pickable ? document.kind : `not ready (${document.status})`}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
            <p className="px-1 text-[10px] leading-relaxed text-muted">
              Attached documents ride with the message as real document ids; the backend resolves them
              against your tenant and includes their verified text as evidence context.
            </p>
          </div>
        )}

        <div className="flex w-full items-end gap-2">
          <label htmlFor="composer-input" className="sr-only">
            Message
          </label>
          <input
            ref={fileInputRef}
            id="composer-attachment-input"
            type="file"
            accept={ACCEPTED}
            multiple
            className="hidden"
            onChange={(event) => {
              void handleFiles(event.target.files);
              event.target.value = '';
            }}
          />
          <button
            type="button"
            aria-label="Attach files to this message"
            data-testid="attach-button"
            onClick={() => fileInputRef.current?.click()}
            disabled={chat.streaming}
            className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-line bg-canvas text-muted transition-colors hover:text-ink disabled:opacity-50"
          >
            <Icon name="file" />
          </button>
          <button
            type="button"
            aria-label="Attach a document from your library"
            data-testid="library-button"
            aria-expanded={libraryOpen}
            onClick={() => void openLibrary()}
            disabled={chat.streaming}
            className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-line bg-canvas text-muted transition-colors hover:text-ink disabled:opacity-50"
          >
            <Icon name="database" />
          </button>
          <textarea
            id="composer-input"
            ref={textareaRef}
            rows={1}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Ask a grounded question about Ghana"
            aria-describedby="composer-hint"
            className="max-h-44 min-h-11 flex-1 resize-none rounded-xl border border-line bg-canvas px-3.5 py-2.5 text-sm leading-relaxed text-ink placeholder:text-muted"
          />
          {chat.streaming ? (
            <Button variant="secondary" onClick={chat.stop}>
              <Icon name="stop" />
              Stop
            </Button>
          ) : (
            <Button type="submit" variant="primary" disabled={!canSend}>
              <Icon name="send" />
              Send
            </Button>
          )}
        </div>
        <p id="composer-hint" className="mt-1.5 text-[11px] text-muted">
          Enter to send. Shift+Enter adds a new line. Answers stream in with citations. Attachments
          upload through the real document pipeline; attached documents (fresh uploads or picks from
          your library) are resolved by the backend against your tenant and their verified text is
          included as evidence context for the turn.
        </p>
      </div>
    </form>
  );
}

/* The auth token is provided per-render by the Workspace through a module
 * ref set from <ComposerTokenBridge/>; kept simple and typed. */
const uploadTokenRef: { current: string | null } = { current: null };

export function setComposerUploadToken(token: string | null): void {
  uploadTokenRef.current = token;
}
