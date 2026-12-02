'use client';

import { useState } from 'react';
import { useTheme } from '@/components/ThemeProvider';
import { Dialog } from '@/components/ui/Dialog';
import { Sidebar } from '@/components/workspace/Sidebar';
import { ChatPane } from '@/components/workspace/ChatPane';
import { SourcesPanel } from '@/components/workspace/SourcesPanel';
import { useMediaQuery } from '@/hooks/useMediaQuery';
import type { ChatController } from '@/hooks/useChat';
import type { SessionSummary, Message } from '@/lib/types';

const stamp = '2026-12-02T00:00:00Z';
const sample: SessionSummary = {
  session_id: 'visual-example',
  title: 'Getting started with Lumi',
  created_at: stamp,
  updated_at: stamp,
  message_count: 2,
};
const example: Message[] = [
  { message_id: 'example-1', role: 'user', content: 'What is Lightworld AI?',
    citations: [], created_at: stamp },
  { message_id: 'example-2', role: 'assistant', citations: [], created_at: stamp,
    content: '**Interface demonstration — not a generated answer.**\n\nLightworld AI is being developed as a Ghana-focused AI workspace. Explore the chat interface, research, coding and document workspace navigation. Live inference, account services, uploads and billing are intentionally disabled in this visual preview.' },
];
const noop = (): void => {};
const asyncNoop = async (): Promise<void> => {};

/** Separate build-only visual demonstration. Never used by the authenticated app.
 * No tokens, actual user data, inference or network-backed controllers. */
export function PreviewWorkspace() {
  const [active, setActive] = useState<string | null>(null);
  const [menu, setMenu] = useState(false);
  const [sourcesOpen, setSourcesOpen] = useState(false);
  const [sourcesVisible, setSourcesVisible] = useState(true);
  const [dialog, setDialog] = useState<string | null>(null);
  const [history, setHistory] = useState<SessionSummary[]>([sample]);
  const desktop = useMediaQuery('(min-width: 1024px)');
  const wide = useMediaQuery('(min-width: 1280px)');
  const { theme, setTheme } = useTheme();
  const chat: ChatController = {
    sessionId: active, messages: active === sample.session_id ? example : [],
    loadStatus: 'idle', loadError: null, streaming: false, streamText: '',
    streamCitations: [], sendError: null, canRetry: false, partial: null,
    meta: {}, route: null,
    send: () => setDialog('Live AI is disabled'),
    retry: noop, stop: noop, reloadSession: noop,
  };
  return (
    <div className="flex h-dvh flex-col overflow-hidden bg-canvas text-ink">
      <div role="status" className="shrink-0 border-b border-line bg-surface px-3 py-2 text-center text-xs font-medium text-ink">
        Lightworld AI · Interface preview · Sample content only · No live AI or accounts
      </div>
      <div className="flex min-h-0 flex-1 overflow-hidden">
        {((menu && !desktop) || (sourcesOpen && !wide)) && (
          <button type="button" aria-label="Close overlay" className="fixed inset-0 z-30 bg-black/40"
            onClick={() => { setMenu(false); setSourcesOpen(false); }} />
        )}
        <Sidebar
          open={menu} desktop={desktop} activeId={active}
          user={null} health={{ status: 'offline', recheck: noop }}
          sessions={{ sessions: history, status: 'idle', error: null,
            mutationError: null, reload: asyncNoop, upsert: noop,
            remove: (id) => { setHistory((h) => h.filter((s) => s.session_id !== id)); setActive(null); },
            clearMutationError: noop }}
          onSelect={(id) => { setActive(id); setMenu(false); }}
          onNewChat={() => { setActive(null); setMenu(false); }}
          onDelete={(id) => { setHistory((h) => h.filter((s) => s.session_id !== id)); setActive(null); }}
          onOpenWorkspaces={() => setDialog('Lumi workspaces')}
          onOpenSettings={() => setDialog('Appearance')}
          onOpenAccount={() => setDialog('Account and security')}
          onOpenBilling={() => setDialog('Billing and subscription')}
          onOpenFeedback={() => setDialog('Feedback')}
          onLogout={() => setDialog('Preview only')} onClose={() => setMenu(false)}
        />
        <ChatPane title={active ? sample.title : 'New conversation'} chat={chat}
          starters={['Explore Ghanaian knowledge', 'Plan a business project', 'Review a document', 'Help me understand a calculation']}
          hasConversations={history.length > 0} token={null}
          sourcesPanelVisible={wide ? sourcesVisible : sourcesOpen}
          onOpenSidebar={() => setMenu(true)}
          onToggleSources={() => wide ? setSourcesVisible((v) => !v) : setSourcesOpen((v) => !v)}
          onCitationFocus={noop}
        />
        <SourcesPanel overlayOpen={sourcesOpen} columnVisible={sourcesVisible}
          desktop={wide} onCloseOverlay={() => setSourcesOpen(false)}
          sources={{ sources: [], status: 'idle', error: null, reload: asyncNoop }}
          highlightId={null} />
      </div>
      <Dialog open={dialog !== null} onClose={() => setDialog(null)} title={dialog ?? 'Preview'}>
        {dialog === 'Appearance' ? (
          <div className="grid grid-cols-2 gap-3">
            {(['light', 'dark'] as const).map((mode) => (
              <button key={mode} type="button" aria-pressed={theme === mode}
                className="rounded-xl border border-line bg-surface px-4 py-3 text-sm capitalize"
                onClick={() => setTheme(mode)}>{mode}</button>
            ))}
          </div>
        ) : dialog === 'Lumi workspaces' ? (
          <div className="grid gap-3 sm:grid-cols-2">
            {['Lumi Chat', 'Lumi Code', 'Lumi Research', 'Lumi Documents', 'Lumi Math', 'LumiLingua', 'LumiStudio'].map((name) => (
              <div key={name} className="rounded-xl border border-line bg-surface p-4">
                <p className="text-sm font-semibold">{name}</p>
                <p className="mt-1 text-xs text-muted">Capability under development · no live service</p>
              </div>
            ))}
          </div>
        ) : (
          <p className="text-sm leading-relaxed text-muted">This isolated preview shows the current interface. No requests, credentials, files, payments or AI prompts are sent to a backend.</p>
        )}
      </Dialog>
    </div>
  );
}
