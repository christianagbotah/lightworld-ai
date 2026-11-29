'use client';

import { ErrorBoundary } from '@/components/ErrorBoundary';
import { Workspace } from './Workspace';

/** Entry point for the app shell; wrapped in a crash guard. */
export function WorkspaceScreen() {
  return (
    <ErrorBoundary>
      <Workspace />
    </ErrorBoundary>
  );
}
