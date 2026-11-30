'use client';

import { useEffect, useRef, useState } from 'react';
import { BrandMark } from '@/components/BrandMark';
import { Badge } from '@/components/ui/Badge';
import { Banner } from '@/components/ui/Banner';
import { Button } from '@/components/ui/Button';
import { ErrorState } from '@/components/ui/ErrorState';
import { Icon } from '@/components/ui/Icon';
import { IconButton } from '@/components/ui/IconButton';
import { ListSkeleton } from '@/components/ui/Skeleton';
import { useBodyScrollLock } from '@/hooks/useBodyScrollLock';
import { useDrawerFocus } from '@/hooks/useDrawerFocus';
import type { HealthController } from '@/hooks/useHealth';
import type { SessionsController } from '@/hooks/useSessions';
import { cn } from '@/lib/cn';
import { initials, relativeTime } from '@/lib/format';
import type { SessionSummary, User } from '@/lib/types';

export interface SidebarProps {
  /** Overlay open state (mobile / tablet only; always visible from lg). */
  open: boolean;
  desktop: boolean;
  sessions: SessionsController;
  activeId: string | null;
  user: User | null;
  health: HealthController;
  onSelect: (sessionId: string) => void;
  onNewChat: () => void;
  onDelete: (sessionId: string) => void;
  onOpenWorkspaces: () => void;
  onOpenSettings: () => void;
  onOpenAccount: () => void;
  onOpenBilling: () => void;
  onOpenFeedback: () => void;
  onLogout: () => void;
  onClose: () => void;
}

/** Left column: brand, new chat, conversation history, backend health, user + actions. */
export function Sidebar({
  open,
  desktop,
  sessions,
  activeId,
  user,
  health,
  onSelect,
  onNewChat,
  onDelete,
  onOpenWorkspaces,
  onOpenSettings,
  onOpenAccount,
  onOpenBilling,
  onOpenFeedback,
  onLogout,
  onClose,
}: SidebarProps) {
  const closeRef = useDrawerFocus<HTMLButtonElement>(open, !desktop);
  useBodyScrollLock(open && !desktop);

  // DIRECTIVE 008 Task 6: conversation search (client-side title filter).
  const [search, setSearch] = useState('');
  const normalizedQuery = search.trim().toLowerCase();
  const visibleSessions =
    normalizedQuery.length === 0
      ? sessions.sessions
      : sessions.sessions.filter((session) =>
          (session.title.length > 0 ? session.title : 'Untitled conversation')
            .toLowerCase()
            .includes(normalizedQuery),
        );

  return (
    <aside
      aria-label="Conversations sidebar"
      inert={!desktop && !open}
      className={cn(
        'fixed inset-y-0 left-0 z-40 flex w-72 shrink-0 flex-col border-r border-line bg-surface transition-transform duration-200 ease-out',
        'lg:static lg:translate-x-0',
        open ? 'translate-x-0' : '-translate-x-full',
      )}
    >
      <div className="flex items-center gap-2.5 border-b border-line px-3 py-3">
        <BrandMark className="h-7 w-7" />
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-semibold leading-tight text-ink">Lightworld AI</p>
          <p className="truncate text-[11px] leading-tight text-muted">Ghana-first, grounded answers</p>
        </div>
        <IconButton
          label="Close menu"
          icon="close"
          onClick={onClose}
          buttonRef={closeRef}
          className="lg:hidden"
        />
      </div>

      <div className="p-3">
        <Button variant="primary" block onClick={onNewChat}>
          <Icon name="plus" />
          New chat
        </Button>
      </div>

      {sessions.mutationError !== null && (
        <div className="px-3 pt-2">
          <Banner tone="error" message={sessions.mutationError} onDismiss={sessions.clearMutationError} />
        </div>
      )}

      <div className="px-3 pb-2 pt-1">
        <label htmlFor="conversation-search" className="sr-only">
          Search conversations
        </label>
        <div className="relative">
          <span aria-hidden="true" className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-muted">
            <Icon name="search" size="sm" />
          </span>
          <input
            id="conversation-search"
            data-testid="conversation-search"
            type="search"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search conversations"
            className="w-full rounded-lg border border-line bg-canvas py-1.5 pl-8 pr-2.5 text-xs text-ink placeholder:text-muted"
          />
        </div>
        {normalizedQuery.length > 0 && (
          <p data-testid="conversation-search-count" className="mt-1 px-1 text-[11px] text-muted">
            {visibleSessions.length} of {sessions.sessions.length} conversations match
            &ldquo;{search.trim()}&rdquo;
          </p>
        )}
      </div>
      <nav aria-label="Conversation history" className="flex min-h-0 flex-1 flex-col gap-1 overflow-y-auto px-3 py-3">
        <p className="px-1 pb-1 text-[10px] font-semibold uppercase tracking-wider text-muted">Conversations</p>
        {sessions.status === 'loading' && <ListSkeleton rows={4} />}
        {sessions.status === 'error' && (
          <ErrorState
            compact
            title="Could not load conversations"
            detail={sessions.error}
            onRetry={() => void sessions.reload()}
            retryLabel="Reload"
          />
        )}
        {sessions.status === 'idle' && sessions.sessions.length === 0 && (
          <p className="px-1 py-2 text-xs leading-relaxed text-muted">
            No conversations yet. Start a new chat to begin.
          </p>
        )}
        {sessions.status === 'idle' &&
          sessions.sessions.length > 0 &&
          normalizedQuery.length > 0 &&
          visibleSessions.length === 0 && (
            <p data-testid="conversation-search-empty" className="px-1 py-2 text-xs leading-relaxed text-muted">
              No conversations match &ldquo;{search.trim()}&rdquo;.
            </p>
          )}
        <ul className="flex flex-col gap-0.5">
          {visibleSessions.map((session) => (
            <SessionRow
              key={session.session_id}
              session={session}
              active={session.session_id === activeId}
              onSelect={onSelect}
              onDelete={onDelete}
            />
          ))}
        </ul>
      </nav>

      <div className="flex flex-col gap-2 border-t border-line p-3">
        <div className="flex items-center gap-2 text-[11px] text-muted">
          <span
            aria-hidden="true"
            className={cn(
              'h-2 w-2 shrink-0 rounded-full',
              health.status === 'online' ? 'bg-brand' : health.status === 'offline' ? 'bg-danger animate-pulse' : 'bg-muted animate-pulse',
            )}
          />
          <span className="min-w-0 flex-1 truncate">
            {health.status === 'online' ? 'Backend online' : health.status === 'offline' ? 'Backend unreachable' : 'Checking backend'}
          </span>
          <IconButton label="Re-check backend health" icon="refresh" size="sm" onClick={health.recheck} />
        </div>
        <button
          type="button"
          data-testid="open-feedback"
          onClick={onOpenFeedback}
          className="flex h-11 w-full items-center gap-2 rounded-lg border border-line bg-surface px-3 text-xs font-medium text-ink transition-colors hover:bg-surface-2"
        >
          <Icon name="send" size="sm" />
          Send feedback
        </button>
        <div className="flex items-center gap-2 rounded-lg border border-line bg-surface-2 p-2">
          <span
            aria-hidden="true"
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-brand-soft text-xs font-semibold text-brand"
          >
            {initials(user?.display_name ?? '')}
          </span>
          <div className="min-w-0 flex-1">
            <p className="truncate text-xs font-medium text-ink">{user?.display_name ?? 'Signed in'}</p>
            <p className="truncate text-[11px] text-muted">{user?.email ?? ''}</p>
          </div>
          <IconButton label="Open Lumi workspaces" icon="grid" size="sm" onClick={onOpenWorkspaces} />
          <IconButton label="Open account and security" icon="user" size="sm" onClick={onOpenAccount} />
          <IconButton label="Open billing" icon="card" size="sm" onClick={onOpenBilling} />
          <IconButton label="Open settings" icon="settings" size="sm" onClick={onOpenSettings} />
          <IconButton label="Sign out" icon="logout" size="sm" onClick={onLogout} />
        </div>
        {user?.role !== undefined && user?.role !== null && (
          <p className="text-center">
            <Badge tone="neutral">role: {user?.role}</Badge>
          </p>
        )}
      </div>
    </aside>
  );
}

interface SessionRowProps {
  session: SessionSummary;
  active: boolean;
  onSelect: (sessionId: string) => void;
  onDelete: (sessionId: string) => void;
}

function SessionRow({ session, active, onSelect, onDelete }: SessionRowProps) {
  const [confirming, setConfirming] = useState(false);
  const confirmTimerRef = useRef<number | null>(null);

  useEffect(
    () => () => {
      if (confirmTimerRef.current !== null) window.clearTimeout(confirmTimerRef.current);
    },
    [],
  );

  function handleDeleteClick(): void {
    if (!confirming) {
      setConfirming(true);
      confirmTimerRef.current = window.setTimeout(() => setConfirming(false), 3000);
      return;
    }
    if (confirmTimerRef.current !== null) window.clearTimeout(confirmTimerRef.current);
    setConfirming(false);
    onDelete(session.session_id);
  }

  const title = session.title.length > 0 ? session.title : 'Untitled conversation';

  return (
    <li className="flex items-center gap-1">
      <button
        type="button"
        onClick={() => onSelect(session.session_id)}
        aria-current={active ? 'true' : undefined}
        className={cn(
          'min-w-0 flex-1 rounded-lg px-3 py-2 text-left transition-colors',
          active ? 'bg-brand-soft' : 'hover:bg-surface-2',
        )}
      >
        <span className="block truncate text-sm font-medium text-ink" title={title}>
          {title}
        </span>
        <span className="mt-0.5 block text-[11px] text-muted">
          {session.message_count} {session.message_count === 1 ? 'message' : 'messages'} · {relativeTime(session.updated_at)}
        </span>
      </button>
      <button
        type="button"
        onClick={handleDeleteClick}
        aria-label={confirming ? `Confirm deleting conversation: ${title}` : `Delete conversation: ${title}`}
        className={cn(
          'flex h-9 min-w-9 shrink-0 items-center justify-center rounded-lg text-muted transition-colors',
          confirming ? 'px-2 text-[11px] font-semibold text-danger' : 'w-9 hover:text-danger',
        )}
      >
        {confirming ? 'Delete?' : <Icon name="trash" size="sm" />}
      </button>
    </li>
  );
}
