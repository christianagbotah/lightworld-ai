'use client';

import { useEffect, useState } from 'react';
import { Badge } from '@/components/ui/Badge';
import { Banner } from '@/components/ui/Banner';
import { Button } from '@/components/ui/Button';
import { TextField } from '@/components/ui/TextField';
import { changePassword, describeError, updateProfile } from '@/lib/api';
import type { User } from '@/lib/types';

export interface AccountPanelProps {
  token: string;
  user: User;
  onUserUpdated: (user: User) => void;
}

type Section = 'profile' | 'security';

/**
 * DIRECTIVE 006 Task 1: account profile and security settings.
 *
 * - Profile: display-name management (PATCH /auth/me).
 * - Security: password change with current-password re-auth. The backend
 *   stamps a credential epoch on change, so EVERY other session is signed
 *   out immediately; the UI says so before the user commits.
 */
export function AccountPanel({ token, user, onUserUpdated }: AccountPanelProps) {
  const [section, setSection] = useState<Section>('profile');

  return (
    <div className="flex flex-col gap-5">
      <div className="grid grid-cols-2 gap-2" role="tablist" aria-label="Account sections">
        <button
          type="button"
          role="tab"
          aria-selected={section === 'profile'}
          onClick={() => setSection('profile')}
          className={
            section === 'profile'
              ? 'inline-flex h-10 items-center justify-center rounded-lg border border-brand bg-brand-soft text-sm font-medium text-brand'
              : 'inline-flex h-10 items-center justify-center rounded-lg border border-line text-sm font-medium text-muted hover:text-ink'
          }
        >
          Profile
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={section === 'security'}
          onClick={() => setSection('security')}
          className={
            section === 'security'
              ? 'inline-flex h-10 items-center justify-center rounded-lg border border-brand bg-brand-soft text-sm font-medium text-brand'
              : 'inline-flex h-10 items-center justify-center rounded-lg border border-line text-sm font-medium text-muted hover:text-ink'
          }
        >
          Security
        </button>
      </div>

      {section === 'profile' ? (
        <ProfileSection token={token} user={user} onUserUpdated={onUserUpdated} />
      ) : (
        <>
          <SecuritySection token={token} email={user.email} />
          <p
            className="mt-2 text-[11px] leading-relaxed text-muted"
            data-testid="twofa-unavailable"
          >
            Two-factor authentication is not yet available. It arrives with the
            security hardening release; this label is explicit by design.
          </p>
        </>
      )}
    </div>
  );
}

function ProfileSection({ token, user, onUserUpdated }: { token: string; user: User; onUserUpdated: (user: User) => void }) {
  const [displayName, setDisplayName] = useState(user.display_name);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    setDisplayName(user.display_name);
  }, [user.display_name]);

  const dirty = displayName.trim() !== user.display_name;

  async function save(): Promise<void> {
    if (displayName.trim().length === 0) {
      setError('Display name cannot be empty.');
      return;
    }
    setSaving(true);
    setError(null);
    setSaved(false);
    try {
      const updated = await updateProfile(token, displayName.trim());
      onUserUpdated(updated);
      setSaved(true);
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="flex flex-col gap-4" aria-label="Profile settings">
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
        <Badge tone="neutral">{user.email}</Badge>
        <Badge tone="green">role: {user.role}</Badge>
      </div>
      <TextField
        id="account-display-name"
        label="Display name"
        value={displayName}
        onChange={(event) => {
          setDisplayName(event.target.value);
          setSaved(false);
        }}
        placeholder="Your name"
        autoComplete="name"
      />
      {error !== null && <Banner tone="error" message={error} />}
      {saved && <Banner tone="success" message="Profile updated." />}
      <div>
        <Button variant="primary" onClick={() => void save()} loading={saving} disabled={!dirty}>
          Save profile
        </Button>
      </div>
      <p className="text-[11px] leading-relaxed text-muted">
        Your display name appears on conversations and administrative records inside your
        workspace tenant.
      </p>
    </section>
  );
}

function SecuritySection({ token, email }: { token: string; email: string }) {
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [confirmResetNeeded, setConfirmResetNeeded] = useState(false);

  function validate(): string | null {
    if (currentPassword.length === 0) return 'Enter your current password.';
    if (newPassword.length < 10) return 'The new password must be at least 10 characters.';
    if (newPassword === currentPassword) return 'The new password must differ from the current one.';
    if (newPassword !== confirmPassword) return 'The confirmation does not match the new password.';
    return null;
  }

  async function submit(): Promise<void> {
    const problem = validate();
    if (problem !== null) {
      setError(problem);
      return;
    }
    if (!confirmResetNeeded) {
      // First click: make the session-revocation consequence explicit.
      setConfirmResetNeeded(true);
      setError(null);
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await changePassword(token, currentPassword, newPassword);
      setDone(true);
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
      setConfirmResetNeeded(false);
    } catch (caught: unknown) {
      setError(describeError(caught));
      setConfirmResetNeeded(false);
    } finally {
      setSaving(false);
    }
  }

  if (done) {
    return (
      <section className="flex flex-col gap-3" aria-label="Password changed">
        <Banner
          tone="success"
          message="Password changed. Every other signed-in session has been revoked; this session stays signed in."
        />
        <p className="text-[11px] leading-relaxed text-muted">
          Outstanding password-reset links for {email} were invalidated as well. Anyone holding a
          stolen token or a pending reset link can no longer use it.
        </p>
        <div>
          <Button variant="primary" onClick={() => setDone(false)}>
            Change password again
          </Button>
        </div>
      </section>
    );
  }

  return (
    <section className="flex flex-col gap-4" aria-label="Security settings">
      <TextField
        id="account-current-password"
        label="Current password"
        type="password"
        value={currentPassword}
        onChange={(event) => setCurrentPassword(event.target.value)}
        autoComplete="current-password"
      />
      <TextField
        id="account-new-password"
        label="New password"
        type="password"
        value={newPassword}
        onChange={(event) => setNewPassword(event.target.value)}
        autoComplete="new-password"
        hint="At least 10 characters."
      />
      <TextField
        id="account-confirm-password"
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
      {confirmResetNeeded && (
        <Banner
          tone="warning"
          message="Confirm: changing the password signs out every OTHER session immediately and invalidates outstanding reset links. Continue?"
        />
      )}
      {error !== null && <Banner tone="error" message={error} />}
      <div className="flex gap-2">
        <Button variant={confirmResetNeeded ? 'danger' : 'primary'} onClick={() => void submit()} loading={saving}>
          {confirmResetNeeded ? 'Confirm: change password and revoke other sessions' : 'Change password'}
        </Button>
        {confirmResetNeeded && (
          <Button variant="ghost" onClick={() => setConfirmResetNeeded(false)}>
            Cancel
          </Button>
        )}
      </div>
    </section>
  );
}
