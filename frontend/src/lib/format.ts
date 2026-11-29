/** Small formatting and validation helpers shared across the UI. */

export function uid(prefix: string): string {
  const random =
    typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
      ? crypto.randomUUID()
      : Math.random().toString(36).slice(2) + Date.now().toString(36);
  return `${prefix}-${random}`;
}

/** Derives a readable conversation title from the first user message. */
export function deriveTitle(message: string): string {
  const clean = message.replace(/\s+/g, ' ').trim();
  if (clean.length <= 60) return clean;
  return `${clean.slice(0, 57).trimEnd()}…`;
}

export function isValidEmail(value: string): boolean {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value);
}

export function initials(name: string): string {
  const parts = name
    .trim()
    .split(/\s+/)
    .filter((part) => part.length > 0)
    .slice(0, 2)
    .map((part) => part.charAt(0).toUpperCase());
  return parts.length > 0 ? parts.join('') : '?';
}

function parseSafe(iso: string): number | null {
  const parsed = Date.parse(iso);
  return Number.isNaN(parsed) ? null : parsed;
}

export function relativeTime(iso: string): string {
  const then = parseSafe(iso);
  if (then === null) return '';
  const minutes = Math.round((Date.now() - then) / 60000);
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  if (days < 7) return `${days} d ago`;
  return new Date(then).toLocaleDateString();
}

export function formatDate(iso: string): string {
  const then = parseSafe(iso);
  if (then === null) return 'unknown';
  return new Date(then).toLocaleDateString();
}

/** Escapes a value used inside an attribute selector (source ids are safe, but be defensive). */
export function cssEscape(value: string): string {
  if (typeof CSS !== 'undefined' && typeof CSS.escape === 'function') {
    return CSS.escape(value);
  }
  return value.replace(/[^a-zA-Z0-9_-]/g, '\\$&');
}

/** Formats an amount in Ghana cedis with the ₵ symbol (user-facing money
 * is always displayed in cedi per DIRECTIVE 006 Task 1). */
export function formatCedi(amount: number): string {
  return `₵${amount.toFixed(2)}`;
}
