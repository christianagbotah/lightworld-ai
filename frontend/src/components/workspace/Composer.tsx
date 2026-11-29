'use client';

import { useEffect, useRef, useState } from 'react';
import type { KeyboardEvent as ReactKeyboardEvent } from 'react';
import { Button } from '@/components/ui/Button';
import { Icon } from '@/components/ui/Icon';
import type { ChatController } from '@/hooks/useChat';

export interface ComposerProps {
  chat: ChatController;
}

/** Message composer: Enter sends, Shift+Enter adds a newline, Stop aborts a stream. */
export function Composer({ chat }: ComposerProps) {
  const [draft, setDraft] = useState('');
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const canSend = draft.trim().length > 0 && !chat.streaming;

  // Auto-grow the textarea up to a cap.
  useEffect(() => {
    const element = textareaRef.current;
    if (element === null) return;
    element.style.height = 'auto';
    element.style.height = `${Math.min(element.scrollHeight, 176)}px`;
  }, [draft]);

  function submit(): void {
    if (!canSend) return;
    const text = draft;
    setDraft('');
    chat.send(text);
  }

  function handleKeyDown(event: ReactKeyboardEvent<HTMLTextAreaElement>): void {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  }

  return (
    <form
      className="shrink-0 border-t border-line bg-surface px-4 py-3"
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      <div className="mx-auto flex w-full max-w-3xl items-end gap-2">
        <label htmlFor="composer-input" className="sr-only">
          Message
        </label>
        <textarea
          id="composer-input"
          ref={textareaRef}
          rows={1}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="Ask a grounded question about Ghana"
          aria-describedby="composer-hint"
          className="max-h-44 min-h-11 flex-1 resize-none rounded-xl border border-line bg-canvas px-3.5 py-2.5 text-sm leading-relaxed text-ink placeholder:text-muted"
        />
        {chat.streaming ? (
          <Button variant="secondary" onClick={chat.stop}>
            <Icon name="stop" />
            Stop
          </Button>
        ) : (
          <Button type="submit" variant="primary" disabled={!canSend}>
            <Icon name="send" />
            Send
          </Button>
        )}
      </div>
      <p id="composer-hint" className="mx-auto mt-1.5 w-full max-w-3xl text-[11px] text-muted">
        Enter to send. Shift+Enter adds a new line. Answers stream in with citations.
      </p>
    </form>
  );
}
