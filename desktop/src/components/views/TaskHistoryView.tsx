import { Search } from 'lucide-react';
import { useMemo, useState } from 'react';
import { useJarvis } from '../../context/JarvisContext';
import type { TaskStatus } from '../../types/jarvis';
import { formatDateTime, shortId } from '../../utils/format';
import { LoadingSkeleton, StatePanel } from '../layout/EmptyState';
import { routeTone, StatusBadge, taskStatusBadge } from '../layout/StatusBadge';

const STATUS_FILTERS: Array<'ALL' | TaskStatus> = ['ALL', 'COMPLETED', 'RUNNING', 'WAITING_APPROVAL', 'FAILED', 'CANCELLED'];

export function TaskHistoryView() {
  const { snapshot, loading } = useJarvis();
  const [query, setQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<'ALL' | TaskStatus>('ALL');
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const tasks = useMemo(() => snapshot?.tasks ?? [], [snapshot?.tasks]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return [...tasks]
      .filter((t) => {
        if (statusFilter !== 'ALL' && t.status !== statusFilter) return false;
        if (!q) return true;
        return (
          t.request_ref.toLowerCase().includes(q) ||
          t.id.toLowerCase().includes(q) ||
          t.route.toLowerCase().includes(q)
        );
      })
      .sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime());
  }, [tasks, query, statusFilter]);

  const selected = filtered.find((t) => t.id === selectedId) ?? filtered[0] ?? null;

  if (loading && !snapshot) return <LoadingSkeleton label="Loading task history" />;

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-lg font-semibold text-ink">Task history</h2>
        <p className="text-xs text-ink-secondary">
          Durable task ledger with stable task IDs, routes, policy tiers, and observed outcomes.
        </p>
      </div>

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-3">
        <div className="relative min-w-[220px] flex-1">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-ink-muted" aria-hidden="true" />
          <label htmlFor="history-search" className="sr-only">
            Search tasks
          </label>
          <input
            id="history-search"
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filter by request, ID, or route…"
            className="w-full rounded-[var(--radius-control)] border border-line-strong bg-surface py-2 pl-9 pr-3 text-sm text-ink placeholder:text-ink-muted focus:border-accent"
          />
        </div>
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filter by task status">
          {STATUS_FILTERS.map((st) => (
            <button
              key={st}
              type="button"
              aria-pressed={statusFilter === st}
              onClick={() => setStatusFilter(st)}
              className={`rounded-full border px-2.5 py-1 text-xs transition-colors ${
                statusFilter === st
                  ? 'border-accent/40 bg-accent-soft text-accent font-medium'
                  : 'border-line bg-surface text-ink-secondary hover:border-line-strong hover:text-ink'
              }`}
            >
              {st === 'ALL' ? 'All' : st.replace('_', ' ')}
            </button>
          ))}
        </div>
      </div>

      {filtered.length === 0 ? (
        <StatePanel
          variant="empty"
          title="No matching tasks"
          description="Adjust your search query or status filter to see recorded tasks."
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <div className="overflow-x-auto rounded-[var(--radius-panel)] border border-line bg-surface lg:col-span-2">
            <table className="w-full border-collapse text-left text-sm">
              <thead className="border-b border-line bg-raised text-xs text-ink-secondary">
                <tr>
                  <th scope="col" className="px-4 py-2.5 font-medium">Request</th>
                  <th scope="col" className="px-3 py-2.5 font-medium">Status</th>
                  <th scope="col" className="px-3 py-2.5 font-medium">Route</th>
                  <th scope="col" className="px-3 py-2.5 font-medium">Updated</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {filtered.map((task) => {
                  const badge = taskStatusBadge(task.status);
                  const isSel = selected?.id === task.id;
                  return (
                    <tr
                      key={task.id}
                      onClick={() => setSelectedId(task.id)}
                      className={`cursor-pointer border-l-2 transition-colors ${
                        isSel ? 'border-l-accent bg-accent-soft/60' : 'border-l-transparent hover:bg-raised/60'
                      }`}
                    >
                      <td className="px-4 py-3">
                        <button
                          type="button"
                          onClick={() => setSelectedId(task.id)}
                          className="text-left font-medium text-ink hover:text-accent"
                        >
                          <span className="line-clamp-1">{task.request_ref}</span>
                          <span className="mt-0.5 block font-mono text-[11px] font-normal text-ink-muted">
                            {shortId(task.id, 12)} · {task.source}
                          </span>
                        </button>
                      </td>
                      <td className="px-3 py-3">
                        <StatusBadge tone={badge.tone} icon={badge.icon} label={task.status} />
                      </td>
                      <td className="px-3 py-3">
                        <StatusBadge tone={routeTone(task.route)} label={task.route} />
                      </td>
                      <td className="px-3 py-3 font-mono text-xs text-ink-muted whitespace-nowrap">
                        {formatDateTime(task.updated_at)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {/* Detail inspector */}
          {selected ? (
            <aside className="rounded-[var(--radius-panel)] border border-line bg-surface p-4" aria-label="Selected task details">
              <p className="text-xs font-medium text-ink-muted">Task receipt</p>
              <h3 className="mt-1 text-sm font-semibold text-ink">{selected.request_ref}</h3>
              {selected.summary ? <p className="mt-2 text-xs leading-relaxed text-ink-secondary">{selected.summary}</p> : null}

              <dl className="mt-4 space-y-2 border-t border-line pt-3 text-xs">
                <div className="flex justify-between gap-2">
                  <dt className="text-ink-muted">Task ID</dt>
                  <dd className="font-mono text-ink break-all text-right">{selected.id}</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-ink-muted">Policy tier</dt>
                  <dd className="font-mono text-ink">{selected.policy_tier}</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-ink-muted">Outcome</dt>
                  <dd className="font-mono text-ink">{selected.outcome ?? 'Pending'}</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-ink-muted">Version</dt>
                  <dd className="font-mono tabular-nums text-ink">{selected.version}</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-ink-muted">Latency</dt>
                  <dd className="font-mono tabular-nums text-ink">
                    {typeof selected.elapsed_ms === 'number' ? `${selected.elapsed_ms} ms` : '—'}
                  </dd>
                </div>
              </dl>

              <div className="mt-4 border-t border-line pt-3">
                <p className="mb-2 text-xs font-medium text-ink-muted">Recorded steps</p>
                <ul className="space-y-1.5 text-xs">
                  {selected.steps.map((s, i) => (
                    <li key={i} className="flex items-center justify-between gap-2">
                      <span className="text-ink-secondary">{s.label}</span>
                      <span
                        className={`font-mono text-[11px] uppercase ${
                          s.status === 'done'
                            ? 'text-ok'
                            : s.status === 'active'
                              ? 'text-accent'
                              : s.status === 'denied' || s.status === 'failed' || s.status === 'cancelled'
                                ? 'text-danger'
                                : 'text-ink-muted'
                        }`}
                      >
                        {s.status}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            </aside>
          ) : null}
        </div>
      )}
    </div>
  );
}
