'use client';

import { Dialog } from '@/components/ui/Dialog';
import { Button } from '@/components/ui/Button';
import { Icon } from '@/components/ui/Icon';

export interface OnboardingOverlayProps {
  open: boolean;
  displayName: string;
  onStart: () => void;
}

/**
 * First-run welcome shown after registration: explains grounded answers,
 * citations, and the synthetic-fixture honesty policy.
 */
export function OnboardingOverlay({ open, displayName, onStart }: OnboardingOverlayProps) {
  return (
    <Dialog open={open} onClose={onStart} title="Akwaaba" wide>
      <div className="flex flex-col gap-5">
        <p className="text-sm leading-relaxed text-ink">
          Akwaaba{displayName.length > 0 ? `, ${displayName}` : ''} — welcome to Lightworld AI. Three things to know
          before your first question:
        </p>
        <ul className="flex flex-col gap-4">
          <li className="flex gap-3">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-line bg-surface text-brand">
              <Icon name="book" />
            </span>
            <div>
              <p className="text-sm font-medium text-ink">Answers are grounded</p>
              <p className="mt-0.5 text-xs leading-relaxed text-muted">
                Replies draw only from the approved sources listed in the Sources panel, never from invented
                knowledge.
              </p>
            </div>
          </li>
          <li className="flex gap-3">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-line bg-surface text-brand">
              <Icon name="check" />
            </span>
            <div>
              <p className="text-sm font-medium text-ink">Citations on every answer</p>
              <p className="mt-0.5 text-xs leading-relaxed text-muted">
                Numbered markers such as [1] link each answer to its source, license, and excerpt. Tap one to
                inspect it in the sources panel.
              </p>
            </div>
          </li>
          <li className="flex gap-3">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-line bg-surface text-gold">
              <Icon name="shield" />
            </span>
            <div>
              <p className="text-sm font-medium text-ink">Honest data, honestly labeled</p>
              <p className="mt-0.5 text-xs leading-relaxed text-muted">
                Entries marked SYNTHETIC FIXTURE are placeholder data for development, not yet verified Ghanaian
                statistics. The platform will say so until they are replaced.
              </p>
            </div>
          </li>
        </ul>
        <Button variant="primary" size="lg" block onClick={onStart}>
          Start chatting
        </Button>
      </div>
    </Dialog>
  );
}
