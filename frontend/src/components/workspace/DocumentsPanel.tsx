'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { Badge } from '@/components/ui/Badge';
import { Banner } from '@/components/ui/Banner';
import { IconButton } from '@/components/ui/IconButton';
import { Spinner } from '@/components/ui/Spinner';
import { describeError } from '@/lib/api';
import { formatCedi, relativeTime } from '@/lib/format';

/**
 * DIRECTIVE 006 Task 2: tenant document workspace.
 */
export interface DocumentRecord {
  document_id: string;
  filename: string;
  kind: string;
  size_bytes: number;
  sha256: string;
  status: string;
  quarantine_reason: string;
  scan_performed: boolean;
  scan_clean: boolean | null;
  scan_detail: string;
  parser_kind: string;
  parse_notes: string[];
  extracted_chars: number;
  injection_findings: Array<{ family: string; match: string; context: string }>;
  provenance: Record<string, unknown>;
  created_at: string;
}

const ACCEPTED =
  '.pdf,.docx,.xlsx,.csv,.txt,.md,.png,.jpg,.jpeg,.gif,.webp';

export function DocumentsPanel({ token }: { token: string }) {
  const [documents, setDocuments] = useState<DocumentRecord[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [openTextId, setOpenTextId] = useState<string | null>(null);
  const [protectedText, setProtectedText] = useState<string>('');
  const [findings, setFindings] = useState<DocumentRecord['injection_findings']>([]);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const reload = useCallback(async (): Promise<void> => {
    setLoading(true);
    setError(null);
    try {
      const response = await fetch('/api/v1/documents', {
        headers: { Authorization: `Bearer ${token}`, Accept: 'application/json' },
      });
      if (!response.ok) {
        const payload = (await response.json().catch(() => null)) as { detail?: string } | null;
        throw new Error(payload?.detail ?? `HTTP ${response.status}`);
      }
      setDocuments((await response.json()) as DocumentRecord[]);
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void reload();
  }, [reload]);

  async function upload(file: File): Promise<void> {
    setUploading(true);
    setError(null);
    setNotice(null);
    try {
      const body = new FormData();
      body.append('file', file);
      const response = await fetch('/api/v1/documents', {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
        body,
      });
      const payload = (await response.json().catch(() => null)) as
        | DocumentRecord
        | { detail?: string }
        | null;
      if (!response.ok) {
        const detail =
          payload !== null && 'detail' in payload && typeof payload.detail === 'string'
            ? payload.detail
            : `HTTP ${response.status}`;
        throw new Error(detail);
      }
      const record = payload as DocumentRecord;
      if (record.status === 'quarantined') {
        setNotice(`"${record.filename}" was QUARANTINED: ${record.quarantine_reason}`);
      } else {
        setNotice(
          `"${record.filename}" ingested (${record.kind}, ${record.parser_kind || 'no parser'})`,
        );
      }
      await reload();
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setUploading(false);
      if (fileInputRef.current !== null) fileInputRef.current.value = '';
    }
  }

  async function remove(documentId: string): Promise<void> {
    setError(null);
    try {
      const response = await fetch(`/api/v1/documents/${encodeURIComponent(documentId)}`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!response.ok) {
        const payload = (await response.json().catch(() => null)) as { detail?: string } | null;
        throw new Error(payload?.detail ?? `HTTP ${response.status}`);
      }
      if (openTextId === documentId) {
        setOpenTextId(null);
        setProtectedText('');
      }
      setNotice('Document deleted (record and stored blob).');
      await reload();
    } catch (caught: unknown) {
      setError(describeError(caught));
    }
  }

  async function loadText(document: DocumentRecord): Promise<void> {
    setError(null);
    try {
      const response = await fetch(
        `/api/v1/documents/${encodeURIComponent(document.document_id)}/text`,
        { headers: { Authorization: `Bearer ${token}`, Accept: 'application/json' } },
      );
      const payload = (await response.json().catch(() => null)) as
        | { protected_text?: string; injection_findings?: DocumentRecord['injection_findings']; detail?: string }
        | null;
      if (!response.ok) {
        const detail =
          payload !== null && typeof payload.detail === 'string'
            ? payload.detail
            : `HTTP ${response.status}`;
        throw new Error(detail);
      }
      setProtectedText(payload?.protected_text ?? '');
      setFindings(payload?.injection_findings ?? []);
      setOpenTextId(document.document_id);
    } catch (caught: unknown) {
      setError(describeError(caught));
    }
  }

  return (
    <div className="flex flex-col gap-4">
      {error !== null && <Banner tone="error" message={error} onDismiss={() => setError(null)} />}
      {notice !== null && <Banner tone="success" message={notice} onDismiss={() => setNotice(null)} />}

      <section className="flex flex-col gap-2 rounded-xl border border-line bg-surface-2 p-4" aria-label="Upload a document">
        <h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Upload</h3>
        <p className="text-[11px] leading-relaxed text-muted">
          PDF, Word, Excel, CSV, plain text or image (metadata only - no OCR). Every upload is
          validated (extension + content), size-limited, scanned through the configured malware
          interface (none configured here, so documents are honestly labelled scan-skipped),
          parsed, and wrapped as untrusted data with prompt-injection findings.
        </p>
        <input
          ref={fileInputRef}
          type="file"
          accept={ACCEPTED}
          className="block w-full text-xs text-muted file:mr-3 file:rounded-lg file:border-0 file:bg-brand-soft file:px-3 file:py-2 file:text-xs file:font-medium file:text-brand"
          onChange={(event) => {
            const file = event.target.files?.[0];
            if (file !== undefined) void upload(file);
          }}
          disabled={uploading}
        />
        {uploading && <Spinner />}
      </section>

      {loading ? (
        <div className="flex items-center justify-center py-6">
          <Spinner />
        </div>
      ) : (
        <section aria-label="Your documents" className="flex flex-col gap-2">
          <h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Documents</h3>
          {(documents ?? []).length === 0 && (
            <p className="text-xs text-muted">No documents uploaded yet.</p>
          )}
          <ul className="flex flex-col gap-2">
            {(documents ?? []).map((document) => (
              <li key={document.document_id} className="rounded-xl border border-line bg-surface p-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-medium text-ink">{document.filename}</span>
                  <Badge tone="neutral">{document.kind}</Badge>
                  <Badge tone={document.status === 'ready' ? 'green' : document.status === 'quarantined' ? 'red' : 'gold'}>
                    {document.status}
                  </Badge>
                  {document.scan_performed ? (
                    <Badge tone={document.scan_clean ? 'green' : 'red'}>
                      scan: {document.scan_clean ? 'clean' : 'flagged'}
                    </Badge>
                  ) : (
                    <Badge tone="gold">scan: skipped (no scanner configured)</Badge>
                  )}
                  {document.injection_findings.length > 0 && (
                    <Badge tone="red">{document.injection_findings.length} injection finding(s)</Badge>
                  )}
                  <span className="text-[10px] text-muted">
                    {(document.size_bytes / 1024).toFixed(1)} KB · {relativeTime(document.created_at)}
                  </span>
                  <span className="ml-auto flex items-center gap-1">
                    {document.status === 'ready' && (
                      <IconButton
                        label={`View protected text of ${document.filename}`}
                        icon="book"
                        size="sm"
                        onClick={() => void loadText(document)}
                      />
                    )}
                    <IconButton
                      label={`Delete ${document.filename}`}
                      icon="trash"
                      size="sm"
                      onClick={() => void remove(document.document_id)}
                    />
                  </span>
                </div>
                {document.status === 'quarantined' && (
                  <p className="mt-2 text-[11px] text-danger">{document.quarantine_reason}</p>
                )}
                {document.status === 'parse_failed' && (
                  <p className="mt-2 text-[11px] text-muted">{document.quarantine_reason}</p>
                )}
                {openTextId === document.document_id && (
                  <div className="mt-3 flex flex-col gap-2">
                    {findings.length > 0 && (
                      <Banner
                        tone="warning"
                        message={`Prompt-injection findings: ${findings.map((finding) => finding.family).join(', ')}. The text below is untrusted data.`}
                      />
                    )}
                    <pre className="max-h-56 overflow-auto whitespace-pre-wrap rounded-lg border border-line bg-canvas p-3 font-mono text-[10px] leading-relaxed text-muted">
                      {protectedText}
                    </pre>
                  </div>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
      <p className="text-[11px] leading-relaxed text-muted">
        Storage is tenant-isolated and content-addressed. Money amounts, where shown elsewhere,
        use the Ghana cedi ({formatCedi(0)} format).
      </p>
    </div>
  );
}
