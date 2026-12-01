'use client';

import { useCallback, useEffect, useState } from 'react';
import { Badge } from '@/components/ui/Badge';
import { Banner } from '@/components/ui/Banner';
import { Button } from '@/components/ui/Button';
import { Spinner } from '@/components/ui/Spinner';
import { TextField } from '@/components/ui/TextField';
import {
  createCodeProject,
  deleteCodeFile,
  describeError,
  detectCodeLanguage,
  diffCodeFile,
  fetchCodeFileContent,
  fetchCodeFileHistory,
  listCodeFiles,
  listCodeProjects,
  listWorkspaces,
  runCodeStaticChecks,
  writeCodeFile,
} from '@/lib/api';
import type {
  CodeFileHistory,
  CodeFileSummary,
  CodeProject,
  DiffPreview,
  LanguageDetection,
  StaticChecksResult,
} from '@/lib/types';
import { relativeTime } from '@/lib/format';

export interface CodeWorkspaceProps {
  token: string;
}

/**
 * DIRECTIVE 011 Task 6: the interactive Lumi Code workspace for the
 * backend-ready parts of /api/v1/code.
 *
 * Real, deterministic capabilities: multi-file project persistence, file
 * create/update/delete, revision history, unified diff previews, static
 * syntax checks and standalone language detection.
 *
 * Model-dependent endpoints (explanation, generation, sandboxed execution,
 * GitHub import) are NOT offered as buttons: the backend refuses them
 * honestly (no code-capable provider wired, no operator-verified sandbox,
 * integration disabled) and the note below renders that live availability
 * label verbatim. Their output is never faked.
 */
export function CodeWorkspace({ token }: CodeWorkspaceProps) {
  const [projects, setProjects] = useState<CodeProject[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [newProjectName, setNewProjectName] = useState('');
  const [creatingProject, setCreatingProject] = useState(false);

  const [selected, setSelected] = useState<CodeProject | null>(null);
  const [files, setFiles] = useState<CodeFileSummary[]>([]);
  const [filesLoading, setFilesLoading] = useState(false);

  const [filePath, setFilePath] = useState('');
  const [fileContentDraft, setFileContentDraft] = useState('');
  const [savingFile, setSavingFile] = useState(false);

  const [activePath, setActivePath] = useState<string | null>(null);
  const [activeContent, setActiveContent] = useState<string>('');
  const [activeRevision, setActiveRevision] = useState<number | null>(null);

  const [busy, setBusy] = useState<string | null>(null);
  const [checks, setChecks] = useState<StaticChecksResult | null>(null);
  const [history, setHistory] = useState<CodeFileHistory['revisions'] | null>(null);
  const [diff, setDiff] = useState<DiffPreview | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);

  const [detectPath, setDetectPath] = useState('snippet.txt');
  const [detectContent, setDetectContent] = useState('');
  const [detection, setDetection] = useState<LanguageDetection | null>(null);
  const [detecting, setDetecting] = useState(false);

  const [availabilityLabel, setAvailabilityLabel] = useState<string | null>(null);

  const reloadProjects = useCallback(async (): Promise<void> => {
    setLoading(true);
    setError(null);
    try {
      setProjects(await listCodeProjects(token));
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void reloadProjects();
  }, [reloadProjects]);

  // The honest capability note comes from the live workspace registry.
  useEffect(() => {
    let cancelled = false;
    listWorkspaces(token)
      .then((descriptors) => {
        if (cancelled) return;
        setAvailabilityLabel(descriptors.find((item) => item.id === 'code')?.availability_label ?? null);
      })
      .catch(() => {
        /* best-effort label; the interactive surfaces below still render */
      });
    return () => {
      cancelled = true;
    };
  }, [token]);

  const reloadFiles = useCallback(
    async (project: CodeProject): Promise<void> => {
      setFilesLoading(true);
      try {
        setFiles(await listCodeFiles(token, project.project_id));
      } catch (caught: unknown) {
        setError(describeError(caught));
      } finally {
        setFilesLoading(false);
      }
    },
    [token],
  );

  function selectProject(project: CodeProject): void {
    setSelected(project);
    setActivePath(null);
    setActiveContent('');
    setActiveRevision(null);
    setChecks(null);
    setHistory(null);
    setDiff(null);
    setConfirmDelete(false);
    setFilePath('');
    setFileContentDraft('');
    void reloadFiles(project);
  }

  async function createProject(): Promise<void> {
    const name = newProjectName.trim();
    if (name.length === 0) {
      setError('Project name is required.');
      return;
    }
    setCreatingProject(true);
    setError(null);
    try {
      const created = await createCodeProject(token, { name });
      setNewProjectName('');
      await reloadProjects();
      selectProject(created);
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setCreatingProject(false);
    }
  }

  async function openFile(path: string): Promise<void> {
    if (selected === null) return;
    setBusy('open');
    setError(null);
    try {
      const content = await fetchCodeFileContent(token, selected.project_id, path);
      setActivePath(content.path);
      setActiveContent(content.content);
      setActiveRevision(content.revision);
      setChecks(null);
      setDiff(null);
      setConfirmDelete(false);
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setBusy(null);
    }
  }

  async function saveFile(): Promise<void> {
    if (selected === null) return;
    const path = filePath.trim();
    if (path.length === 0) {
      setError('A file path is required (for example main.py).');
      return;
    }
    setSavingFile(true);
    setError(null);
    try {
      await writeCodeFile(token, selected.project_id, path, fileContentDraft);
      await reloadFiles(selected);
      setFilePath('');
      setFileContentDraft('');
      await openFile(path);
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setSavingFile(false);
    }
  }

  async function runChecks(): Promise<void> {
    if (selected === null || activePath === null) return;
    setBusy('checks');
    setError(null);
    setDiff(null);
    try {
      const result = await runCodeStaticChecks(token, selected.project_id, activePath);
      setChecks(result);
      const revisions = await fetchCodeFileHistory(token, selected.project_id, activePath);
      setHistory(revisions.revisions);
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setBusy(null);
    }
  }

  async function showHistory(): Promise<void> {
    if (selected === null || activePath === null) return;
    setBusy('history');
    setError(null);
    try {
      const result = await fetchCodeFileHistory(token, selected.project_id, activePath);
      setHistory(result.revisions);
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setBusy(null);
    }
  }

  async function showDiff(baseRevision: number | null): Promise<void> {
    if (selected === null || activePath === null) return;
    setBusy('diff');
    setError(null);
    try {
      const result = await diffCodeFile(token, selected.project_id, activePath, baseRevision);
      setDiff(result);
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setBusy(null);
    }
  }

  async function removeFile(): Promise<void> {
    if (selected === null || activePath === null) return;
    setBusy('delete');
    setError(null);
    try {
      await deleteCodeFile(token, selected.project_id, activePath);
      setActivePath(null);
      setActiveContent('');
      setActiveRevision(null);
      setChecks(null);
      setHistory(null);
      setDiff(null);
      setConfirmDelete(false);
      await reloadFiles(selected);
      await reloadProjects();
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setBusy(null);
    }
  }

  async function detectLanguage(): Promise<void> {
    if (detectContent.trim().length === 0) {
      setError('Paste some text to detect its language.');
      return;
    }
    setDetecting(true);
    setError(null);
    try {
      setDetection(await detectCodeLanguage(token, detectContent, detectPath.trim().length > 0 ? detectPath.trim() : 'snippet.txt'));
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setDetecting(false);
    }
  }

  const diffBaseOptions: Array<{ value: string; label: string }> = [
    { value: 'none', label: 'empty (new file)' },
    ...(history ?? []).map((revision) => ({
      value: String(revision.revision),
      label: `revision ${revision.revision}`,
    })),
  ];

  return (
    <div data-testid="code-workspace" className="flex flex-col gap-4">
      {error !== null && <Banner tone="error" message={error} onDismiss={() => setError(null)} />}
      <Banner
        tone="info"
        message="Deterministic code tooling only: projects, files, revisions, diffs and static checks are real and computed locally. Nothing here executes your code and no model writes or explains code."
      />

      <section
        className="flex flex-col gap-2 rounded-xl border border-line bg-surface-2 p-4"
        aria-label="Code projects"
        aria-busy={loading}
      >
        <h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Projects</h3>
        <div className="flex flex-col gap-2 sm:flex-row">
          <div className="flex-1">
            <TextField
              id="code-project-name"
              label="New project name"
              value={newProjectName}
              onChange={(event) => setNewProjectName(event.target.value)}
              placeholder="for example budget-tracker"
              hint="1 to 128 characters."
            />
          </div>
          <div className="sm:pt-5">
            <Button variant="primary" data-testid="create-project" loading={creatingProject} disabled={creatingProject} onClick={() => void createProject()}>
              Create project
            </Button>
          </div>
        </div>
        {loading ? (
          <div role="status" aria-live="polite" className="flex items-center justify-center py-4">
            <span className="sr-only">Loading your code projects…</span>
            <Spinner />
          </div>
        ) : (
          <ul className="flex max-h-48 flex-col gap-2 overflow-y-auto" aria-label="Your code projects">
            {(projects ?? []).length === 0 && <li className="text-xs text-muted">No projects yet. Create one above to start.</li>}
            {(projects ?? []).map((project) => (
              <li key={project.project_id}>
                <button
                  type="button"
                  onClick={() => selectProject(project)}
                  aria-current={selected?.project_id === project.project_id ? 'true' : undefined}
                  className={
                    selected?.project_id === project.project_id
                      ? 'flex w-full flex-col gap-1 rounded-xl border border-brand bg-brand-soft p-3 text-left'
                      : 'flex w-full flex-col gap-1 rounded-xl border border-line bg-surface p-3 text-left transition-colors hover:border-line-strong'
                  }
                >
                  <span className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-semibold text-ink">{project.name}</span>
                    <Badge tone="neutral">{project.file_count} file(s)</Badge>
                    {project.primary_language.length > 0 && <Badge tone="neutral">{project.primary_language}</Badge>}
                  </span>
                  <span className="text-[11px] text-muted">updated {relativeTime(project.updated_at)}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      {selected !== null && (
        <section
          className="flex flex-col gap-3 rounded-xl border border-line bg-surface-2 p-4"
          aria-label="Project files"
          aria-busy={filesLoading}
        >
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Files</h3>
            <Badge tone="neutral">{selected.name}</Badge>
            {filesLoading && <Spinner />}
          </div>
          <ul className="flex flex-col gap-1.5" aria-label="Project file list">
            {files.length === 0 && <li className="text-xs text-muted">No files yet. Add one below.</li>}
            {files.map((file) => (
              <li key={file.path} className="flex flex-wrap items-center gap-2 rounded-lg border border-line bg-surface p-2">
                <button
                  type="button"
                  onClick={() => void openFile(file.path)}
                  className="min-w-0 flex-1 text-left"
                  aria-current={activePath === file.path ? 'true' : undefined}
                >
                  <span className="block truncate font-mono text-xs text-ink" title={file.path}>
                    {file.path}
                  </span>
                  <span className="block text-[10px] text-muted">
                    {file.language.length > 0 ? file.language : 'unknown language'} · revision {file.revision} · {(file.size_bytes / 1024).toFixed(1)} KB
                  </span>
                </button>
                {activePath === file.path && <Badge tone="green">selected</Badge>}
              </li>
            ))}
          </ul>

          <div className="flex flex-col gap-2 rounded-xl border border-line bg-surface p-3">
            <p className="text-[10px] font-semibold uppercase tracking-wider text-muted">Add or update a file</p>
            <TextField
              id="code-file-path"
              label="Path"
              value={filePath}
              onChange={(event) => setFilePath(event.target.value)}
              placeholder="main.py"
              hint="The extension drives language detection (for example .py, .js, .json)."
            />
            <div className="flex flex-col gap-1.5">
              <label htmlFor="code-file-content" className="text-xs font-medium text-ink">
                Content
              </label>
              <textarea
                id="code-file-content"
                value={fileContentDraft}
                onChange={(event) => setFileContentDraft(event.target.value)}
                rows={6}
                placeholder="Paste or write the file content"
                className="max-h-72 min-h-24 w-full rounded-lg border border-line bg-canvas px-3 py-2 font-mono text-xs leading-relaxed text-ink placeholder:text-muted focus:border-line-strong"
              />
            </div>
            <Button variant="primary" size="sm" data-testid="save-file" loading={savingFile} disabled={savingFile} onClick={() => void saveFile()}>
              Save file
            </Button>
          </div>

          {activePath !== null && (
            <div className="flex flex-col gap-3 rounded-xl border border-line bg-surface p-3" data-testid="active-file">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-xs font-semibold text-ink">{activePath}</span>
                <Badge tone="neutral">revision {activeRevision ?? '?'}</Badge>
              </div>
              <pre className="max-h-56 overflow-auto whitespace-pre-wrap rounded-lg border border-line bg-canvas p-3 font-mono text-[10px] leading-relaxed text-muted">
                {activeContent}
              </pre>
              <div className="flex flex-wrap gap-2">
                <Button size="sm" data-testid="run-static-checks" loading={busy === 'checks'} disabled={busy !== null} onClick={() => void runChecks()}>
                  Run static checks
                </Button>
                <Button size="sm" loading={busy === 'history'} disabled={busy !== null} onClick={() => void showHistory()}>
                  Revision history
                </Button>
                <Button size="sm" loading={busy === 'diff'} disabled={busy !== null} onClick={() => void showDiff(null)}>
                  Diff vs empty
                </Button>
                {confirmDelete ? (
                  <Button size="sm" variant="danger" loading={busy === 'delete'} disabled={busy !== null} onClick={() => void removeFile()}>
                    Confirm delete file
                  </Button>
                ) : (
                  <Button size="sm" variant="danger" onClick={() => setConfirmDelete(true)}>
                    Delete file
                  </Button>
                )}
              </div>
              {diffBaseOptions.length > 1 && (
                <div className="flex flex-wrap items-center gap-2">
                  <label htmlFor="code-diff-base" className="text-[11px] text-muted">
                    Diff base:
                  </label>
                  <select
                    id="code-diff-base"
                    defaultValue="none"
                    onChange={(event) => void showDiff(event.target.value === 'none' ? null : Number(event.target.value))}
                    className="h-9 rounded-lg border border-line bg-canvas px-2 text-xs text-ink"
                  >
                    {diffBaseOptions.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                </div>
              )}
              {checks !== null && (
                <div data-testid="static-checks-result" className="flex flex-col gap-2 rounded-lg border border-line bg-surface-2 p-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs font-semibold text-ink">Static checks</span>
                    {checks.passed === null ? (
                      <Badge tone="gold">no checks for this language</Badge>
                    ) : checks.passed ? (
                      <Badge tone="green">passed</Badge>
                    ) : (
                      <Badge tone="red">failed</Badge>
                    )}
                    <span className="font-mono text-[10px] text-muted">{checks.method}</span>
                  </div>
                  <ul className="flex flex-col gap-1">
                    {checks.checks.map((check) => (
                      <li key={check.check} className="flex flex-wrap items-center gap-2 text-xs">
                        <Badge tone={check.passed ? 'green' : 'red'}>{check.check}</Badge>
                        <span className="text-ink">
                          {check.passed ? 'ok' : `line ${check.line}: ${check.detail}`}
                        </span>
                      </li>
                    ))}
                  </ul>
                  <p className="text-[11px] leading-relaxed text-muted">{checks.note}</p>
                </div>
              )}
              {history !== null && (
                <div data-testid="file-history" className="flex flex-col gap-1.5 rounded-lg border border-line bg-surface-2 p-3">
                  <span className="text-xs font-semibold text-ink">Revision history</span>
                  {history.length === 0 && <p className="text-[11px] text-muted">No stored revisions.</p>}
                  <ul className="flex flex-col gap-1">
                    {history.map((revision) => (
                      <li key={revision.revision} className="flex items-center gap-2 text-xs text-ink">
                        <Badge tone="neutral">r{revision.revision}</Badge>
                        <span className="text-muted">{relativeTime(revision.created_at)}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {diff !== null && (
                <div data-testid="diff-preview" className="flex flex-col gap-2 rounded-lg border border-line bg-surface-2 p-3">
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <span className="font-semibold text-ink">Diff preview</span>
                    <Badge tone="neutral">+{diff.additions}</Badge>
                    <Badge tone="neutral">-{diff.deletions}</Badge>
                    <span className="font-mono text-[10px] text-muted">{diff.method}</span>
                  </div>
                  <pre className="max-h-56 overflow-auto whitespace-pre rounded-lg border border-line bg-canvas p-3 font-mono text-[10px] leading-relaxed text-muted">
                    {diff.patch}
                  </pre>
                  {diff.truncated && <p className="text-[11px] text-muted">Patch truncated at the display cap.</p>}
                </div>
              )}
            </div>
          )}
        </section>
      )}

      <section className="flex flex-col gap-2 rounded-xl border border-line bg-surface-2 p-4" aria-label="Language detection">
        <h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Language detection</h3>
        <p className="text-[11px] leading-relaxed text-muted">
          Standalone deterministic detection over pasted text (extension plus heuristic evidence; no model involved).
        </p>
        <div className="flex flex-col gap-2 sm:flex-row">
          <div className="sm:w-56">
            <TextField
              id="code-detect-path"
              label="Path hint"
              value={detectPath}
              onChange={(event) => setDetectPath(event.target.value)}
              placeholder="snippet.py"
            />
          </div>
          <div className="flex flex-1 flex-col gap-1.5">
            <label htmlFor="code-detect-content" className="text-xs font-medium text-ink">
              Text
            </label>
            <textarea
              id="code-detect-content"
              value={detectContent}
              onChange={(event) => setDetectContent(event.target.value)}
              rows={4}
              placeholder="Paste code or data text"
              className="min-h-20 w-full rounded-lg border border-line bg-canvas px-3 py-2 font-mono text-xs leading-relaxed text-ink placeholder:text-muted focus:border-line-strong"
            />
          </div>
        </div>
        <Button size="sm" data-testid="detect-language" loading={detecting} disabled={detecting} onClick={() => void detectLanguage()}>
          Detect language
        </Button>
        {detection !== null && (
          <div data-testid="detection-result" className="flex flex-wrap items-center gap-2 text-xs text-ink">
            <Badge tone="neutral">{detection.language}</Badge>
            <span className="text-muted">{detection.evidence}</span>
            <span className="font-mono text-[10px] text-muted">{detection.method}</span>
          </div>
        )}
      </section>

      <section
        data-testid="code-model-tools-unavailable"
        aria-label="Model-powered code tools availability"
        className="flex flex-col gap-1.5 rounded-xl border border-gold/60 bg-surface p-4"
      >
        <h3 className="text-sm font-semibold text-ink">Not yet available: model-powered code tools</h3>
        <p className="text-[11px] leading-relaxed text-muted">
          Code explanation, code generation, sandboxed execution and GitHub import are not offered here because the
          backend refuses them honestly on this deployment. The live availability label from the workspace registry:
        </p>
        <p className="text-[11px] leading-relaxed text-muted">
          {availabilityLabel ?? 'Loading the live availability label from the backend…'}
        </p>
      </section>
    </div>
  );
}
