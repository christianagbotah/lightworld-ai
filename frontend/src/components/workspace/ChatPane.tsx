'use client';

import { BrandMark } from '@/components/BrandMark';
import { IconButton } from '@/components/ui/IconButton';
import type { ChatController } from '@/hooks/useChat';
import { CapabilitySelector } from './CapabilitySelector';
import { Composer } from './Composer';
import { MessageList } from './MessageList';

export interface ChatPaneProps {
  title: string;
  chat: ChatController;
  starters: readonly string[];
  hasConversations: boolean;
  sourcesPanelVisible: boolean;
  token: string | null;
  onOpenSidebar: () => void;
  onToggleSources: () => void;
  onCitationFocus: (sourceId: string) => void;
}

/** Center column: header, transcript, composer. */
export function ChatPane({
  title,
  chat,
  starters,
  hasConversations,
  sourcesPanelVisible,
  token,
  onOpenSidebar,
  onToggleSources,
  onCitationFocus,
}: ChatPaneProps) {
  return (
    <main className="flex min-w-0 flex-1 flex-col bg-canvas">
      <header className="flex h-14 shrink-0 items-center gap-2 border-b border-line bg-surface px-3 sm:px-4">
        <IconButton label="Open conversations menu" icon="menu" onClick={onOpenSidebar} className="lg:hidden" />
        <BrandMark className="h-6 w-6 shrink-0 lg:hidden" />
        <h1 className="min-w-0 flex-1 truncate text-sm font-semibold text-ink sm:text-base" title={title}>
          {title}
        </h1>
        <CapabilitySelector token={token} route={chat.route} />
        <IconButton
          label={sourcesPanelVisible ? 'Hide sources panel' : 'Show sources panel'}
          icon="database"
          onClick={onToggleSources}
        />
      </header>
      <MessageList
        chat={chat}
        starters={starters}
        hasConversations={hasConversations}
        onCitationFocus={onCitationFocus}
      />
      <Composer chat={chat} />
    </main>
  );
}
