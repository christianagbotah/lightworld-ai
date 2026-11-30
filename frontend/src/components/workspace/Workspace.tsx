'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { Dialog } from '@/components/ui/Dialog';
import { AccountPanel } from './AccountPanel';
import { AdminBillingPanel } from './AdminBillingPanel';
import { BillingPanel } from './BillingPanel';
import { ChatPane } from './ChatPane';
import { setComposerUploadToken } from './Composer';
import { CodeWorkspace } from './CodeWorkspace';
import { DocumentsPanel } from './DocumentsPanel';
import { FeedbackPanel } from './FeedbackPanel';
import { ResearchWorkspace } from './ResearchWorkspace';
import { WorkspacesPanel } from './WorkspacesPanel';
import { GateError, GateSplash } from './GateStates';
import { OnboardingOverlay } from './OnboardingOverlay';
import { SettingsDialog } from './SettingsDialog';
import { Sidebar } from './Sidebar';
import { SourcesPanel } from './SourcesPanel';
import { STARTER_PROMPTS } from './EmptyStates';
import { useAuth } from '@/hooks/useAuth';
import { useChat } from '@/hooks/useChat';
import { useHealth } from '@/hooks/useHealth';
import { useMediaQuery } from '@/hooks/useMediaQuery';
import { useSessions } from '@/hooks/useSessions';
import { useSources } from '@/hooks/useSources';
import type { SessionSummary } from '@/lib/types';
import { completeOnboarding, isOnboardingPending } from '@/lib/storage';
import { cn } from '@/lib/cn';

/**
 * The chat workspace: left history sidebar (overlay drawer below lg), center
 * chat pane, right sources panel (bottom sheet on phones, right drawer on
 * small tablets, static column on xl).
 */
export function Workspace() {
  const router = useRouter();
  const { status: authStatus, user, token, error: authError, logout, recheck } = useAuth();

  const isDesktopSidebar = useMediaQuery('(min-width: 1024px)');
  const isDesktopSources = useMediaQuery('(min-width: 1280px)');

  const [activeId, setActiveId] = useState<string | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [sourcesOverlayOpen, setSourcesOverlayOpen] = useState(false);
  const [sourcesColumnVisible, setSourcesColumnVisible] = useState(true);
  const [settingsOpen, setSettingsOpen] = useState(false);
  // DIRECTIVE 006 Task 1: account + billing surfaces.
  const [accountOpen, setAccountOpen] = useState(false);
  // DIRECTIVE 006 Task 3: workspace switcher + documents surface.
  const [workspacesOpen, setWorkspacesOpen] = useState(false);
  const [documentsOpen, setDocumentsOpen] = useState(false);
  const [billingOpen, setBillingOpen] = useState(false);
  // DIRECTIVE 011 Task 6: the Lumi Code / Lumi Research surfaces and the
  // feedback + incident reporting surface.
  const [codeOpen, setCodeOpen] = useState(false);
  const [researchOpen, setResearchOpen] = useState(false);
  const [feedbackOpen, setFeedbackOpen] = useState(false);
  const [onboardingVisible, setOnboardingVisible] = useState(false);
  const [highlightSourceId, setHighlightSourceId] = useState<string | null>(null);
  const highlightTimerRef = useRef<number | null>(null);

  const handleUnauthorized = useCallback(() => {
    logout();
    router.replace('/login?reason=expired');
  }, [logout, router]);

  // DIRECTIVE 008 Task 6: the composer's attachment uploads use the auth
  // token through the module bridge (kept in sync on every token change).
  useEffect(() => {
    setComposerUploadToken(token);
  }, [token]);

  const sessions = useSessions(token, handleUnauthorized);
  const sources = useSources(token, handleUnauthorized);
  const health = useHealth();

  // DIRECTIVE 005 Task 2 (application integrity): when the chat hook lazily
  // creates the session for a NEW conversation, that session must become
  // the ACTIVE conversation. Before this fix the created session was only
  // upserted into the sidebar list while activeId stayed null, so after the
  // stream completed the chat hook's cleanup saw sessionId === null and
  // reset the transcript - the just-validated answer disappeared from the
  // current view. The completed conversation is now kept on screen.
  const handleSessionCreated = useCallback(
    (session: SessionSummary): void => {
      sessions.upsert(session);
      setActiveId(session.session_id);
    },
    [sessions],
  );

  const chat = useChat({
    token,
    sessionId: activeId,
    onUnauthorized: handleUnauthorized,
    onSessionCreated: handleSessionCreated,
    onActivity: () => void sessions.reload(),
  });

  const { stop: stopChat } = chat;

  // Not signed in (token missing or rejected): back to the login screen.
  useEffect(() => {
    if (authStatus === 'anonymous') router.replace('/login');
  }, [authStatus, router]);

  // First run after registration: show the onboarding welcome.
  useEffect(() => {
    if (authStatus === 'authenticated' && isOnboardingPending()) setOnboardingVisible(true);
  }, [authStatus]);

  // Escape closes the topmost overlay (sources sheet first, then the sidebar drawer).
  useEffect(() => {
    if (!sidebarOpen && !sourcesOverlayOpen) return;
    const onKeyDown = (event: KeyboardEvent): void => {
      if (event.key !== 'Escape') return;
      if (sourcesOverlayOpen && !isDesktopSources) {
        setSourcesOverlayOpen(false);
        return;
      }
      if (sidebarOpen && !isDesktopSidebar) setSidebarOpen(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [sidebarOpen, sourcesOverlayOpen, isDesktopSidebar, isDesktopSources]);

  // Clear the citation highlight timer on unmount.
  useEffect(
    () => () => {
      if (highlightTimerRef.current !== null) window.clearTimeout(highlightTimerRef.current);
    },
    [],
  );

  const dismissOnboarding = useCallback((): void => {
    completeOnboarding();
    setOnboardingVisible(false);
  }, []);

  const handleNewChat = useCallback((): void => {
    stopChat();
    setActiveId(null);
    setSidebarOpen(false);
  }, [stopChat]);

  const handleSelectSession = useCallback(
    (sessionId: string): void => {
      setActiveId(sessionId);
      setSidebarOpen(false);
    },
    [],
  );

  const handleDeleteSession = useCallback(
    (sessionId: string): void => {
      sessions.remove(sessionId);
      if (activeId === sessionId) {
        stopChat();
        setActiveId(null);
      }
    },
    [sessions, activeId, stopChat],
  );

  const handleLogout = useCallback((): void => {
    stopChat();
    logout();
    router.replace('/login');
  }, [stopChat, logout, router]);

  const handleToggleSources = useCallback((): void => {
    if (isDesktopSources) {
      setSourcesColumnVisible((visible) => !visible);
    } else {
      setSourcesOverlayOpen(true);
    }
  }, [isDesktopSources]);

  const handleCitationFocus = useCallback(
    (sourceId: string): void => {
      if (isDesktopSources) setSourcesColumnVisible(true);
      else setSourcesOverlayOpen(true);
      setHighlightSourceId(sourceId);
      if (highlightTimerRef.current !== null) window.clearTimeout(highlightTimerRef.current);
      highlightTimerRef.current = window.setTimeout(() => setHighlightSourceId(null), 2600);
    },
    [isDesktopSources],
  );

  const handleClearCredentials = useCallback((): void => {
    setSettingsOpen(false);
    handleLogout();
  }, [handleLogout]);

  const activeTitle = useMemo(() => {
    if (activeId === null) return 'New conversation';
    const found = sessions.sessions.find((session) => session.session_id === activeId);
    if (found === undefined) return 'Conversation';
    return found.title.length > 0 ? found.title : 'Untitled conversation';
  }, [sessions.sessions, activeId]);

  if (authStatus === 'checking') return <GateSplash label="Checking your session" />;
  if (authStatus === 'anonymous') return <GateSplash label="Redirecting to sign in" />;
  if (authStatus === 'error') {
    return (
      <GateError
        message={authError ?? 'The backend could not be reached to verify your session.'}
        onRetry={recheck}
        onSignOut={logout}
      />
    );
  }

  return (
    <div className="flex h-dvh overflow-hidden bg-canvas text-ink">
      {sidebarOpen && !isDesktopSidebar && (
        <div
          className={cn('fixed inset-0 z-30 bg-black/40')}
          aria-hidden="true"
          onClick={() => setSidebarOpen(false)}
        />
      )}
      {sourcesOverlayOpen && !isDesktopSources && (
        <div
          className={cn('fixed inset-0 z-30 bg-black/40')}
          aria-hidden="true"
          onClick={() => setSourcesOverlayOpen(false)}
        />
      )}

      <Sidebar
        open={sidebarOpen}
        desktop={isDesktopSidebar}
        sessions={sessions}
        activeId={activeId}
        user={user}
        health={health}
        onSelect={handleSelectSession}
        onNewChat={handleNewChat}
        onDelete={handleDeleteSession}
        onOpenSettings={() => setSettingsOpen(true)}
        onOpenWorkspaces={() => setWorkspacesOpen(true)}
        onOpenAccount={() => setAccountOpen(true)}
        onOpenBilling={() => setBillingOpen(true)}
        onOpenFeedback={() => setFeedbackOpen(true)}
        onLogout={handleLogout}
        onClose={() => setSidebarOpen(false)}
      />

      <ChatPane
        title={activeTitle}
        chat={chat}
        starters={STARTER_PROMPTS}
        token={token}
        hasConversations={sessions.sessions.length > 0}
        sourcesPanelVisible={isDesktopSources ? sourcesColumnVisible : sourcesOverlayOpen}
        onOpenSidebar={() => setSidebarOpen(true)}
        onToggleSources={handleToggleSources}
        onCitationFocus={handleCitationFocus}
      />

      <SourcesPanel
        overlayOpen={sourcesOverlayOpen}
        columnVisible={sourcesColumnVisible}
        desktop={isDesktopSources}
        onCloseOverlay={() => setSourcesOverlayOpen(false)}
        sources={sources}
        highlightId={highlightSourceId}
      />

      <SettingsDialog open={settingsOpen} onClose={() => setSettingsOpen(false)} onClearCredentials={handleClearCredentials} />

      <DialogShell open={workspacesOpen} onClose={() => setWorkspacesOpen(false)} title="Lumi workspaces" wide>
        {token !== null && (
          <WorkspacesPanel
            token={token}
            onOpenWorkspace={(workspaceId) => {
              setWorkspacesOpen(false);
              if (workspaceId === 'documents') setDocumentsOpen(true);
              if (workspaceId === 'code') setCodeOpen(true);
              if (workspaceId === 'research') setResearchOpen(true);
              // 'chat' simply returns to the current workspace.
            }}
          />
        )}
      </DialogShell>

      <DialogShell open={documentsOpen} onClose={() => setDocumentsOpen(false)} title="Lumi Documents" wide>
        {token !== null && <DocumentsPanel token={token} />}
      </DialogShell>

      <DialogShell open={codeOpen} onClose={() => setCodeOpen(false)} title="Lumi Code" wide>
        {token !== null && <CodeWorkspace token={token} />}
      </DialogShell>

      <DialogShell open={researchOpen} onClose={() => setResearchOpen(false)} title="Lumi Research" wide>
        {token !== null && <ResearchWorkspace token={token} />}
      </DialogShell>

      <DialogShell open={feedbackOpen} onClose={() => setFeedbackOpen(false)} title="Feedback and incidents" wide>
        {token !== null && <FeedbackPanel token={token} />}
      </DialogShell>

      <DialogShell open={accountOpen} onClose={() => setAccountOpen(false)} title="Account and security" wide>
        {user !== null && token !== null && (
          <AccountPanel
            token={token}
            user={user}
            onUserUpdated={(updated) => {
              // The auth hook state is refreshed on next /auth/me read; keep
              // the sidebar display name in sync immediately.
              void updated;
              recheck();
            }}
          />
        )}
      </DialogShell>

      <DialogShell open={billingOpen} onClose={() => setBillingOpen(false)} title="Billing and subscription" wide>
        {token !== null && (
          <div className="flex flex-col gap-6">
            <BillingPanel token={token} canManage={user?.role === 'owner' || user?.role === 'platform_admin'} />
            <div className="border-t border-line pt-4">
              <AdminBillingPanel token={token} isPlatformAdmin={user?.role === 'platform_admin'} />
            </div>
          </div>
        )}
      </DialogShell>

      <OnboardingOverlay
        open={onboardingVisible}
        displayName={user?.display_name ?? ''}
        onStart={dismissOnboarding}
      />
    </div>
  );
}


function DialogShell({
  open,
  onClose,
  title,
  wide = false,
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  wide?: boolean;
  children: React.ReactNode;
}) {
  return (
    <Dialog open={open} onClose={onClose} title={title} wide={wide}>
      {children}
    </Dialog>
  );
}
