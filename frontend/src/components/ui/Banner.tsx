'use client';

import { cn } from '@/lib/cn';
import { Button } from './Button';
import { IconButton } from './IconButton';
import { Icon } from './Icon';

export type BannerTone = 'error' | 'info';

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

/** Inline feedback banner: role=alert for errors, role=status for notes. */
export function Banner({ tone = 'info', message, action, secondaryAction, onDismiss, className }: BannerProps) {
  const isError = tone === 'error';
  return (
    <div
      role={isError ? 'alert' : 'status'}
      className={cn(
        'flex flex-col gap-2 rounded-xl border px-3.5 py-3 sm:flex-row sm:items-center sm:justify-between sm:gap-3',
        isError ? 'border-danger/40 bg-danger-soft' : 'border-line bg-surface-2',
        className,
      )}
    >
      <p className={cn('flex items-start gap-2 text-xs leading-relaxed', isError ? 'text-danger' : 'text-muted')}>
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
