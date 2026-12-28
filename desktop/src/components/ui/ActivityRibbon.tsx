import { useMemo, useState, type KeyboardEvent, type MouseEvent } from 'react';
import { formatTime } from '../../utils/format';

export interface ActivityRibbonSample {
  timestamp: string;
  label?: string;
}

interface ActivityRibbonProps {
  title: string;
  unitLabel: string;
  samples: ActivityRibbonSample[];
  bucketCount?: number;
}

interface RibbonBucket {
  startMs: number;
  endMs: number;
  count: number;
  timestampIso: string;
}

/**
 * Borderless interactive time-series ribbon inspired by Activity Ribbon
 * (https://reactbits.dev/micro/activity-ribbon, MIT + Commons Clause).
 *
 * Strictly aggregates real timestamps — never fabricates points.
 */
export function ActivityRibbon({ title, unitLabel, samples, bucketCount = 12 }: ActivityRibbonProps) {
  const buckets = useMemo<RibbonBucket[]>(() => {
    const times = samples
      .map((s) => new Date(s.timestamp).getTime())
      .filter((t) => Number.isFinite(t))
      .sort((a, b) => a - b);

    if (times.length < 2) return [];
    const min = times[0];
    const max = times[times.length - 1];
    const span = Math.max(60_000, max - min);
    const step = span / bucketCount;

    const out: RibbonBucket[] = Array.from({ length: bucketCount }, (_, i) => {
      const startMs = min + i * step;
      const endMs = i === bucketCount - 1 ? max + 1 : startMs + step;
      return {
        startMs,
        endMs,
        count: 0,
        timestampIso: new Date(startMs).toISOString(),
      };
    });

    for (const t of times) {
      const idx = Math.min(bucketCount - 1, Math.max(0, Math.floor((t - min) / step)));
      out[idx].count += 1;
    }
    return out;
  }, [samples, bucketCount]);

  const [selectedIdx, setSelectedIdx] = useState<number | null>(null);

  if (buckets.length === 0) {
    return (
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-ink-muted">
        <span className="font-medium text-ink-secondary">{title}</span>
        <span>Not enough timestamped records yet to plot activity ({samples.length} total).</span>
      </div>
    );
  }

  const maxCount = Math.max(1, ...buckets.map((b) => b.count));
  const activeIndex = selectedIdx !== null && selectedIdx < buckets.length ? selectedIdx : buckets.length - 1;
  const active = buckets[activeIndex];
  const prev = activeIndex > 0 ? buckets[activeIndex - 1] : null;
  const delta = prev ? active.count - prev.count : null;

  const width = 480;
  const height = 52;
  const padX = 4;
  const padY = 6;
  const innerW = width - padX * 2;
  const innerH = height - padY * 2;

  const pointX = (i: number) => padX + (i / Math.max(1, buckets.length - 1)) * innerW;
  const pointY = (count: number) => padY + innerH - (count / maxCount) * innerH;

  const linePath = buckets
    .map((b, i) => `${i === 0 ? 'M' : 'L'} ${pointX(i).toFixed(1)} ${pointY(b.count).toFixed(1)}`)
    .join(' ');
  const areaPath = `${linePath} L ${pointX(buckets.length - 1).toFixed(1)} ${(height - padY).toFixed(1)} L ${pointX(0).toFixed(1)} ${(height - padY).toFixed(1)} Z`;

  const handleMouseMove = (e: MouseEvent<SVGSVGElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const ratio = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width));
    const idx = Math.round(ratio * (buckets.length - 1));
    setSelectedIdx(idx);
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === 'ArrowRight') {
      e.preventDefault();
      setSelectedIdx((prevIdx) => Math.min(buckets.length - 1, (prevIdx ?? buckets.length - 1) + 1));
    } else if (e.key === 'ArrowLeft') {
      e.preventDefault();
      setSelectedIdx((prevIdx) => Math.max(0, (prevIdx ?? buckets.length - 1) - 1));
    }
  };

  return (
    <div
      tabIndex={0}
      onKeyDown={handleKeyDown}
      role="group"
      aria-label={`${title}. Use Left and Right arrow keys to inspect timestamp buckets.`}
      className="rounded-xl py-2 focus:outline-2 focus:outline-accent"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-2 text-xs">
        <span className="font-medium text-ink-secondary">{title}</span>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 font-mono text-[11px] tabular-nums">
          <span className="text-ink-muted">{formatTime(active.timestampIso)}</span>
          <span className="font-semibold text-ink">
            {active.count} {unitLabel}
          </span>
          {delta !== null ? (
            <span className={delta > 0 ? 'text-accent' : delta < 0 ? 'text-warn' : 'text-ink-muted'}>
              {delta > 0 ? `+${delta}` : delta} vs prev
            </span>
          ) : null}
        </div>
      </div>

      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="mt-2 h-13 w-full cursor-crosshair select-none"
        onMouseMove={handleMouseMove}
        onMouseLeave={() => setSelectedIdx(null)}
        aria-hidden="true"
      >
        <path d={areaPath} className="fill-accent-soft" />
        <path d={linePath} fill="none" strokeWidth="1.75" strokeLinejoin="round" className="stroke-accent" />
        <line
          x1={pointX(activeIndex)}
          y1={padY}
          x2={pointX(activeIndex)}
          y2={height - padY}
          strokeWidth="1"
          strokeDasharray="3 3"
          className="stroke-accent/60"
        />
        <circle
          cx={pointX(activeIndex)}
          cy={pointY(active.count)}
          r="3.5"
          className="fill-accent stroke-canvas"
          strokeWidth="2"
        />
      </svg>
    </div>
  );
}
