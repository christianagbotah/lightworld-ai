/** Tiny classname joiner (keeps the component tree free of an extra dependency). */
export function cn(...parts: Array<string | false | null | undefined>): string {
  return parts.filter((part): part is string => typeof part === 'string' && part.length > 0).join(' ');
}
