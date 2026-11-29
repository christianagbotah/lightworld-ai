'use client';

import { BrandMark } from '@/components/BrandMark';

/** Suggested starter prompts (Ghana-flavored, matching the onboarding copy). */
export const STARTER_PROMPTS: readonly string[] = [
  'What is the current policy on mobile money interoperability in Ghana?',
  'Summarize the licensing requirements for fintech startups in Ghana.',
  'What do the available sources say about minimum wage trends in Ghana?',
  'Explain the Data Protection Act, 2012 (Act 843) in plain language.',
];

export interface EmptySessionProps {
  starters: readonly string[];
  hasConversations: boolean;
  onPick: (prompt: string) => void;
}

/** Empty state for a conversation with no messages yet. */
export function EmptySession({ starters, hasConversations, onPick }: EmptySessionProps) {
  return (
    <div className="flex min-h-full flex-col items-center justify-center gap-6 px-4 py-10 text-center">
      <BrandMark className="h-12 w-12" />
      <div className="max-w-md">
        <h2 className="text-lg font-semibold text-ink">Start a grounded conversation</h2>
        <p className="mt-1.5 text-sm leading-relaxed text-muted">
          Ask about policy, regulation, or public data in Ghana. Answers stream in with numbered citations you can
          open and inspect.
        </p>
      </div>
      <ul className="grid w-full max-w-2xl gap-2 sm:grid-cols-2" aria-label="Suggested prompts">
        {starters.map((prompt) => (
          <li key={prompt}>
            <button
              type="button"
              onClick={() => onPick(prompt)}
              className="h-full w-full rounded-xl border border-line bg-surface p-3.5 text-left text-sm leading-relaxed text-ink transition-colors hover:border-brand hover:bg-brand-soft/40"
            >
              {prompt}
            </button>
          </li>
        ))}
      </ul>
      {!hasConversations && (
        <p className="text-xs text-muted">Your conversations will appear in the sidebar as you chat.</p>
      )}
    </div>
  );
}
