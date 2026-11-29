'use client';

import { useEffect, useRef } from 'react';
import type { ChatController } from '@/hooks/useChat';
import { Banner } from '@/components/ui/Banner';
import { ListSkeleton } from '@/components/ui/Skeleton';
import { ErrorState } from '@/components/ui/ErrorState';
import { MessageBubble, StreamingBubble } from './MessageBubble';
import { EmptySession } from './EmptyStates';

export interface MessageListProps {
  chat: ChatController;
  starters: readonly string[];
  hasConversations: boolean;
  onCitationFocus: (sourceId: string) => void;
}

/** Scrollable transcript area with empty, loading, error and streaming states. */
export function MessageList({ chat, starters, hasConversations, onCitationFocus }: MessageListProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const stickToBottomRef = useRef(true);

  // Keep the view pinned to the newest content unless the user scrolled up.
  useEffect(() => {
    const element = containerRef.current;
    if (element !== null && stickToBottomRef.current) {
      element.scrollTop = element.scrollHeight;
    }
  }, [chat.messages, chat.streamText, chat.streaming, chat.partial, chat.loadStatus]);

  const showEmpty =
    chat.messages.length === 0 &&
    chat.loadStatus === 'idle' &&
    !chat.streaming &&
    chat.partial === null;

  return (
    <div
      ref={containerRef}
      onScroll={(event) => {
        const element = event.currentTarget;
        stickToBottomRef.current = element.scrollHeight - element.scrollTop - element.clientHeight < 80;
      }}
      className="relative min-h-0 flex-1 overflow-y-auto"
      aria-label="Conversation messages"
    >
      {chat.loadStatus === 'loading' && (
        <div className="mx-auto w-full max-w-3xl px-4 py-6">
          <ListSkeleton rows={3} />
        </div>
      )}

      {chat.loadStatus === 'error' && (
        <div className="mx-auto flex w-full max-w-3xl flex-col items-center px-4 py-10">
          <ErrorState
            title="Could not load this conversation"
            detail={chat.loadError}
            onRetry={chat.reloadSession}
            retryLabel="Reload conversation"
          />
        </div>
      )}

      {chat.loadStatus === 'idle' && showEmpty && (
        <EmptySession starters={starters} hasConversations={hasConversations} onPick={chat.send} />
      )}

      {chat.loadStatus === 'idle' && !showEmpty && (
        <div className="mx-auto flex w-full max-w-3xl flex-col gap-5 px-4 py-6 sm:gap-6">
          {chat.messages.map((message) => (
            <MessageBubble
              key={message.message_id}
              message={message}
              meta={chat.meta[message.message_id]}
              interrupted={message.interrupted === true}
              onCitationFocus={onCitationFocus}
            />
          ))}
          {chat.streaming && (
            <StreamingBubble
              text={chat.streamText}
              citations={chat.streamCitations}
              onCitationFocus={onCitationFocus}
            />
          )}
          {chat.partial !== null && (
            <MessageBubble message={chat.partial} interrupted onCitationFocus={onCitationFocus} />
          )}
          {chat.sendError !== null && (
            <Banner
              tone="error"
              message={chat.sendError}
              action={chat.canRetry ? { label: 'Retry send', onClick: chat.retry } : undefined}
              secondaryAction={
                chat.sessionId !== null ? { label: 'Reload conversation', onClick: chat.reloadSession } : undefined
              }
            />
          )}
        </div>
      )}
    </div>
  );
}
