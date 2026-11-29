import { cn } from '@/lib/cn';
import { Button } from './Button';
import { Icon } from './Icon';

export interface ErrorStateProps {
  title: string;
  detail?: string | null;
  onRetry?: () => void;
  retryLabel?: string;
  compact?: boolean;
  className?: string;
}

/** Standalone error block with a retry action; used for load failures. */
export function ErrorState({ title, detail, onRetry, retryLabel = 'Retry', compact = false, className }: ErrorStateProps) {
  return (
    <div
      className={cn(
        'flex flex-col items-center gap-3 rounded-xl border border-line bg-surface text-center',
        compact ? 'px-4 py-5' : 'px-6 py-8',
        className,
      )}
    >
      <Icon name="alert" size="lg" className="text-danger" />
      <div className="max-w-sm">
        <p className="text-sm font-semibold text-ink">{title}</p>
        {detail !== null && detail !== undefined && detail.length > 0 && (
          <p className="mt-1 text-xs leading-relaxed text-muted">{detail}</p>
        )}
      </div>
      {onRetry !== undefined && (
        <Button size="sm" variant="secondary" onClick={onRetry}>
          <Icon name="refresh" size="sm" />
          {retryLabel}
        </Button>
      )}
    </div>
  );
}
