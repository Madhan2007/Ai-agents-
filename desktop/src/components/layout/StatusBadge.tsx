import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Cpu,
  Info,
  Loader2,
  OctagonX,
  ShieldAlert,
  WifiOff,
  XCircle,
} from 'lucide-react';

export type BadgeTone = 'ok' | 'warn' | 'danger' | 'info' | 'neutral' | 'accent';

interface StatusBadgeProps {
  tone: BadgeTone;
  label: string;
  icon?: 'check' | 'warn' | 'danger' | 'clock' | 'info' | 'loading' | 'cpu' | 'offline' | 'shield' | 'stop';
  className?: string;
}

const TONE_CLASSES: Record<BadgeTone, string> = {
  ok: 'bg-ok-soft text-ok border-ok/30',
  warn: 'bg-warn-soft text-warn border-warn/30',
  danger: 'bg-danger-soft text-danger border-danger/35',
  info: 'bg-info-soft text-info border-info/30',
  accent: 'bg-accent-soft text-accent border-accent/30',
  neutral: 'bg-raised text-ink-secondary border-line-strong',
};

function renderIcon(icon?: StatusBadgeProps['icon']) {
  const cls = 'h-3.5 w-3.5 shrink-0';
  switch (icon) {
    case 'check':
      return <CheckCircle2 className={cls} aria-hidden="true" />;
    case 'warn':
      return <AlertTriangle className={cls} aria-hidden="true" />;
    case 'danger':
      return <XCircle className={cls} aria-hidden="true" />;
    case 'clock':
      return <Clock className={cls} aria-hidden="true" />;
    case 'loading':
      return <Loader2 className={`${cls} animate-spin`} aria-hidden="true" />;
    case 'cpu':
      return <Cpu className={cls} aria-hidden="true" />;
    case 'offline':
      return <WifiOff className={cls} aria-hidden="true" />;
    case 'shield':
      return <ShieldAlert className={cls} aria-hidden="true" />;
    case 'stop':
      return <OctagonX className={cls} aria-hidden="true" />;
    case 'info':
      return <Info className={cls} aria-hidden="true" />;
    default:
      return null;
  }
}

export function StatusBadge({ tone, label, icon, className = '' }: StatusBadgeProps) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap ${TONE_CLASSES[tone]} ${className}`}
    >
      {renderIcon(icon)}
      <span>{label}</span>
    </span>
  );
}

export function routeTone(route: string): BadgeTone {
  switch (route) {
    case 'local':
      return 'ok';
    case 'opencode':
      return 'accent';
    case 'agy':
      return 'info';
    case 'groq':
    case 'openrouter':
    case 'gemini':
      return 'warn';
    default:
      return 'neutral';
  }
}

export function taskStatusBadge(status: string): { tone: BadgeTone; icon: StatusBadgeProps['icon'] } {
  switch (status) {
    case 'COMPLETED':
    case 'OK':
      return { tone: 'ok', icon: 'check' };
    case 'RUNNING':
    case 'VERIFYING':
      return { tone: 'accent', icon: 'loading' };
    case 'WAITING_APPROVAL':
    case 'WAITING_INPUT':
    case 'PAUSED_QUOTA':
    case 'RECONCILING':
      return { tone: 'warn', icon: 'clock' };
    case 'FAILED':
    case 'DENIED':
      return { tone: 'danger', icon: 'danger' };
    case 'CANCELLED':
    case 'CANCELLING':
      return { tone: 'danger', icon: 'stop' };
    default:
      return { tone: 'neutral', icon: 'info' };
  }
}
