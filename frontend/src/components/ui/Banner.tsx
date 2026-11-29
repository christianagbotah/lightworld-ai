'use client';

import { cn } from '@/lib/cn';
import { Button } from './Button';
import { IconButton } from './IconButton';
import { Icon } from './Icon';

export type BannerTone = 'error' | 'info' | 'success' | 'warning';

export interface BannerAction {
  label: string;
  onClick: () => void;
}

export interface BannerProps {
  tone?: BannerTone;
  message: string;
  action?: BannerAction;
  secondaryAction?: BannerAction;
  onDismiss?: () => void;
  className?: string;
}

const TONE_STYLES: Record<Exclude<BannerTone, 'error'>, string> = {
  info: 'border-line bg-surface-2',
  success: 'border-brand/30 bg-brand-soft',
  warning: 'border-gold/60 bg-surface',
};

const TONE_TEXT: Record<Exclude<BannerTone, 'error'>, string> = {
  info: 'text-muted',
  success: 'text-brand',
  warning: 'text-gold',
};

/** Inline feedback banner: role=alert for errors/warnings, role=status for notes. */
export function Banner({ tone = 'info', message, action, secondaryAction, onDismiss, className }: BannerProps) {
  const isError = tone === 'error';
  const isAlert = isError || tone === 'warning';
  return (
    <div
      role={isAlert ? 'alert' : 'status'}
      className={cn(
        'flex flex-col gap-2 rounded-xl border px-3.5 py-3 sm:flex-row sm:items-center sm:justify-between sm:gap-3',
        isError ? 'border-danger/40 bg-danger-soft' : TONE_STYLES[tone],
        className,
      )}
    >
      <p className={cn('flex items-start gap-2 text-xs leading-relaxed', isError ? 'text-danger' : TONE_TEXT[tone])}>
        <Icon name="alert" size="sm" className="mt-0.5 shrink-0" />
        <span>{message}</span>
      </p>
      {(action !== undefined || secondaryAction !== undefined || onDismiss !== undefined) && (
        <div className="flex shrink-0 items-center gap-2">
          {action !== undefined && (
            <Button size="sm" variant="secondary" onClick={action.onClick}>
              <Icon name="refresh" size="sm" />
              {action.label}
            </Button>
          )}
          {secondaryAction !== undefined && (
            <Button size="sm" variant="ghost" onClick={secondaryAction.onClick}>
              {secondaryAction.label}
            </Button>
          )}
          {onDismiss !== undefined && <IconButton label="Dismiss message" icon="close" size="sm" onClick={onDismiss} />}
        </div>
      )}
    </div>
  );
}
