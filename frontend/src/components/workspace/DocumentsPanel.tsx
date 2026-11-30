'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { Badge } from '@/components/ui/Badge';
import { Banner } from '@/components/ui/Banner';
import { IconButton } from '@/components/ui/IconButton';
import { Spinner } from '@/components/ui/Spinner';
import { Button } from '@/components/ui/Button';
import {
  ApiError,
  askDocument,
  compareDocuments,
  describeError,
  fetchDocumentSpreadsheet,
  fetchDocumentStructured,
  listDocuments,
  summarizeDocument,
} from '@/lib/api';
import { API_ROOT } from '@/lib/config';
import type {
  DocumentCompareResponse,
  DocumentQaResponse,
  DocumentRecord,
  DocumentSpreadsheetResponse,
  DocumentStructuredResponse,
  DocumentSummaryResponse,
} from '@/lib/types';
import { relativeTime } from '@/lib/format';

/**
 * DIRECTIVE 006 Task 2: tenant document workspace.
 * DIRECTIVE 011 Task 6: per-document deterministic analysis surfaces
 * (extractive summary, structured extraction, spreadsheet calculations,
 * document comparison) plus document QA that renders the backend's honest
 * `model_qa.available` verdict instead of pretending a provider exists.
 */
export interface DocumentsPanelProps {
  token: string;
}

type AnalysisKind = 'summary' | 'structured' | 'spreadsheet' | 'compare' | 'question';

type AnalysisResult =
  | { kind: 'summary'; data: DocumentSummaryResponse }
  | { kind: 'structured'; data: DocumentStructuredResponse }
  | { kind: 'spreadsheet'; data: DocumentSpreadsheetResponse }
  | { kind: 'compare'; data: DocumentCompareResponse }
  | { kind: 'question'; data: DocumentQaResponse };

const ACCEPTED =
  '.pdf,.docx,.xlsx,.csv,.txt,.md,.png,.jpg,.jpeg,.gif,.webp';

export function DocumentsPanel({ token }: DocumentsPanelProps) {
  const [documents, setDocuments] = useState<DocumentRecord[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [openTextId, setOpenTextId] = useState<string | null>(null);
  const [protectedText, setProtectedText] = useState<string>('');
  const [findings, setFindings] = useState<DocumentRecord['injection_findings']>([]);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Per-document analysis state (one active analysis at a time).
  const [analysisDocId, setAnalysisDocId] = useState<string | null>(null);
  const [analysisKind, setAnalysisKind] = useState<AnalysisKind | null>(null);
  const [analysisLoading, setAnalysisLoading] = useState(false);
  const [analysis, setAnalysis] = useState<{ documentId: string; result: AnalysisResult } | null>(null);
  const [analysisUnavailable, setAnalysisUnavailable] = useState<{ documentId: string; reason: string } | null>(null);
  const [compareTarget, setCompareTarget] = useState('');
  const [question, setQuestion] = useState('');

  const reload = useCallback(async (): Promise<void> => {
    setLoading(true);
    setError(null);
    try {
      setDocuments(await listDocuments(token));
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
      const response = await fetch(`${API_ROOT}/documents`, {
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
      const response = await fetch(`${API_ROOT}/documents/${encodeURIComponent(documentId)}`, {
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
      if (analysisDocId === documentId) clearAnalysis();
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
        `${API_ROOT}/documents/${encodeURIComponent(document.document_id)}/text`,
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

  function clearAnalysis(): void {
    setAnalysisDocId(null);
    setAnalysisKind(null);
    setAnalysis(null);
    setAnalysisUnavailable(null);
    setAnalysisLoading(false);
    setCompareTarget('');
    setQuestion('');
  }

  function openAnalysisForm(document: DocumentRecord, kind: 'compare' | 'question'): void {
    setAnalysisDocId(document.document_id);
    setAnalysisKind(kind);
    setAnalysis(null);
    setAnalysisUnavailable(null);
    setCompareTarget('');
    setQuestion('');
  }

  async function runAnalysis(
    document: DocumentRecord,
    kind: AnalysisKind,
    otherId?: string,
    questionText?: string,
  ): Promise<void> {
    setAnalysisDocId(document.document_id);
    setAnalysisKind(kind);
    setAnalysis(null);
    setAnalysisUnavailable(null);
    setAnalysisLoading(true);
    setError(null);
    try {
      let result: AnalysisResult;
      if (kind === 'summary') {
        result = { kind: 'summary', data: await summarizeDocument(token, document.document_id) };
      } else if (kind === 'structured') {
        result = { kind: 'structured', data: await fetchDocumentStructured(token, document.document_id) };
      } else if (kind === 'spreadsheet') {
        result = { kind: 'spreadsheet', data: await fetchDocumentSpreadsheet(token, document.document_id) };
      } else if (kind === 'compare') {
        if (otherId === undefined || otherId.length === 0) {
          setError('Choose a second document to compare against.');
          return;
        }
        result = { kind: 'compare', data: await compareDocuments(token, document.document_id, otherId) };
      } else {
        if (questionText === undefined || questionText.trim().length === 0) {
          setError('Type a question about this document first.');
          return;
        }
        result = { kind: 'question', data: await askDocument(token, document.document_id, questionText.trim()) };
      }
      setAnalysis({ documentId: document.document_id, result });
    } catch (caught: unknown) {
      if (caught instanceof ApiError && caught.status === 409) {
        // Honest capability refusal from the backend (for example:
        // structured extraction on a non-tabular document, spreadsheet
        // analysis on a non-xlsx kind, or no extractable text). The
        // reason is rendered verbatim - never simulated.
        setAnalysisUnavailable({ documentId: document.document_id, reason: caught.detail });
      } else {
        setError(describeError(caught));
      }
    } finally {
      setAnalysisLoading(false);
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
          id="documents-upload-input"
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

                {document.status === 'ready' && (
                  <div className="mt-2 flex flex-wrap gap-1.5" aria-label={`Analysis actions for ${document.filename}`}>
                    <Button size="sm" data-testid="doc-summary" onClick={() => void runAnalysis(document, 'summary')}>
                      Summary
                    </Button>
                    <Button size="sm" onClick={() => void runAnalysis(document, 'structured')}>
                      Structured
                    </Button>
                    <Button size="sm" onClick={() => void runAnalysis(document, 'spreadsheet')}>
                      Spreadsheet
                    </Button>
                    <Button size="sm" onClick={() => openAnalysisForm(document, 'compare')}>
                      Compare…
                    </Button>
                    <Button size="sm" onClick={() => openAnalysisForm(document, 'question')}>
                      Ask…
                    </Button>
                  </div>
                )}

                {analysisDocId === document.document_id && (
                  <div
                    data-testid="doc-analysis-panel"
                    className="mt-3 flex flex-col gap-2 rounded-lg border border-line bg-canvas p-3"
                    aria-live="polite"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-[10px] font-semibold uppercase tracking-wider text-muted">
                        Analysis: {analysisKind ?? 'idle'}
                      </span>
                      {analysisLoading && <Spinner />}
                      <Button size="sm" variant="ghost" className="ml-auto" onClick={clearAnalysis}>
                        Close
                      </Button>
                    </div>

                    {analysisKind === 'compare' && (
                      <div className="flex flex-col gap-1.5">
                        <label htmlFor="compare-target" className="text-xs font-medium text-ink">
                          Compare against
                        </label>
                        <select
                          id="compare-target"
                          value={compareTarget}
                          onChange={(event) => setCompareTarget(event.target.value)}
                          className="h-11 rounded-lg border border-line bg-surface px-3 text-sm text-ink"
                        >
                          <option value="">Choose a second document…</option>
                          {(documents ?? [])
                            .filter(
                              (other) =>
                                other.document_id !== document.document_id && other.status === 'ready',
                            )
                            .map((other) => (
                              <option key={other.document_id} value={other.document_id}>
                                {other.filename} ({other.kind})
                              </option>
                            ))}
                        </select>
                        <Button
                          size="sm"
                          disabled={compareTarget.length === 0}
                          onClick={() => void runAnalysis(document, 'compare', compareTarget)}
                        >
                          Run comparison
                        </Button>
                      </div>
                    )}

                    {analysisKind === 'question' && (
                      <div className="flex flex-col gap-1.5">
                        <label htmlFor="doc-question" className="text-xs font-medium text-ink">
                          Question about this document
                        </label>
                        <input
                          id="doc-question"
                          value={question}
                          onChange={(event) => setQuestion(event.target.value)}
                          placeholder="What does this document say about cocoa?"
                          className="h-11 rounded-lg border border-line bg-surface px-3 text-sm text-ink placeholder:text-muted"
                        />
                        <Button
                          size="sm"
                          disabled={question.trim().length === 0}
                          onClick={() => void runAnalysis(document, 'question', undefined, question)}
                        >
                          Ask the document
                        </Button>
                        <p className="text-[11px] leading-relaxed text-muted">
                          Model-powered QA is rendered only when the backend reports a wired provider;
                          otherwise the deterministic keyword lookup is shown with the honest reason.
                        </p>
                      </div>
                    )}

                    {analysisLoading && analysisKind !== 'compare' && analysisKind !== 'question' && (
                      <p className="text-[11px] text-muted">Computing…</p>
                    )}

                    {analysisUnavailable !== null && analysisUnavailable.documentId === document.document_id && (
                      <Banner
                        tone="warning"
                        message={`Not available for this document: ${analysisUnavailable.reason}`}
                      />
                    )}

                    {analysis !== null && analysis.documentId === document.document_id && (
                      <div data-testid="doc-analysis-result" className="flex flex-col gap-2">
                        <AnalysisView result={analysis.result} />
                      </div>
                    )}
                  </div>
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
        Storage is tenant-isolated and content-addressed. Analysis results are read-only, carry their
        deterministic method label and never present model output as anything it is not.
      </p>
    </div>
  );
}

function AnalysisView({ result }: { result: AnalysisResult }) {
  if (result.kind === 'summary') {
    const { data } = result;
    return (
      <div className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs font-semibold text-ink">Extractive summary</span>
          {data.computed ? <Badge tone="green">computed</Badge> : <Badge tone="gold">not computed</Badge>}
          <span className="font-mono text-[10px] text-muted">{data.method}</span>
        </div>
        <ul className="flex flex-col gap-1">
          {data.summary.map((sentence, index) => (
            <li key={index} className="text-xs leading-relaxed text-ink">
              {sentence}
            </li>
          ))}
        </ul>
        <p className="text-[11px] leading-relaxed text-muted">{data.note}</p>
      </div>
    );
  }

  if (result.kind === 'structured') {
    const { data } = result;
    return (
      <div className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs font-semibold text-ink">Structured extraction</span>
          <Badge tone="neutral">{data.kind}</Badge>
          <span className="font-mono text-[10px] text-muted">{data.method}</span>
        </div>
        {data.headers !== undefined && (
          <p className="text-[11px] text-muted">
            {data.row_count} row(s) · {data.headers.length} column(s){data.truncated === true ? ' · capped' : ''}
          </p>
        )}
        {data.columns !== undefined && <ColumnList columns={data.columns} />}
        {data.sheets !== undefined && (
          <div className="flex flex-col gap-2">
            {Object.entries(data.sheets).map(([sheetName, sheet]) => (
              <div key={sheetName} className="flex flex-col gap-1">
                <p className="text-xs font-medium text-ink">
                  {sheetName}: {sheet.row_count} row(s) · {sheet.headers.length} column(s)
                  {sheet.truncated ? ' · capped' : ''}
                </p>
                <ColumnList columns={sheet.columns} />
              </div>
            ))}
          </div>
        )}
        <p className="text-[11px] leading-relaxed text-muted">{data.note}</p>
      </div>
    );
  }

  if (result.kind === 'spreadsheet') {
    const { data } = result;
    return (
      <div className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs font-semibold text-ink">Spreadsheet calculations</span>
          <Badge tone="neutral">{data.kind}</Badge>
          <span className="font-mono text-[10px] text-muted">{data.method}</span>
        </div>
        {Object.entries(data.sheets).map(([sheetName, sheet]) => (
          <div key={sheetName} className="flex flex-col gap-1 rounded-lg border border-line bg-surface p-2">
            <p className="text-xs font-medium text-ink">{sheetName}</p>
            <p className="text-[11px] text-muted">
              {sheet.scanned_cells} scanned cell(s) · numeric: count {sheet.numeric_stats.count}
              {sheet.numeric_stats.sum !== undefined ? `, sum ${sheet.numeric_stats.sum}` : ''}
              {sheet.numeric_stats.mean !== undefined ? `, mean ${sheet.numeric_stats.mean}` : ''} ·{' '}
              {sheet.formula_count_reported} formula(s){sheet.formulas_without_cached_value > 0 ? `, ${sheet.formulas_without_cached_value} without cached value` : ''}
              {sheet.capped ? ' · rows capped' : ''}
            </p>
            {sheet.formulas.length > 0 && (
              <ul className="flex max-h-24 flex-col gap-0.5 overflow-y-auto">
                {sheet.formulas.map((formula) => (
                  <li key={formula.cell} className="font-mono text-[10px] text-muted">
                    {formula.formula} = {String(formula.cached_value ?? '(no cached value)')}
                  </li>
                ))}
              </ul>
            )}
          </div>
        ))}
        <p className="text-[11px] leading-relaxed text-muted">{data.note}</p>
      </div>
    );
  }

  if (result.kind === 'compare') {
    const { data } = result;
    return (
      <div className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs font-semibold text-ink">Comparison</span>
          {data.same_kind ? <Badge tone="green">same kind</Badge> : <Badge tone="gold">different kinds</Badge>}
          <span className="font-mono text-[10px] text-muted">{data.method}</span>
        </div>
        <p className="text-[11px] text-muted">
          {data.documents.a.filename} vs {data.documents.b.filename} · size delta {data.size_delta_bytes} bytes ·
          extracted chars {data.extracted_chars.a}/{data.extracted_chars.b}
        </p>
        <p className="text-[11px] text-muted">
          Word overlap (Jaccard): {data.word_overlap.jaccard} · shared content terms: {data.word_overlap.shared_terms}
        </p>
        {data.word_overlap.only_in_a.length > 0 && (
          <p className="text-[11px] text-muted">Only in {data.documents.a.filename}: {data.word_overlap.only_in_a.join(', ')}</p>
        )}
        {data.word_overlap.only_in_b.length > 0 && (
          <p className="text-[11px] text-muted">Only in {data.documents.b.filename}: {data.word_overlap.only_in_b.join(', ')}</p>
        )}
        <pre className="max-h-40 overflow-auto whitespace-pre rounded-lg border border-line bg-surface p-2 font-mono text-[10px] leading-relaxed text-muted">
          {data.unified_diff.excerpt}
        </pre>
        {data.unified_diff.truncated && <p className="text-[11px] text-muted">Diff excerpt truncated at the display cap.</p>}
        <p className="text-[11px] leading-relaxed text-muted">{data.note}</p>
      </div>
    );
  }

  const { data } = result;
  const keywordMatches = data.keyword_lookup?.matches ?? data.matches ?? [];
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-semibold text-ink">Document question</span>
        {data.model_qa.available ? <Badge tone="green">model QA available</Badge> : <Badge tone="gold">model QA unavailable</Badge>}
        {data.model_qa.provider !== undefined && data.model_qa.provider.length > 0 && (
          <span className="font-mono text-[10px] text-muted">{data.model_qa.provider}</span>
        )}
      </div>

      {data.model_qa.available ? (
        <div className="flex flex-col gap-1">
          <p className="whitespace-pre-wrap text-xs leading-relaxed text-ink">{data.model_qa.answer}</p>
          <p className="text-[11px] text-muted">
            {data.model_qa.grounded === true ? 'grounded in the document evidence' : 'not grounded'}
            {data.model_qa.grounded !== true && ' — treat with care'}
          </p>
        </div>
      ) : (
        <Banner
          tone="warning"
          message={`Model-powered question answering is not available: ${data.model_qa.reason ?? 'no provider is wired on this deployment'}`}
        />
      )}

      {keywordMatches.length > 0 && (
        <div className="flex flex-col gap-1">
          <p className="text-[10px] font-semibold uppercase tracking-wider text-muted">Deterministic keyword matches</p>
          <ul className="flex flex-col gap-1">
            {keywordMatches.map((match, index) => (
              <li key={index} className="text-[11px] leading-relaxed text-ink">
                <span className="font-mono text-[10px] text-muted">{match.score}</span> {match.excerpt}
              </li>
            ))}
          </ul>
        </div>
      )}
      {keywordMatches.length === 0 && (
        <p className="text-[11px] text-muted">No keyword matches for this question.</p>
      )}
    </div>
  );
}

function ColumnList({ columns }: { columns: Record<string, { dtype?: string; stats?: { count: number; sum?: number; min?: number; max?: number; mean?: number }; non_empty?: number }> }) {
  return (
    <ul className="flex flex-col gap-0.5">
      {Object.entries(columns).map(([name, column]) => (
        <li key={name} className="text-[11px] text-ink">
          <span className="font-mono text-muted">{name}</span> ·{' '}
          {column.dtype === 'numeric' && column.stats !== undefined
            ? `numeric: count ${column.stats.count}${column.stats.sum !== undefined ? `, sum ${column.stats.sum}` : ''}${column.stats.mean !== undefined ? `, mean ${column.stats.mean}` : ''}`
            : `text: ${column.non_empty ?? 0} non-empty`}
        </li>
      ))}
    </ul>
  );
}
