import { AlertTriangle, Inbox, WifiOff } from 'lucide-react';
import type { ReactNode } from 'react';

interface StatePanelProps {
  variant: 'empty' | 'error' | 'offline';
  title: string;
  description: string;
  action?: ReactNode;
}

export function StatePanel({ variant, title, description, action }: StatePanelProps) {
  const Icon = variant === 'error' ? AlertTriangle : variant === 'offline' ? WifiOff : Inbox;
  const iconTone =
    variant === 'error'
      ? 'text-danger'
      : variant === 'offline'
        ? 'text-warn'
        : 'text-ink-muted';

  return (
    <div
      role={variant === 'error' ? 'alert' : 'status'}
      className="flex flex-col items-start justify-center py-12 text-left"
    >
      <div className="flex items-center gap-2.5">
        <Icon className={`h-5 w-5 shrink-0 ${iconTone}`} aria-hidden="true" />
        <h2 className="text-base font-semibold tracking-tight text-ink">{title}</h2>
      </div>
      <p className="mt-2 max-w-[56ch] text-sm leading-relaxed text-ink-secondary">{description}</p>
      {action ? <div className="mt-5">{action}</div> : null}
    </div>
  );
}

export function LoadingSkeleton({ label = 'Loading workspace data' }: { label?: string }) {
  return (
    <div role="status" aria-busy="true" aria-label={label} className="space-y-4 py-4">
      <div className="h-6 w-48 animate-pulse rounded-lg bg-surface" />
      <div className="space-y-3">
        <div className="h-12 w-full animate-pulse rounded-xl bg-surface" />
        <div className="h-12 w-5/6 animate-pulse rounded-xl bg-surface" />
        <div className="h-12 w-3/4 animate-pulse rounded-xl bg-surface" />
      </div>
      <span className="sr-only">{label}</span>
    </div>
  );
}
