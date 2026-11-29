'use client';

import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { AuthLayout } from './AuthLayout';
import { RecoveryDialog } from './RecoveryDialog';
import { Button } from '@/components/ui/Button';
import { TextField } from '@/components/ui/TextField';
import { Banner } from '@/components/ui/Banner';
import { useAuth } from '@/hooks/useAuth';
import { ApiError, describeError } from '@/lib/api';
import { isValidEmail } from '@/lib/format';
import { readStoredToken } from '@/lib/storage';

export function LoginScreen() {
  const router = useRouter();
  const { login } = useAuth();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [recoveryOpen, setRecoveryOpen] = useState(false);

  // Already signed in? Straight to the workspace (the workspace re-verifies the token).
  useEffect(() => {
    if (readStoredToken() !== null) router.replace('/');
  }, [router]);

  // Reason banners for expired / unauthenticated redirects (e.g. /login?reason=expired).
  useEffect(() => {
    const reason = new URLSearchParams(window.location.search).get('reason');
    if (reason === 'expired') setNotice('Your session expired. Please sign in again.');
    else if (reason === 'auth') setNotice('Please sign in to continue.');
  }, []);

  async function onSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (submitting) return;
    setError(null);
    const normalizedEmail = email.trim().toLowerCase();
    if (!isValidEmail(normalizedEmail)) {
      setError('Enter a valid email address.');
      return;
    }
    if (password.length === 0) {
      setError('Enter your password.');
      return;
    }
    setSubmitting(true);
    try {
      await login(normalizedEmail, password);
      router.replace('/');
    } catch (err: unknown) {
      if (err instanceof ApiError && err.status === 401) setError('Incorrect email or password.');
      else setError(describeError(err));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthLayout title="Sign in" subtitle="Welcome back to Lightworld AI">
      {notice !== null && <Banner tone="info" message={notice} className="mb-4" />}
      {error !== null && <Banner tone="error" message={error} className="mb-4" />}
      <form className="flex flex-col gap-4" noValidate onSubmit={(event) => void onSubmit(event)}>
        <TextField
          id="login-email"
          label="Email"
          type="email"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          autoComplete="email"
          placeholder="you@example.com"
          required
        />
        <TextField
          id="login-password"
          label="Password"
          type="password"
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          autoComplete="current-password"
          required
        />
        <Button type="submit" variant="primary" size="lg" block loading={submitting}>
          Sign in
        </Button>
              <div className="text-center">
          <button
            type="button"
            className="text-xs font-medium text-brand underline-offset-2 hover:underline"
            onClick={() => setRecoveryOpen(true)}
          >
            Forgot your password?
          </button>
        </div>
      </form>

      <RecoveryDialog
        open={recoveryOpen}
        onClose={() => setRecoveryOpen(false)}
        onResetComplete={() => setNotice('Password changed. Sign in with your new password.')}
      />
      <p className="mt-6 text-center text-xs text-muted">
        New here?{' '}
        <Link href="/register" className="font-medium text-brand hover:underline">
          Create an account
        </Link>
      </p>
    </AuthLayout>
  );
}
