import type { ReactNode } from 'react';
import { BrandMark } from '@/components/BrandMark';
import { BACKEND_URL } from '@/lib/config';

export interface AuthLayoutProps {
  title: string;
  subtitle: string;
  children: ReactNode;
}

/** Shared shell for the sign-in and registration screens. */
export function AuthLayout({ title, subtitle, children }: AuthLayoutProps) {
  return (
    <div className="flex min-h-dvh flex-col bg-canvas">
      <main className="flex flex-1 items-center justify-center px-4 py-10">
        <div className="w-full max-w-sm rounded-2xl border border-line bg-surface p-6 shadow-sm sm:p-8">
          <div className="mb-6 flex flex-col items-center gap-3 text-center">
            <BrandMark className="h-10 w-10" />
            <div>
              <h1 className="text-lg font-semibold text-ink">{title}</h1>
              <p className="mt-1 text-xs text-muted">{subtitle}</p>
            </div>
          </div>
          {children}
        </div>
      </main>
      <footer className="border-t border-line bg-surface px-4 py-4 text-center text-[11px] leading-relaxed text-muted">
        <p>Lightworld AI · grounded answers for Ghana</p>
        <p className="mt-0.5 font-mono">backend: {BACKEND_URL}</p>
      </footer>
    </div>
  );
}
