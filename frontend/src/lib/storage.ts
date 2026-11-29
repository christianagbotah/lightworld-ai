/**
 * localStorage-backed state keys for this browser. The access token lives under
 * "lightworld_token"; the theme under "lightworld_theme"; the onboarding flag
 * under "lightworld_onboarding". All access is guarded because storage can be
 * unavailable (private mode, embedded webviews).
 */

const TOKEN_KEY = 'lightworld_token';
const THEME_KEY = 'lightworld_theme';
const ONBOARDING_KEY = 'lightworld_onboarding';

function safeGet(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function safeSet(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    /* storage unavailable; keep working without persistence */
  }
}

export function readStoredToken(): string | null {
  const value = safeGet(TOKEN_KEY);
  return value !== null && value.length > 0 ? value : null;
}

export function saveStoredToken(token: string): void {
  safeSet(TOKEN_KEY, token);
}

export function clearStoredToken(): void {
  try {
    window.localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage unavailable */
  }
}

export function readStoredTheme(): 'light' | 'dark' | null {
  const value = safeGet(THEME_KEY);
  return value === 'dark' || value === 'light' ? value : null;
}

export function persistTheme(theme: 'light' | 'dark'): void {
  safeSet(THEME_KEY, theme);
}

export function isOnboardingPending(): boolean {
  return safeGet(ONBOARDING_KEY) === 'pending';
}

export function markOnboardingPending(): void {
  safeSet(ONBOARDING_KEY, 'pending');
}

export function completeOnboarding(): void {
  safeSet(ONBOARDING_KEY, 'done');
}
