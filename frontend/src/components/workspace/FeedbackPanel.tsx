'use client';

import { useCallback, useEffect, useState } from 'react';
import { Badge } from '@/components/ui/Badge';
import { Banner } from '@/components/ui/Banner';
import { Button } from '@/components/ui/Button';
import { Spinner } from '@/components/ui/Spinner';
import { TextField } from '@/components/ui/TextField';
import { describeError, listMyFeedback, submitFeedback } from '@/lib/api';
import type { FeedbackKind, FeedbackRecord, FeedbackSeverity, FeedbackStatus } from '@/lib/types';
import { relativeTime } from '@/lib/format';

export interface FeedbackPanelProps {
  token: string;
}

/** Incident kinds may only use these categories (feature requests are
 * never incidents - the backend refuses the combination). */
const INCIDENT_CATEGORIES = ['bug', 'performance', 'language', 'billing'] as const;
/** Feedback kinds may use the backend's full VALID_CATEGORIES set. */
const FEEDBACK_CATEGORIES = ['bug', 'feature', 'general', 'billing', 'language', 'performance'] as const;
const SEVERITIES: FeedbackSeverity[] = ['low', 'normal', 'high', 'critical'];

function categoriesFor(kind: FeedbackKind): readonly string[] {
  return kind === 'incident' ? INCIDENT_CATEGORIES : FEEDBACK_CATEGORIES;
}

function statusTone(status: FeedbackStatus): 'gold' | 'neutral' | 'green' | 'red' {
  switch (status) {
    case 'open':
      return 'gold';
    case 'acknowledged':
      return 'neutral';
    case 'resolved':
      return 'green';
    case 'declined':
      return 'red';
  }
}

/**
 * DIRECTIVE 011 Task 6: the user surface for /api/v1/feedback.
 *
 * - submit `feedback` (feature requests et al.) or an `incident`
 *   (bug/performance/language/billing + severity);
 * - list ONLY the signed-in user's own submissions (that is all the
 *   endpoint returns for ordinary users - the platform-admin triage view
 *   is a separate surface);
 * - status badges (open/acknowledged/resolved/declined) and the admin
 *   response are rendered exactly as the backend records them.
 */
export function FeedbackPanel({ token }: FeedbackPanelProps) {
  // submission form
  const [kind, setKind] = useState<FeedbackKind>('feedback');
  const [category, setCategory] = useState<string>('feature');
  const [severity, setSeverity] = useState<FeedbackSeverity>('normal');
  const [sessionId, setSessionId] = useState('');
  const [message, setMessage] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitNotice, setSubmitNotice] = useState<string | null>(null);

  // own submissions
  const [records, setRecords] = useState<FeedbackRecord[] | null>(null);
  const [listLoading, setListLoading] = useState(true);
  const [listError, setListError] = useState<string | null>(null);

  const reload = useCallback(async (): Promise<void> => {
    setListLoading(true);
    setListError(null);
    try {
      setRecords(await listMyFeedback(token));
    } catch (caught: unknown) {
      setListError(describeError(caught));
    } finally {
      setListLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void reload();
  }, [reload]);

  function switchKind(next: FeedbackKind): void {
    const allowed = categoriesFor(next);
    if (!allowed.includes(category)) setCategory(allowed[0]);
    setKind(next);
  }

  async function submit(): Promise<void> {
    const trimmed = message.trim();
    if (trimmed.length < 8) {
      setSubmitError('Message must be at least 8 characters.');
      return;
    }
    setSubmitting(true);
    setSubmitError(null);
    setSubmitNotice(null);
    try {
      const record = await submitFeedback(token, {
        kind,
        category,
        message: trimmed,
        // the backend stores severity for incidents only; feedback is normal
        ...(kind === 'incident' ? { severity } : {}),
        ...(sessionId.trim().length > 0 ? { session_id: sessionId.trim() } : {}),
      });
      setSubmitNotice(
        `${record.kind === 'incident' ? 'Incident' : 'Feedback'} submitted (${record.category}, status ${record.status}).`,
      );
      setMessage('');
      setSessionId('');
      await reload();
    } catch (caught: unknown) {
      setSubmitError(describeError(caught));
    } finally {
      setSubmitting(false);
    }
  }

  const selectedCategories = categoriesFor(kind);

  return (
    <div data-testid="feedback-panel" className="flex flex-col gap-4">
      {submitError !== null && <Banner tone="error" message={submitError} onDismiss={() => setSubmitError(null)} />}
      {submitNotice !== null && <Banner tone="success" message={submitNotice} onDismiss={() => setSubmitNotice(null)} />}

      <section className="flex flex-col gap-3 rounded-xl border border-line bg-surface-2 p-4" aria-label="Submit feedback or an incident">
        <h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Submit</h3>
        <div className="grid grid-cols-2 gap-2" role="tablist" aria-label="Feedback kind">
          <button
            type="button"
            role="tab"
            aria-selected={kind === 'feedback'}
            onClick={() => switchKind('feedback')}
            className={
              kind === 'feedback'
                ? 'inline-flex h-10 items-center justify-center rounded-lg border border-brand bg-brand-soft text-sm font-medium text-brand'
                : 'inline-flex h-10 items-center justify-center rounded-lg border border-line text-sm font-medium text-muted hover:text-ink'
            }
          >
            Feedback
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={kind === 'incident'}
            onClick={() => switchKind('incident')}
            className={
              kind === 'incident'
                ? 'inline-flex h-10 items-center justify-center rounded-lg border border-brand bg-brand-soft text-sm font-medium text-brand'
                : 'inline-flex h-10 items-center justify-center rounded-lg border border-line text-sm font-medium text-muted hover:text-ink'
            }
          >
            Incident
          </button>
        </div>

        <div className="flex flex-col gap-1.5">
          <label htmlFor="feedback-category" className="text-xs font-medium text-ink">
            Category
          </label>
          <select
            id="feedback-category"
            value={category}
            onChange={(event) => setCategory(event.target.value)}
            className="h-11 rounded-lg border border-line bg-canvas px-3 text-sm text-ink focus:border-line-strong"
          >
            {selectedCategories.map((option) => (
              <option key={option} value={option}>
                {option}
              </option>
            ))}
          </select>
          <p className="text-[11px] leading-relaxed text-muted">
            {kind === 'incident'
              ? 'Incident categories are bug, performance, language or billing; feature requests are not incidents.'
              : 'Feature requests use the "feature" category.'}
          </p>
        </div>

        <div className="flex flex-col gap-1.5">
          <label htmlFor="feedback-severity" className="text-xs font-medium text-ink">
            Severity
          </label>
          <select
            id="feedback-severity"
            value={kind === 'incident' ? severity : 'normal'}
            onChange={(event) => setSeverity(event.target.value as FeedbackSeverity)}
            disabled={kind !== 'incident'}
            className="h-11 rounded-lg border border-line bg-canvas px-3 text-sm text-ink focus:border-line-strong disabled:opacity-60"
          >
            {SEVERITIES.map((option) => (
              <option key={option} value={option}>
                {option}
              </option>
            ))}
          </select>
          <p className="text-[11px] leading-relaxed text-muted">
            {kind === 'incident'
              ? 'Severity is recorded for incidents only.'
              : 'Feedback is always stored with normal severity; the field applies to incidents only.'}
          </p>
        </div>

        <TextField
          id="feedback-session"
          label="Session id (optional)"
          value={sessionId}
          onChange={(event) => setSessionId(event.target.value)}
          placeholder="Links the report to the conversation it concerns"
          hint="Optional. Use the session id of the conversation this report is about."
        />

        <div className="flex flex-col gap-1.5">
          <label htmlFor="feedback-message" className="text-xs font-medium text-ink">
            Message
          </label>
          <textarea
            id="feedback-message"
            value={message}
            onChange={(event) => setMessage(event.target.value)}
            rows={4}
            maxLength={4000}
            placeholder="What happened, or what you would like to see?"
            className="min-h-24 w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm leading-relaxed text-ink placeholder:text-muted focus:border-line-strong"
          />
          <p className="text-[11px] leading-relaxed text-muted">8 to 4000 characters.</p>
        </div>

        <Button variant="primary" data-testid="submit-feedback" loading={submitting} disabled={submitting} onClick={() => void submit()}>
          {kind === 'incident' ? 'Submit incident' : 'Submit feedback'}
        </Button>
      </section>

      <section
        className="flex flex-col gap-2"
        aria-label="Your submissions"
        aria-busy={listLoading}
      >
        <h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Your submissions</h3>
        {listError !== null && <Banner tone="error" message={listError} onDismiss={() => void reload()} />}
        {listLoading ? (
          <div role="status" aria-live="polite" className="flex items-center justify-center py-6">
            <span className="sr-only">Loading your submissions…</span>
            <Spinner />
          </div>
        ) : (
          <ul className="flex max-h-96 flex-col gap-2 overflow-y-auto" aria-label="Your feedback records">
            {(records ?? []).length === 0 && (
              <li className="text-xs text-muted">Nothing submitted yet. Reports you send appear here with their status.</li>
            )}
            {(records ?? []).map((record) => (
              <li key={record.id} className="flex flex-col gap-1.5 rounded-xl border border-line bg-surface p-3">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone={record.kind === 'incident' ? 'red' : 'neutral'}>{record.kind}</Badge>
                  <Badge tone="neutral">{record.category}</Badge>
                  {record.kind === 'incident' && <Badge tone="gold">severity: {record.severity}</Badge>}
                  <Badge tone={statusTone(record.status)}>{record.status}</Badge>
                  <span className="text-[10px] text-muted">{relativeTime(record.created_at)}</span>
                </div>
                <p className="whitespace-pre-wrap text-xs leading-relaxed text-ink">{record.message}</p>
                {record.session_id !== null && record.session_id.length > 0 && (
                  <p className="text-[11px] text-muted">session: {record.session_id}</p>
                )}
                {record.admin_response.length > 0 && (
                  <div className="rounded-lg border border-line bg-surface-2 p-2">
                    <p className="text-[10px] font-semibold uppercase tracking-wider text-muted">Administrator response</p>
                    <p className="whitespace-pre-wrap text-[11px] leading-relaxed text-ink">{record.admin_response}</p>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
        <p className="text-[11px] leading-relaxed text-muted">
          You see only your own submissions. Platform administrators triage reports and their status transitions
          (acknowledged, resolved or declined) with an optional response appear above.
        </p>
      </section>
    </div>
  );
}
