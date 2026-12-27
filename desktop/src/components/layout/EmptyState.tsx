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
      ? 'text-danger bg-danger-soft border-danger/30'
      : variant === 'offline'
        ? 'text-warn bg-warn-soft border-warn/30'
        : 'text-ink-secondary bg-raised border-line';

  return (
    <div
      role={variant === 'error' ? 'alert' : 'status'}
      className="flex flex-col items-center justify-center rounded-[var(--radius-panel)] border border-line bg-surface px-6 py-12 text-center"
    >
      <div className={`mb-4 flex h-11 w-11 items-center justify-center rounded-full border ${iconTone}`}>
        <Icon className="h-5 w-5" aria-hidden="true" />
      </div>
      <h2 className="text-base font-semibold text-ink">{title}</h2>
      <p className="mt-1.5 max-w-md text-sm text-ink-secondary">{description}</p>
      {action ? <div className="mt-5">{action}</div> : null}
    </div>
  );
}

export function LoadingSkeleton({ label = 'Loading workspace data' }: { label?: string }) {
  return (
    <div role="status" aria-busy="true" aria-label={label} className="space-y-3">
      <div className="h-8 w-52 animate-pulse rounded-[var(--radius-control)] bg-raised" />
      <div className="h-24 w-full animate-pulse rounded-[var(--radius-panel)] bg-surface border border-line" />
      <div className="h-24 w-full animate-pulse rounded-[var(--radius-panel)] bg-surface border border-line" />
      <span className="sr-only">{label}</span>
    </div>
  );
}
