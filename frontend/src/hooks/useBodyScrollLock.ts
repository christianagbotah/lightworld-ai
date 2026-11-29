'use client';

import { useEffect } from 'react';

let lockCount = 0;

/**
 * Locks body scrolling while an overlay (drawer, sheet, dialog) is open.
 * Uses a shared counter so stacked overlays do not unlock each other early.
 */
export function useBodyScrollLock(active: boolean): void {
  useEffect(() => {
    if (!active) return;
    lockCount += 1;
    if (lockCount === 1) document.body.style.overflow = 'hidden';
    return () => {
      lockCount = Math.max(0, lockCount - 1);
      if (lockCount === 0) document.body.style.overflow = '';
    };
  }, [active]);
}
