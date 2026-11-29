import { cn } from '@/lib/cn';

/**
 * Brand mark: a restrained nod to the Ghana flag (red / gold / green bands,
 * black star) rendered at any size. Uses theme variables for the container so
 * it stays legible in light and dark mode.
 */
export function BrandMark({ className }: { className?: string }) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 24 24"
      role="img"
      aria-label="Lightworld AI"
      className={cn('h-7 w-7 shrink-0', className)}
    >
      <rect x="1.5" y="3" width="21" height="18" rx="3.5" fill="var(--surface)" stroke="var(--line-strong)" strokeWidth="1" />
      <rect x="3.75" y="5.25" width="16.5" height="4.5" fill="#CE1126" />
      <rect x="3.75" y="9.75" width="16.5" height="4.5" fill="#FCD116" />
      <rect x="3.75" y="14.25" width="16.5" height="4.5" fill="#006B3F" />
      <polygon
        points="12,9.75 12.56,11.23 14.14,11.31 12.9,12.29 13.32,13.82 12,14.25 10.68,13.82 11.1,12.29 9.86,11.31 11.44,11.23"
        fill="#111"
      />
    </svg>
  );
}
