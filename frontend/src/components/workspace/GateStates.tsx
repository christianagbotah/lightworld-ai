'use client';

import { BrandMark } from '@/components/BrandMark';
import { Button } from '@/components/ui/Button';
import { Icon } from '@/components/ui/Icon';
import { Spinner } from '@/components/ui/Spinner';
import { BACKEND_URL } from '@/lib/config';

/** Full-screen splash while the stored session is being verified. */
export function GateSplash({ label }: { label: string }) {
  return (
    <div className="flex min-h-dvh flex-col items-center justify-center gap-3 bg-canvas px-4 text-center">
      <BrandMark className="h-10 w-10" />
      <p className="flex items-center gap-2 text-xs text-muted">
        <Spinner className="h-3.5 w-3.5" />
        {label}
      </p>
    </div>
  );
}

/** Auth-check failure (backend unreachable while verifying the stored token). */
export function GateError({
  message,
  onRetry,
  onSignOut,
}: {
  message: string;
  onRetry: () => void;
  onSignOut: () => void;
}) {
  return (
    <div className="flex min-h-dvh flex-col items-center justify-center gap-4 bg-canvas px-4 text-center">
      <BrandMark className="h-10 w-10" />
      <h1 className="text-lg font-semibold text-ink">The backend is unreachable</h1>
      <p className="max-w-md text-sm leading-relaxed text-muted">{message}</p>
      <div className="flex flex-wrap items-center justify-center gap-2">
        <Button variant="primary" onClick={onRetry}>
          <Icon name="refresh" />
          Try again
        </Button>
        <Button variant="secondary" onClick={onSignOut}>
          Sign out
        </Button>
      </div>
      <p className="break-all font-mono text-[11px] text-muted">
        backend: {BACKEND_URL} — set NEXT_PUBLIC_BACKEND_URL if this is not right
      </p>
    </div>
  );
}
