import { useState, type MouseEvent, type ReactNode } from 'react';

interface SpotlightCardProps {
  children: ReactNode;
  className?: string;
  tone?: 'accent' | 'warn' | 'ok' | 'neutral';
  as?: 'section' | 'div' | 'article';
}

const SPOTLIGHT_RGBA: Record<NonNullable<SpotlightCardProps['tone']>, string> = {
  accent: 'rgba(29, 78, 110, 0.055)',
  warn: 'rgba(140, 82, 0, 0.065)',
  ok: 'rgba(27, 107, 74, 0.055)',
  neutral: 'rgba(23, 23, 23, 0.035)',
};

/**
 * Borderless tonal pointer-tracking surface inspired by Spotlight Card
 * (https://reactbits.dev/components/spotlight-card, MIT + Commons Clause).
 *
 * Uses open soft tinting instead of bordered card outlines and disables
 * pointer glow under prefers-reduced-motion.
 */
export function SpotlightCard({
  children,
  className = '',
  tone = 'accent',
  as = 'section',
}: SpotlightCardProps) {
  const [coords, setCoords] = useState<{ x: number; y: number; active: boolean }>({
    x: 0,
    y: 0,
    active: false,
  });

  const handleMove = (e: MouseEvent<HTMLElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    setCoords({
      x: e.clientX - rect.left,
      y: e.clientY - rect.top,
      active: true,
    });
  };

  const handleLeave = () => {
    setCoords((prev) => ({ ...prev, active: false }));
  };

  const Tag = as;

  return (
    <Tag
      onMouseMove={handleMove}
      onMouseLeave={handleLeave}
      className={`relative overflow-hidden rounded-2xl bg-surface/75 transition-colors hover:bg-surface ${className}`}
    >
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 transition-opacity duration-200 motion-reduce:hidden"
        style={{
          opacity: coords.active ? 1 : 0,
          background: `radial-gradient(300px circle at ${coords.x}px ${coords.y}px, ${SPOTLIGHT_RGBA[tone]}, transparent 70%)`,
        }}
      />
      <div className="relative z-10">{children}</div>
    </Tag>
  );
}
