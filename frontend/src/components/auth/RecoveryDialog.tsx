'use client';

import { useState } from 'react';
import { Banner } from '@/components/ui/Banner';
import { Button } from '@/components/ui/Button';
import { TextField } from '@/components/ui/TextField';
import { describeError, requestPasswordRecovery, resetPasswordWithToken } from '@/lib/api';
import { isValidEmail } from '@/lib/format';

export interface RecoveryDialogProps {
  open: boolean;
  onClose: () => void;
  /** Called after a successful reset so the user can sign in fresh. */
  onResetComplete: () => void;
}

type Stage = 'request' | 'reset' | 'done';

/**
 * DIRECTIVE 006 Task 1: complete password recovery UI over the secure token
 * lifecycle - one-shot, 30-minute, hash-stored tokens; the request stage is
 * enumeration-proof (identical response either way); a reset revokes every
 * existing session of the account.
 */
export function RecoveryDialog({ open, onClose, onResetComplete }: RecoveryDialogProps) {
  const [stage, setStage] = useState<Stage>('request');
  const [email, setEmail] = useState('');
  const [token, setToken] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [requestedNote, setRequestedNote] = useState('');

  if (!open) return null;

  async function request(): Promise<void> {
    if (!isValidEmail(email)) {
      setError('Enter a valid email address.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const response = await requestPasswordRecovery(email);
      // Enumeration-proof: the backend returns the same detail either way.
      setRequestedNote(response.detail);
      setStage('reset');
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setBusy(false);
    }
  }

  async function reset(): Promise<void> {
    if (token.trim().length < 16) {
      setError('Paste the reset token from the email link.');
      return;
    }
    if (newPassword.length < 10) {
      setError('The new password must be at least 10 characters.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setError('The confirmation does not match the new password.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await resetPasswordWithToken(token.trim(), newPassword);
      setStage('done');
      onResetComplete();
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Password recovery"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="w-full max-w-md rounded-2xl border border-line bg-surface p-5 shadow-xl">
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-ink">Password recovery</h2>
          <Button variant="ghost" size="sm" onClick={onClose}>
            Close
          </Button>
        </div>

        {stage === 'request' && (
          <div className="flex flex-col gap-4">
            <p className="text-xs leading-relaxed text-muted">
              Enter the account email. If an account exists, a reset link is sent; the link
              expires in 30 minutes and can be used exactly once.
            </p>
            <TextField
              id="recovery-email"
              label="Account email"
              type="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              autoComplete="email"
            />
            {error !== null && <Banner tone="error" message={error} />}
            <Button variant="primary" onClick={() => void request()} loading={busy}>
              Request reset link
            </Button>
          </div>
        )}

        {stage === 'reset' && (
          <div className="flex flex-col gap-4">
            <Banner tone="info" message={requestedNote} />
            <p className="text-xs leading-relaxed text-muted">
              In this development deployment the console mailer logs the link. Paste the token
              from the link (the value after <code className="font-mono">?token=</code>) below.
            </p>
            <TextField
              id="recovery-token"
              label="Reset token"
              value={token}
              onChange={(event) => setToken(event.target.value)}
              placeholder="paste the token"
              hint="One-shot; it stops working after a successful reset."
            />
            <TextField
              id="recovery-new-password"
              label="New password"
              type="password"
              value={newPassword}
              onChange={(event) => setNewPassword(event.target.value)}
              autoComplete="new-password"
              hint="At least 10 characters. Resetting signs out all existing sessions."
            />
            <TextField
              id="recovery-confirm-password"
              label="Confirm new password"
              type="password"
              value={confirmPassword}
              onChange={(event) => setConfirmPassword(event.target.value)}
              autoComplete="new-password"
              error={
                confirmPassword.length > 0 && confirmPassword !== newPassword
                  ? 'Passwords do not match.'
                  : null
              }
            />
            {error !== null && <Banner tone="error" message={error} />}
            <div className="flex gap-2">
              <Button variant="primary" onClick={() => void reset()} loading={busy}>
                Set new password
              </Button>
              <Button variant="ghost" onClick={() => setStage('request')}>
                Back
              </Button>
            </div>
          </div>
        )}

        {stage === 'done' && (
          <div className="flex flex-col gap-4">
            <Banner
              tone="success"
              message="Password changed. Every previous session of the account has been revoked - sign in with the new password."
            />
            <Button variant="primary" onClick={onClose}>
              Back to sign in
            </Button>
          </div>
        )}
      </div>
    </div>
  );
}
