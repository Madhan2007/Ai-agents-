import type { ReactNode } from 'react';

export interface PillNavItem<T extends string> {
  id: T;
  label: string;
  badge?: number | null;
  badgeTone?: 'accent' | 'warn';
  icon?: ReactNode;
}

interface PillNavProps<T extends string> {
  items: PillNavItem<T>[];
  activeId: T;
  onSelect: (id: T) => void;
  ariaLabel: string;
  size?: 'sm' | 'md';
  className?: string;
}

/**
 * Open, borderless pill filter bar inspired by Pill Nav
 * (https://reactbits.dev/components/pill-nav, MIT + Commons Clause).
 *
 * Uses pure CSS transitions (no GSAP) with zero outer wrapper box.
 */
export function PillNav<T extends string>({
  items,
  activeId,
  onSelect,
  ariaLabel,
  size = 'sm',
  className = '',
}: PillNavProps<T>) {
  const padClass = size === 'md' ? 'px-3.5 py-1.5 text-xs' : 'px-3 py-1 text-xs';

  return (
    <div
      role="group"
      aria-label={ariaLabel}
      className={`flex flex-wrap items-center gap-1 ${className}`}
    >
      {items.map((item) => {
        const active = item.id === activeId;
        return (
          <button
            key={item.id}
            type="button"
            aria-pressed={active}
            onClick={() => onSelect(item.id)}
            className={`inline-flex items-center gap-1.5 rounded-full transition-colors ${padClass} ${
              active
                ? 'bg-raised font-medium text-ink'
                : 'text-ink-secondary hover:bg-surface hover:text-ink'
            }`}
          >
            {item.icon ? <span className="shrink-0" aria-hidden="true">{item.icon}</span> : null}
            <span className="whitespace-nowrap">{item.label}</span>
            {typeof item.badge === 'number' && item.badge > 0 ? (
              <span
                className={`ml-0.5 inline-flex h-4 min-w-4 items-center justify-center rounded-full px-1 font-mono text-[10px] font-semibold tabular-nums ${
                  item.badgeTone === 'warn'
                    ? 'bg-warn-soft text-warn'
                    : 'bg-accent-soft text-accent'
                }`}
              >
                {item.badge}
              </span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}
