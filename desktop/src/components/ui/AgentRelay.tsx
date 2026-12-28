import { useState } from 'react';
import type { EngineStatus, QuotaProvider, Route, TaskRecord } from '../../types/jarvis';

interface AgentRelayProps {
  engines: EngineStatus[];
  quotas: QuotaProvider[];
  tasks: TaskRecord[];
  activeRoute?: Route | null;
  compact?: boolean;
}

interface RelayNode {
  id: 'local' | 'opencode' | 'agy' | 'auxiliary';
  label: string;
  sublabel: string;
  status: string;
  tone: 'ok' | 'warn' | 'accent' | 'neutral';
  taskCount: number;
  detail: string;
  x: number;
  y: number;
}

/**
 * Open, borderless routing flow inspired by Agent Relay
 * (https://reactbits.dev/micro/agent-relay, MIT + Commons Clause).
 *
 * Strictly driven by real snapshot engines, quotas, and task counts.
 */
export function AgentRelay({ engines, quotas, tasks, activeRoute = null, compact = false }: AgentRelayProps) {
  const opencode = engines.find((e) => e.id === 'opencode');
  const agy = engines.find((e) => e.id === 'agy');
  const enabledAux = quotas.filter((q) => q.enabled);

  const countFor = (routes: Route[]) => tasks.filter((t) => routes.includes(t.route)).length;

  const nodes: RelayNode[] = [
    {
      id: 'local',
      label: 'Local deterministic',
      sublabel: '0 external calls',
      status: 'active',
      tone: 'ok',
      taskCount: countFor(['local']),
      detail: 'Handles time, status, notes, and policy denials directly offline without invoking any agent or API.',
      x: 240,
      y: 34,
    },
    {
      id: 'opencode',
      label: 'OpenCode',
      sublabel: 'Primary agent',
      status: opencode?.enabled === false ? 'disabled' : opencode?.status ?? 'offline',
      tone: opencode?.status === 'ready' ? 'ok' : opencode?.status === 'degraded' || opencode?.status === 'cooldown' ? 'warn' : 'neutral',
      taskCount: countFor(['opencode']),
      detail: opencode?.note ?? 'OpenCode status unavailable.',
      x: 240,
      y: 92,
    },
    {
      id: 'agy',
      label: 'AGY',
      sublabel: 'Backup agent',
      status: agy?.enabled === false ? 'disabled' : agy?.status ?? 'offline',
      tone: agy?.status === 'ready' ? 'ok' : agy?.status === 'degraded' || agy?.status === 'cooldown' ? 'warn' : 'neutral',
      taskCount: countFor(['agy']),
      detail: agy?.note ?? 'AGY backup engages only after safe reconciliation and budget check.',
      x: 240,
      y: 150,
    },
    {
      id: 'auxiliary',
      label: 'Auxiliary APIs',
      sublabel: 'Groq → OpenRouter → Gemini',
      status: enabledAux.length > 0 ? `${enabledAux.length} enabled` : 'disabled',
      tone: enabledAux.length > 0 ? 'warn' : 'neutral',
      taskCount: countFor(['groq', 'openrouter', 'gemini']),
      detail:
        enabledAux.length > 0
          ? 'Separate lightweight text path. Paid overage stays blocked by default.'
          : 'Disabled by default (P0). Separate path; never cascades into agent engines.',
      x: 240,
      y: 208,
    },
  ];

  const defaultSelected =
    activeRoute === 'opencode'
      ? 'opencode'
      : activeRoute === 'agy'
        ? 'agy'
        : activeRoute === 'groq' || activeRoute === 'openrouter' || activeRoute === 'gemini'
          ? 'auxiliary'
          : 'local';

  const [selectedId, setSelectedId] = useState<RelayNode['id']>(defaultSelected);
  const selected = nodes.find((n) => n.id === selectedId) ?? nodes[0];

  const isHighlighted = (nodeId: RelayNode['id']) => {
    if (selectedId === nodeId) return true;
    if (activeRoute === 'local' && nodeId === 'local') return true;
    if (activeRoute === 'opencode' && nodeId === 'opencode') return true;
    if (activeRoute === 'agy' && nodeId === 'agy') return true;
    if ((activeRoute === 'groq' || activeRoute === 'openrouter' || activeRoute === 'gemini') && nodeId === 'auxiliary') {
      return true;
    }
    return false;
  };

  const dotClass = (tone: RelayNode['tone']) =>
    tone === 'ok'
      ? 'bg-ok'
      : tone === 'warn'
        ? 'bg-warn'
        : tone === 'accent'
          ? 'bg-accent'
          : 'bg-ink-muted/60';

  if (compact) {
    return (
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2 pt-3 text-xs" aria-label="Observed routing paths">
        <span className="text-ink-muted">Observed routes</span>
        {nodes.map((node) => (
          <span
            key={node.id}
            className={`inline-flex items-center gap-1.5 ${
              isHighlighted(node.id) ? 'font-medium text-ink' : 'text-ink-secondary'
            }`}
          >
            <span className={`h-1.5 w-1.5 rounded-full ${dotClass(node.tone)}`} aria-hidden="true" />
            <span>{node.label}</span>
            <span className="font-mono text-[11px] tabular-nums text-ink-muted">{node.taskCount}</span>
          </span>
        ))}
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-ink">Observed routing topology</h3>
          <p className="mt-0.5 text-xs text-ink-secondary">
            Live counts from recorded tasks and current engine/quota state.
          </p>
        </div>
        <span className="font-mono text-xs tabular-nums text-ink-muted">
          {tasks.length} recorded task{tasks.length === 1 ? '' : 's'}
        </span>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-5">
        <div className="lg:col-span-3">
          <svg
            viewBox="0 0 420 242"
            className="h-auto w-full"
            role="img"
            aria-label="JARVIS routing diagram linking incoming requests to Local deterministic, OpenCode, AGY, and Auxiliary APIs"
          >
            <rect x="4" y="100" width="108" height="42" rx="12" className="fill-surface" />
            <text x="58" y="118" textAnchor="middle" className="fill-ink text-[11px] font-semibold">
              Policy router
            </text>
            <text x="58" y="133" textAnchor="middle" className="fill-ink-muted text-[9px]" style={{ fontFamily: 'var(--font-mono)' }}>
              R0–R3 gated
            </text>

            {nodes.map((node) => {
              const active = isHighlighted(node.id);
              return (
                <path
                  key={`path-${node.id}`}
                  d={`M 112 121 C 156 121, 156 ${node.y}, 198 ${node.y}`}
                  fill="none"
                  strokeWidth={active ? 2 : 1.25}
                  strokeDasharray={node.status === 'disabled' || node.status === 'offline' ? '4 4' : undefined}
                  className={`${active ? 'stroke-accent' : 'stroke-line-strong'} transition-colors`}
                />
              );
            })}

            {nodes.map((node) => {
              const active = selectedId === node.id;
              return (
                <g key={node.id} transform={`translate(198, ${node.y - 21})`}>
                  <rect
                    width="216"
                    height="42"
                    rx="12"
                    className={active ? 'fill-accent-soft' : 'fill-surface/80 hover:fill-surface'}
                    style={{ cursor: 'pointer' }}
                    onClick={() => setSelectedId(node.id)}
                  />
                  <text
                    x="14"
                    y="18"
                    className="fill-ink text-[11px] font-semibold"
                    style={{ pointerEvents: 'none' }}
                  >
                    {node.label}
                  </text>
                  <text
                    x="14"
                    y="32"
                    className="fill-ink-muted text-[9px]"
                    style={{ pointerEvents: 'none', fontFamily: 'var(--font-mono)' }}
                  >
                    {node.status}
                  </text>
                  <text
                    x="202"
                    y="24"
                    textAnchor="end"
                    className="fill-ink-secondary text-[11px] font-semibold tabular-nums"
                    style={{ pointerEvents: 'none', fontFamily: 'var(--font-mono)' }}
                  >
                    {node.taskCount}
                  </text>
                </g>
              );
            })}
          </svg>

          <div className="mt-3 flex flex-wrap gap-1.5" role="group" aria-label="Select routing path">
            {nodes.map((node) => (
              <button
                key={node.id}
                type="button"
                aria-pressed={selectedId === node.id}
                onClick={() => setSelectedId(node.id)}
                className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs transition-colors ${
                  selectedId === node.id
                    ? 'bg-raised font-medium text-ink'
                    : 'text-ink-secondary hover:bg-surface hover:text-ink'
                }`}
              >
                <span className={`h-1.5 w-1.5 rounded-full ${dotClass(node.tone)}`} aria-hidden="true" />
                {node.label}
              </button>
            ))}
          </div>
        </div>

        <div className="flex flex-col justify-center space-y-2.5 py-2 lg:col-span-2 lg:pl-4">
          <div className="flex items-center gap-2">
            <span className={`h-2 w-2 rounded-full ${dotClass(selected.tone)}`} aria-hidden="true" />
            <h4 className="text-sm font-semibold text-ink">{selected.label}</h4>
          </div>
          <p className="text-xs text-ink-muted">{selected.sublabel}</p>
          <p className="text-xs leading-relaxed text-ink-secondary">{selected.detail}</p>
          <dl className="flex gap-8 pt-2 text-xs">
            <div>
              <dt className="text-ink-muted">State</dt>
              <dd className="mt-0.5 font-mono text-ink">{selected.status}</dd>
            </div>
            <div>
              <dt className="text-ink-muted">Recorded tasks</dt>
              <dd className="mt-0.5 font-mono tabular-nums text-ink">{selected.taskCount}</dd>
            </div>
          </dl>
        </div>
      </div>
    </div>
  );
}
