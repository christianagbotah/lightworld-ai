'use client';

import { useCallback, useEffect, useState } from 'react';
import { fetchCurrentUser, isUnauthorizedError, loginWithPassword, registerAccount } from '@/lib/api';
import { clearStoredToken, readStoredToken, saveStoredToken } from '@/lib/storage';
import type { RegisterInput, User } from '@/lib/types';

export type AuthStatus = 'checking' | 'authenticated' | 'anonymous' | 'error';

export interface AuthController {
  status: AuthStatus;
  user: User | null;
  token: string | null;
  error: string | null;
  login: (email: string, password: string) => Promise<void>;
  register: (input: RegisterInput) => Promise<void>;
  logout: () => void;
  recheck: () => void;
}

interface AuthState {
  status: AuthStatus;
  user: User | null;
  token: string | null;
  error: string | null;
}

const ANONYMOUS: AuthState = { status: 'anonymous', user: null, token: null, error: null };

/**
 * Client-side auth state against the real backend. On mount the stored token
 * (localStorage "lightworld_token") is verified via GET /api/v1/auth/me; a 401
 * clears the token and returns to the anonymous state.
 */
export function useAuth(): AuthController {
  const [state, setState] = useState<AuthState>({ status: 'checking', user: null, token: null, error: null });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const token = readStoredToken();
    if (token === null) {
      setState(ANONYMOUS);
      return;
    }
    let cancelled = false;
    setState({ status: 'checking', user: null, token, error: null });
    fetchCurrentUser(token)
      .then((user) => {
        if (!cancelled) setState({ status: 'authenticated', user, token, error: null });
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        if (isUnauthorizedError(error)) {
          clearStoredToken();
          setState(ANONYMOUS);
          return;
        }
        setState({
          status: 'error',
          user: null,
          token,
          error: describeAuthError(error),
        });
      });
    return () => {
      cancelled = true;
    };
  }, [attempt]);

  const login = useCallback(async (email: string, password: string): Promise<void> => {
    const response = await loginWithPassword(email, password);
    saveStoredToken(response.access_token);
    setState({ status: 'authenticated', user: response.user, token: response.access_token, error: null });
  }, []);

  const register = useCallback(async (input: RegisterInput): Promise<void> => {
    await registerAccount(input);
  }, []);

  const logout = useCallback((): void => {
    clearStoredToken();
    setState(ANONYMOUS);
  }, []);

  const recheck = useCallback((): void => {
    setAttempt((value) => value + 1);
  }, []);

  return { status: state.status, user: state.user, token: state.token, error: state.error, login, register, logout, recheck };
}

function describeAuthError(error: unknown): string {
  if (error instanceof Error && error.message.length > 0) return error.message;
  return 'The backend could not be reached to verify your session.';
}
