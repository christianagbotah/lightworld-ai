'use client';

import { useEffect, useRef } from 'react';
import type { RefObject } from 'react';

/**
 * Focus management for overlay drawers: when the overlay opens (and only on
 * viewports where it is actually an overlay), focus moves to the returned ref
 * target (the close button) and is restored to the previously focused
 * element when it closes.
 */
export function useDrawerFocus<T extends HTMLElement>(open: boolean, enabled: boolean): RefObject<T | null> {
  const targetRef = useRef<T | null>(null);
  const previousRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (!enabled) return;
    if (open) {
      previousRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      targetRef.current?.focus();
    } else if (previousRef.current !== null) {
      previousRef.current.focus();
      previousRef.current = null;
    }
  }, [open, enabled]);

  return targetRef;
}
