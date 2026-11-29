import type { ReactNode } from 'react';
import { cn } from '@/lib/cn';

export type BadgeTone = 'neutral' | 'gold' | 'green' | 'red';

export interface BadgeProps {
  tone?: BadgeTone;
  /** Renders a small vivid dot (used for the synthetic-fixture honesty badge). */
  dot?: boolean;
  className?: string;
  children: ReactNode;
}

const TONES: Record<BadgeTone, string> = {
  neutral: 'border border-line bg-surface text-muted',
  gold: 'border border-gold/60 bg-surface text-gold',
  green: 'border border-brand/30 bg-brand-soft text-brand',
  red: 'border border-danger/40 bg-danger-soft text-danger',
};

export function Badge({ tone = 'neutral', dot = false, className, children }: BadgeProps) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider',
        TONES[tone],
        className,
      )}
    >
      {dot === true && <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-gold-bar" />}
      {children}
    </span>
  );
}
