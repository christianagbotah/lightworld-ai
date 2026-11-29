'use client';

import type { ButtonHTMLAttributes, Ref } from 'react';
import { cn } from '@/lib/cn';
import { Icon } from './Icon';
import type { IconName } from './Icon';

export interface IconButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'children'> {
  /** Accessible name announced to screen readers. */
  label: string;
  icon: IconName;
  size?: 'sm' | 'md';
  buttonRef?: Ref<HTMLButtonElement>;
}

export function IconButton({ label, icon, size = 'md', buttonRef, className, ...rest }: IconButtonProps) {
  return (
    <button
      ref={buttonRef}
      type="button"
      aria-label={label}
      title={label}
      className={cn(
        'inline-flex shrink-0 items-center justify-center rounded-lg text-muted transition-colors',
        'hover:bg-surface-2 hover:text-ink',
        'disabled:pointer-events-none disabled:opacity-50',
        size === 'sm' ? 'h-10 w-10' : 'h-11 w-11',
        className,
      )}
      {...rest}
    >
      <Icon name={icon} size={size === 'sm' ? 'sm' : 'md'} />
    </button>
  );
}
