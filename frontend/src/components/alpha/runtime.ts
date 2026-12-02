// WebLLM's worker rejects with a string, not necessarily an Error.
export function runtimeErrorText(error: unknown): string {
  let message = 'Unknown browser inference error';
  if (typeof error === 'string') message = error;
  else if (error instanceof Error) message = error.message || error.name;
  else if (error && typeof error === 'object' && 'message' in error && typeof error.message === 'string') message = error.message;
  // Display text locally, not stack traces or remote telemetry.
  return message.replace(/[\x00-\x1f\x7f]/g, ' ').trim().slice(0, 600) || 'Unknown browser inference error';
}

export function visibleAnswer(text: string): string {
  // Qwen may return an empty reasoning delimiter before its response.
  const withoutClosed = text.replace(/<think>[\s\S]*?<\/think>/gi, '');
  const opening = withoutClosed.search(/<think>/i);
  return (opening >= 0 ? withoutClosed.slice(0, opening) : withoutClosed)
    .replace(/<\/?think>/gi, '').trim();
}

export async function withDeadline<T>(work: Promise<T>, milliseconds: number, label: string): Promise<T> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    return await Promise.race([
      work,
      new Promise<never>((_, reject) => {
        timer = setTimeout(() => reject(new Error(label + ' timed out. Reload the model or choose the lightweight option.')), milliseconds);
      }),
    ]);
  } finally {
    if (timer !== undefined) clearTimeout(timer);
  }
}

export type AlphaTurn = { role: 'user' | 'assistant'; content: string };
export function recentTurns(turns: AlphaTurn[], maxChars = 3000): AlphaTurn[] {
  const recent: AlphaTurn[] = [];
  let size = 0;
  for (const t of turns.slice(-7).reverse()) {
    if (size + t.content.length > maxChars) break;
    recent.unshift(t);
    size += t.content.length;
  }
  while (recent[0]?.role === 'assistant') recent.shift();
  if (!recent.length || recent[recent.length - 1].role !== 'user') throw new Error('The question exceeds the available conversation context.');
  return recent;
}
