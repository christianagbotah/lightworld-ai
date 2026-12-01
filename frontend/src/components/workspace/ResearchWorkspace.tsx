'use client';

import { useCallback, useEffect, useState } from 'react';
import { Badge } from '@/components/ui/Badge';
import { Banner } from '@/components/ui/Banner';
import { Button } from '@/components/ui/Button';
import { Spinner } from '@/components/ui/Spinner';
import { TextField } from '@/components/ui/TextField';
import {
  addResearchSource,
  compareResearchEvidence,
  createResearchReport,
  createResearchSession,
  describeError,
  discoverResearchSources,
  exportResearchReport,
  listResearchSessions,
  listResearchSources,
  listWorkspaces,
} from '@/lib/api';
import type {
  CollectedResearchSource,
  DiscoveryResponse,
  EvidenceCompareResult,
  ResearchClaimInput,
  ResearchSession,
} from '@/lib/types';
import { relativeTime } from '@/lib/format';

export interface ResearchWorkspaceProps {
  token: string;
}

const EMPTY_CLAIM: ResearchClaimInput = { statement: '', source_ref: '', value: '' };

function tierTone(tier: string): 'green' | 'gold' | 'red' {
  if (tier === 'primary') return 'green';
  if (tier === 'secondary') return 'gold';
  return 'red';
}

/**
 * DIRECTIVE 011 Task 6: the interactive Lumi Research workspace for
 * /api/v1/research (research-flow).
 *
 * Real, deterministic capabilities: research sessions, approved-registry
 * source discovery (with credibility metadata), collecting sources into
 * the session, evidence comparison with conflict detection, report
 * assembly and markdown export.
 *
 * External web discovery refuses honestly until a verified search
 * provider is configured; hosted long-running research execution and
 * model-written report prose are not available. Those refusals are
 * rendered from the live backend payloads below - never simulated.
 */
export function ResearchWorkspace({ token }: ResearchWorkspaceProps) {
  const [sessions, setSessions] = useState<ResearchSession[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [newTitle, setNewTitle] = useState('');
  const [newTopic, setNewTopic] = useState('');
  const [creating, setCreating] = useState(false);

  const [selected, setSelected] = useState<ResearchSession | null>(null);

  const [query, setQuery] = useState('');
  const [discovering, setDiscovering] = useState(false);
  const [discovery, setDiscovery] = useState<DiscoveryResponse | null>(null);
  const [addBusyIndex, setAddBusyIndex] = useState<number | null>(null);
  const [addNotice, setAddNotice] = useState<string | null>(null);

  const [sources, setSources] = useState<CollectedResearchSource[]>([]);
  const [sourcesLoading, setSourcesLoading] = useState(false);

  const [claims, setClaims] = useState<ResearchClaimInput[]>([{ ...EMPTY_CLAIM }, { ...EMPTY_CLAIM }]);
  const [comparing, setComparing] = useState(false);
  const [evidence, setEvidence] = useState<EvidenceCompareResult | null>(null);

  const [reportTitle, setReportTitle] = useState('');
  const [sectionTitle, setSectionTitle] = useState('');
  const [sectionText, setSectionText] = useState('');
  const [assembling, setAssembling] = useState(false);
  const [reportId, setReportId] = useState<string | null>(null);
  const [reportMarkdown, setReportMarkdown] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);

  const [availabilityLabel, setAvailabilityLabel] = useState<string | null>(null);

  const reloadSessions = useCallback(async (): Promise<void> => {
    setLoading(true);
    setError(null);
    try {
      setSessions(await listResearchSessions(token));
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void reloadSessions();
  }, [reloadSessions]);

  // The honest capability note comes from the live workspace registry.
  useEffect(() => {
    let cancelled = false;
    listWorkspaces(token)
      .then((descriptors) => {
        if (cancelled) return;
        setAvailabilityLabel(descriptors.find((item) => item.id === 'research')?.availability_label ?? null);
      })
      .catch(() => {
        /* best-effort label; the interactive surfaces below still render */
      });
    return () => {
      cancelled = true;
    };
  }, [token]);

  const reloadSources = useCallback(
    async (session: ResearchSession): Promise<void> => {
      setSourcesLoading(true);
      try {
        const payload = await listResearchSources(token, session.session_id);
        setSources(payload.sources);
      } catch (caught: unknown) {
        setError(describeError(caught));
      } finally {
        setSourcesLoading(false);
      }
    },
    [token],
  );

  function selectSession(session: ResearchSession): void {
    setSelected(session);
    setDiscovery(null);
    setAddNotice(null);
    setEvidence(null);
    setReportId(null);
    setReportMarkdown(null);
    setQuery('');
    void reloadSources(session);
  }

  async function createSession(): Promise<void> {
    const title = newTitle.trim();
    if (title.length === 0) {
      setError('A session title is required.');
      return;
    }
    setCreating(true);
    setError(null);
    try {
      const created = await createResearchSession(token, {
        title,
        ...(newTopic.trim().length > 0 ? { topic: newTopic.trim() } : {}),
      });
      setNewTitle('');
      setNewTopic('');
      await reloadSessions();
      selectSession(created);
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setCreating(false);
    }
  }

  async function runDiscovery(): Promise<void> {
    if (selected === null) return;
    const trimmed = query.trim();
    if (trimmed.length === 0) {
      setError('Enter a query for source discovery.');
      return;
    }
    setDiscovering(true);
    setError(null);
    setAddNotice(null);
    try {
      setDiscovery(await discoverResearchSources(token, selected.session_id, trimmed, 10));
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setDiscovering(false);
    }
  }

  async function addSource(index: number): Promise<void> {
    if (selected === null || discovery === null) return;
    const found = discovery.results[index];
    if (found === undefined) return;
    setAddBusyIndex(index);
    setError(null);
    try {
      await addResearchSource(token, selected.session_id, {
        url: found.url,
        title: found.title,
        publisher: found.publisher,
        source_type: found.source_type,
        credibility_tier: found.credibility_tier,
        credibility_verified: found.credibility_verified,
        credibility_notes: found.notes,
        license_reference: found.license_reference,
      });
      setAddNotice(`"${found.title}" was recorded in the session collection for explicit review.`);
      await reloadSources(selected);
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setAddBusyIndex(null);
    }
  }

  function updateClaim(index: number, field: keyof ResearchClaimInput, value: string): void {
    setClaims((previous) =>
      previous.map((claim, position) => (position === index ? { ...claim, [field]: value } : claim)),
    );
  }

  async function compareClaims(): Promise<void> {
    if (selected === null) return;
    const valid = claims.filter(
      (claim) => claim.statement.trim().length > 0 && claim.source_ref.trim().length > 0 && claim.value.trim().length > 0,
    );
    if (valid.length === 0) {
      setError('Fill at least one full claim row (statement, source ref and value).');
      return;
    }
    setComparing(true);
    setError(null);
    try {
      setEvidence(await compareResearchEvidence(token, selected.session_id, valid));
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setComparing(false);
    }
  }

  async function assembleReport(): Promise<void> {
    if (selected === null) return;
    const title = reportTitle.trim();
    const section = { title: sectionTitle.trim(), text: sectionText.trim() };
    if (title.length === 0 || section.title.length === 0 || section.text.length === 0) {
      setError('A report title plus one section (title and text) are required.');
      return;
    }
    setAssembling(true);
    setError(null);
    setReportMarkdown(null);
    try {
      const result = await createResearchReport(token, selected.session_id, { title, sections: [section] });
      setReportId(result.report_id);
      setAddNotice(null);
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setAssembling(false);
    }
  }

  async function viewExport(): Promise<void> {
    if (selected === null || reportId === null) return;
    setExporting(true);
    setError(null);
    try {
      const exported = await exportResearchReport(token, selected.session_id, reportId);
      setReportMarkdown(exported.content);
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setExporting(false);
    }
  }

  return (
    <div data-testid="research-workspace" className="flex flex-col gap-4">
      {error !== null && <Banner tone="error" message={error} onDismiss={() => setError(null)} />}
      {addNotice !== null && <Banner tone="success" message={addNotice} onDismiss={() => setAddNotice(null)} />}
      <Banner
        tone="info"
        message="Deterministic research workflow: approved-registry discovery, credibility metadata, evidence comparison and report assembly are real. Report prose is your own text - no model writes it."
      />

      <section
        className="flex flex-col gap-2 rounded-xl border border-line bg-surface-2 p-4"
        aria-label="Research sessions"
        aria-busy={loading}
      >
        <h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Sessions</h3>
        <div className="flex flex-col gap-2 sm:flex-row">
          <div className="flex-1">
            <TextField
              id="research-session-title"
              label="New session title"
              value={newTitle}
              onChange={(event) => setNewTitle(event.target.value)}
              placeholder="for example mobile money interoperability"
              hint="1 to 255 characters."
            />
          </div>
          <div className="flex-1">
            <TextField
              id="research-session-topic"
              label="Topic (optional)"
              value={newTopic}
              onChange={(event) => setNewTopic(event.target.value)}
              placeholder="Narrower topic description"
            />
          </div>
          <div className="sm:pt-5">
            <Button
              variant="primary"
              data-testid="create-research-session"
              loading={creating}
              disabled={creating}
              onClick={() => void createSession()}
            >
              Create session
            </Button>
          </div>
        </div>
        {loading ? (
          <div role="status" aria-live="polite" className="flex items-center justify-center py-4">
            <span className="sr-only">Loading your research sessions…</span>
            <Spinner />
          </div>
        ) : (
          <ul className="flex max-h-48 flex-col gap-2 overflow-y-auto" aria-label="Your research sessions">
            {(sessions ?? []).length === 0 && (
              <li className="text-xs text-muted">No research sessions yet. Create one above to begin.</li>
            )}
            {(sessions ?? []).map((session) => (
              <li key={session.session_id}>
                <button
                  type="button"
                  onClick={() => selectSession(session)}
                  aria-current={selected?.session_id === session.session_id ? 'true' : undefined}
                  className={
                    selected?.session_id === session.session_id
                      ? 'flex w-full flex-col gap-1 rounded-xl border border-brand bg-brand-soft p-3 text-left'
                      : 'flex w-full flex-col gap-1 rounded-xl border border-line bg-surface p-3 text-left transition-colors hover:border-line-strong'
                  }
                >
                  <span className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-semibold text-ink">{session.title}</span>
                    <Badge tone="neutral">{session.status}</Badge>
                  </span>
                  <span className="text-[11px] text-muted">
                    {session.topic.length > 0 ? session.topic : 'no topic set'} · created {relativeTime(session.created_at)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      {selected !== null && (
        <>
          <section
            className="flex flex-col gap-3 rounded-xl border border-line bg-surface-2 p-4"
            aria-label="Source discovery"
            aria-busy={discovering}
          >
            <h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Source discovery</h3>
            <div className="flex flex-col gap-2 sm:flex-row">
              <div className="flex-1">
                <TextField
                  id="research-discovery-query"
                  label="Query"
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  placeholder="for example cocoa production"
                  hint="Deterministic term matching over the platform's APPROVED source registry."
                />
              </div>
              <div className="sm:pt-5">
                <Button data-testid="run-discovery" loading={discovering} disabled={discovering} onClick={() => void runDiscovery()}>
                  Discover sources
                </Button>
              </div>
            </div>

            {discovery !== null && (
              <div data-testid="discovery-results" className="flex flex-col gap-2">
                {discovery.unavailable_adapters.length > 0 && (
                  <Banner
                    tone="warning"
                    message={`Honest refusal from unavailable discovery adapters: ${discovery.unavailable_adapters.join(' | ')}`}
                  />
                )}
                {discovery.results.length === 0 && (
                  <p className="text-xs text-muted">No registry sources matched this query.</p>
                )}
                <ul className="flex flex-col gap-2">
                  {discovery.results.map((found, index) => (
                    <li key={`${found.url}-${index}`} className="flex flex-col gap-1.5 rounded-xl border border-line bg-surface p-3">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-medium text-ink">{found.title}</span>
                        <Badge tone={tierTone(found.credibility_tier)}>{found.credibility_tier}</Badge>
                        {found.credibility_verified ? <Badge tone="green">verified</Badge> : <Badge tone="red">unverified</Badge>}
                        <Badge tone="neutral">{found.adapter}</Badge>
                      </div>
                      <p className="text-[11px] text-muted">
                        {found.publisher.length > 0 ? found.publisher : 'unknown publisher'}
                        {found.url.length > 0 ? ` · ${found.url}` : ''}
                      </p>
                      <p className="text-[11px] leading-relaxed text-muted">{found.notes}</p>
                      <div>
                        <Button
                          size="sm"
                          loading={addBusyIndex === index}
                          disabled={addBusyIndex !== null}
                          onClick={() => void addSource(index)}
                        >
                          Add to collection
                        </Button>
                      </div>
                    </li>
                  ))}
                </ul>
                <p className="text-[11px] leading-relaxed text-muted">{discovery.note}</p>
              </div>
            )}
          </section>

          <section className="flex flex-col gap-2 rounded-xl border border-line bg-surface-2 p-4" aria-label="Collected sources">
            <div className="flex items-center gap-2">
              <h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Collected sources</h3>
              {sourcesLoading && <Spinner />}
            </div>
            <ul className="flex max-h-72 flex-col gap-2 overflow-y-auto" aria-label="Session source collection">
              {sources.length === 0 && (
                <li className="text-xs text-muted">
                  Nothing collected yet. Discover registry sources and record them for explicit review.
                </li>
              )}
              {sources.map((source) => (
                <li key={source.source_id} className="flex flex-col gap-1 rounded-lg border border-line bg-surface p-2.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs font-medium text-ink">{source.title}</span>
                    <Badge tone={tierTone(source.credibility_tier)}>{source.credibility_tier}</Badge>
                    {source.credibility_verified ? <Badge tone="green">verified</Badge> : <Badge tone="red">unverified</Badge>}
                    <Badge tone="neutral">freshness: {source.freshness}</Badge>
                  </div>
                  <p className="text-[11px] text-muted">
                    {source.publisher.length > 0 ? source.publisher : 'unknown publisher'}
                    {source.url.length > 0 ? ` · ${source.url}` : ''}
                    {source.license_reference.length > 0 ? ` · license: ${source.license_reference}` : ''}
                  </p>
                  {source.credibility_notes.length > 0 && (
                    <p className="text-[11px] leading-relaxed text-muted">{source.credibility_notes}</p>
                  )}
                </li>
              ))}
            </ul>
          </section>

          <section className="flex flex-col gap-3 rounded-xl border border-line bg-surface-2 p-4" aria-label="Evidence comparison">
            <h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Evidence comparison</h3>
            <p className="text-[11px] leading-relaxed text-muted">
              Structured claims (same statement, different sources and values) are compared deterministically; conflicts
              are reported, never resolved by a model.
            </p>
            <ul className="flex flex-col gap-2">
              {claims.map((claim, index) => (
                <li key={index} className="flex flex-col gap-1.5 rounded-lg border border-line bg-surface p-2.5">
                  <div className="flex items-center justify-between">
                    <span className="text-[10px] font-semibold uppercase tracking-wider text-muted">Claim {index + 1}</span>
                    {claims.length > 1 && (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => setClaims((previous) => previous.filter((_, position) => position !== index))}
                      >
                        Remove
                      </Button>
                    )}
                  </div>
                  <TextField
                    id={`claim-statement-${index}`}
                    label="Statement"
                    value={claim.statement}
                    onChange={(event) => updateClaim(index, 'statement', event.target.value)}
                    placeholder="Ghana cocoa production in 2023"
                  />
                  <div className="flex flex-col gap-2 sm:flex-row">
                    <div className="flex-1">
                      <TextField
                        id={`claim-source-${index}`}
                        label="Source ref"
                        value={claim.source_ref}
                        onChange={(event) => updateClaim(index, 'source_ref', event.target.value)}
                        placeholder="source-a"
                      />
                    </div>
                    <div className="flex-1">
                      <TextField
                        id={`claim-value-${index}`}
                        label="Value"
                        value={claim.value}
                        onChange={(event) => updateClaim(index, 'value', event.target.value)}
                        placeholder="1.1 million tonnes"
                      />
                    </div>
                  </div>
                </li>
              ))}
            </ul>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" onClick={() => setClaims((previous) => [...previous, { ...EMPTY_CLAIM }])}>
                Add claim
              </Button>
              <Button size="sm" variant="primary" data-testid="compare-evidence" loading={comparing} disabled={comparing} onClick={() => void compareClaims()}>
                Compare evidence
              </Button>
            </div>
            {evidence !== null && (
              <div data-testid="evidence-result" className="flex flex-col gap-2 rounded-lg border border-line bg-surface p-3">
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span className="font-semibold text-ink">Comparison</span>
                  <Badge tone="neutral">{evidence.claims_total} claims</Badge>
                  <Badge tone="neutral">{evidence.statements_compared} statements</Badge>
                  <Badge tone={evidence.conflicts.length > 0 ? 'red' : 'green'}>
                    {evidence.conflicts.length} conflict(s)
                  </Badge>
                  <span className="font-mono text-[10px] text-muted">{evidence.method}</span>
                </div>
                {evidence.conflicts.length > 0 && (
                  <ul className="flex flex-col gap-1.5">
                    {evidence.conflicts.map((conflict) => (
                      <li key={conflict.statement} className="rounded-lg border border-danger/40 bg-danger-soft p-2">
                        <p className="text-xs font-medium text-danger">Conflicting: {conflict.statement}</p>
                        <ul className="mt-1 flex flex-col gap-1">
                          {conflict.positions.map((position) => (
                            <li key={position.value} className="text-[11px] text-ink">
                              {position.value} — sources: {position.sources.join(', ')}
                            </li>
                          ))}
                        </ul>
                      </li>
                    ))}
                  </ul>
                )}
                {evidence.agreements.length > 0 && (
                  <ul className="flex flex-col gap-1">
                    {evidence.agreements.map((agreement) => (
                      <li key={agreement.statement} className="text-[11px] text-ink">
                        Agreed: {agreement.statement} = {agreement.value} ({agreement.sources.join(', ')})
                      </li>
                    ))}
                  </ul>
                )}
                <p className="text-[11px] leading-relaxed text-muted">{evidence.note}</p>
              </div>
            )}
          </section>

          <section className="flex flex-col gap-3 rounded-xl border border-line bg-surface-2 p-4" aria-label="Report assembly">
            <h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Report assembly</h3>
            <p className="text-[11px] leading-relaxed text-muted">
              The report body is your authored text; the evidence inventory, freshness counts and citations are
              assembled deterministically. No model writes prose.
            </p>
            <TextField
              id="report-title"
              label="Report title"
              value={reportTitle}
              onChange={(event) => setReportTitle(event.target.value)}
              placeholder="Findings on cocoa throughput"
            />
            <TextField
              id="report-section-title"
              label="Section title"
              value={sectionTitle}
              onChange={(event) => setSectionTitle(event.target.value)}
              placeholder="Background"
            />
            <div className="flex flex-col gap-1.5">
              <label htmlFor="report-section-text" className="text-xs font-medium text-ink">
                Section text
              </label>
              <textarea
                id="report-section-text"
                value={sectionText}
                onChange={(event) => setSectionText(event.target.value)}
                rows={4}
                placeholder="Write the section body (your own text)"
                className="min-h-24 w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm leading-relaxed text-ink placeholder:text-muted focus:border-line-strong"
              />
            </div>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" variant="primary" data-testid="assemble-report" loading={assembling} disabled={assembling} onClick={() => void assembleReport()}>
                Assemble report
              </Button>
              {reportId !== null && (
                <Button size="sm" data-testid="export-report" loading={exporting} disabled={exporting} onClick={() => void viewExport()}>
                  View markdown export
                </Button>
              )}
            </div>
            {reportId !== null && <p className="text-[11px] text-muted">Report stored (id {reportId}).</p>}
            {reportMarkdown !== null && (
              <pre
                data-testid="report-export"
                className="max-h-72 overflow-auto whitespace-pre-wrap rounded-lg border border-line bg-canvas p-3 font-mono text-[10px] leading-relaxed text-muted"
              >
                {reportMarkdown}
              </pre>
            )}
          </section>
        </>
      )}

      <section
        data-testid="research-model-unavailable"
        aria-label="Model-powered research capabilities availability"
        className="flex flex-col gap-1.5 rounded-xl border border-gold/60 bg-surface p-4"
      >
        <h3 className="text-sm font-semibold text-ink">Not yet available: web discovery and model-written prose</h3>
        <p className="text-[11px] leading-relaxed text-muted">
          External web discovery refuses until a verified search provider is configured, and reports contain no
          model-generated prose. The live availability label from the workspace registry:
        </p>
        <p className="text-[11px] leading-relaxed text-muted">
          {availabilityLabel ?? 'Loading the live availability label from the backend…'}
        </p>
      </section>
    </div>
  );
}
