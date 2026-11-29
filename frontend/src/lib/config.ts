/**
 * Backend connection settings.
 *
 * The FastAPI backend base URL comes from NEXT_PUBLIC_BACKEND_URL with a
 * localhost default. All API traffic is relative to `${BACKEND_URL}/api/v1`.
 */
const DEFAULT_BACKEND_URL = 'http://localhost:8000';

function normalizeUrl(url: string): string {
  return url.replace(/\/+$/, '');
}

const rawEnvUrl = process.env.NEXT_PUBLIC_BACKEND_URL;

export const BACKEND_URL: string =
  typeof rawEnvUrl === 'string' && rawEnvUrl.trim().length > 0
    ? normalizeUrl(rawEnvUrl.trim())
    : DEFAULT_BACKEND_URL;

export const API_ROOT: string = `${BACKEND_URL}/api/v1`;
