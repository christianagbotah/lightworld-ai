'use client';

import { Component } from 'react';
import type { ErrorInfo, ReactNode } from 'react';
import { BrandMark } from './BrandMark';
import { Button } from './ui/Button';

interface ErrorBoundaryProps {
  children: ReactNode;
}

interface ErrorBoundaryState {
  error: Error | null;
}

/** Last-resort crash guard: renders a friendly fallback instead of a blank page. */
export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error('Lightworld AI frontend error:', error, info.componentStack);
  }

  render(): ReactNode {
    if (this.state.error !== null) {
      return (
        <div className="flex min-h-dvh flex-col items-center justify-center gap-4 bg-canvas px-4 text-center">
          <BrandMark className="h-10 w-10" />
          <div className="max-w-md">
            <h1 className="text-lg font-semibold text-ink">Something went wrong</h1>
            <p className="mt-1.5 text-sm text-muted">
              The interface hit an unexpected error. Reloading usually resolves it.
            </p>
            <p className="mt-2 break-words font-mono text-[11px] text-muted">{this.state.error.message}</p>
          </div>
          <Button variant="primary" size="lg" onClick={() => window.location.reload()}>
            Reload the app
          </Button>
        </div>
      );
    }
    return this.props.children;
  }
}
