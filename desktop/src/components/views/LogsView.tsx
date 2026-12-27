import { Search } from 'lucide-react';
import { useMemo, useState } from 'react';
import { useJarvis } from '../../context/JarvisContext';
import type { LogCategory, LogLevel } from '../../types/jarvis';
import { formatTime, shortId } from '../../utils/format';
import { LoadingSkeleton, StatePanel } from '../layout/EmptyState';
import { StatusBadge } from '../layout/StatusBadge';

const CATEGORIES: Array<'all' | LogCategory> = ['all', 'system', 'task', 'security', 'memory', 'voice', 'quota', 'settings'];
const LEVELS: Array<'all' | LogLevel> = ['all', 'info', 'warning', 'error'];

export function LogsView() {
  const { snapshot, loading } = useJarvis();
  const [category, setCategory] = useState<'all' | LogCategory>('all');
  const [level, setLevel] = useState<'all' | LogLevel>('all');
  const [query, setQuery] = useState('');

  const logs = useMemo(() => {
    const all = snapshot?.logs ?? [];
    const q = query.trim().toLowerCase();
    return all.filter((l) => {
      if (category !== 'all' && l.category !== category) return false;
      if (level !== 'all' && l.level !== level) return false;
      if (!q) return true;
      return (
        l.event.toLowerCase().includes(q) ||
        (l.task_id ?? '').toLowerCase().includes(q) ||
        JSON.stringify(l.detail).toLowerCase().includes(q)
      );
    });
  }, [snapshot?.logs, category, level, query]);

  if (loading && !snapshot) return <LoadingSkeleton label="Loading activity logs" />;

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-lg font-semibold text-ink">Activity logs</h2>
        <p className="text-xs text-ink-secondary">
          Redacted structured audit stream. Raw private transcripts, audio buffers, and credentials are excluded.
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <div className="relative min-w-[200px] flex-1">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-ink-muted" aria-hidden="true" />
          <label htmlFor="logs-search" className="sr-only">
            Search logs
          </label>
          <input
            id="logs-search"
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filter by event, task ID, or detail…"
            className="w-full rounded-[var(--radius-control)] border border-line-strong bg-surface py-2 pl-9 pr-3 text-xs text-ink placeholder:text-ink-muted focus:border-accent"
          />
        </div>
        <div className="flex gap-1.5" role="group" aria-label="Filter logs by level">
          {LEVELS.map((lv) => (
            <button
              key={lv}
              type="button"
              aria-pressed={level === lv}
              onClick={() => setLevel(lv)}
              className={`rounded-full border px-2.5 py-1 text-xs capitalize ${
                level === lv
                  ? 'border-accent/40 bg-accent-soft text-accent font-medium'
                  : 'border-line bg-surface text-ink-secondary hover:text-ink'
              }`}
            >
              {lv}
            </button>
          ))}
        </div>
      </div>

      <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filter logs by category">
        {CATEGORIES.map((cat) => (
          <button
            key={cat}
            type="button"
            aria-pressed={category === cat}
            onClick={() => setCategory(cat)}
            className={`rounded-full border px-3 py-1 text-xs capitalize ${
              category === cat
                ? 'border-accent/40 bg-accent-soft text-accent font-medium'
                : 'border-line bg-surface text-ink-secondary hover:text-ink'
            }`}
          >
            {cat}
          </button>
        ))}
      </div>

      {logs.length === 0 ? (
        <StatePanel
          variant="empty"
          title="No log events in this category"
          description="Structured events appear here as tasks, policy checks, and system transitions occur."
        />
      ) : (
        <div className="overflow-x-auto rounded-[var(--radius-panel)] border border-line bg-surface">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="border-b border-line bg-raised text-ink-secondary">
              <tr>
                <th scope="col" className="px-4 py-2.5 font-medium">Time</th>
                <th scope="col" className="px-3 py-2.5 font-medium">Level</th>
                <th scope="col" className="px-3 py-2.5 font-medium">Category</th>
                <th scope="col" className="px-3 py-2.5 font-medium">Event</th>
                <th scope="col" className="px-3 py-2.5 font-medium">Detail</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {logs.map((entry) => {
                const tone = entry.level === 'error' ? 'danger' : entry.level === 'warning' ? 'warn' : 'info';
                return (
                  <tr key={entry.id} className="hover:bg-raised/40">
                    <td className="px-4 py-2.5 font-mono text-ink-muted whitespace-nowrap">
                      {formatTime(entry.timestamp)}
                    </td>
                    <td className="px-3 py-2.5">
                      <StatusBadge tone={tone} label={entry.level} />
                    </td>
                    <td className="px-3 py-2.5 capitalize text-ink-secondary">{entry.category}</td>
                    <td className="px-3 py-2.5 font-mono text-ink">
                      {entry.event}
                      {entry.task_id ? (
                        <span className="ml-2 text-[10px] text-ink-muted">#{shortId(entry.task_id, 14)}</span>
                      ) : null}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-[11px] text-ink-secondary break-all">
                      {Object.entries(entry.detail)
                        .map(([k, v]) => `${k}=${String(v)}`)
                        .join(' ')}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
