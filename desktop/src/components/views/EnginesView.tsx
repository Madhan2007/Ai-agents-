import { ShieldCheck, ShieldOff } from 'lucide-react';
import { useJarvis } from '../../context/JarvisContext';
import { formatDateTime } from '../../utils/format';
import { LoadingSkeleton } from '../layout/EmptyState';
import { StatusBadge } from '../layout/StatusBadge';
import { AgentRelay } from '../ui/AgentRelay';
import { SpotlightCard } from '../ui/SpotlightCard';

export function EnginesView() {
  const { snapshot, loading, updateSettings, busyAction } = useJarvis();

  if (loading && !snapshot) return <LoadingSkeleton label="Loading engine status" />;

  const engines = snapshot?.engines ?? [];

  return (
    <div className="space-y-9 py-2">
      <div>
        <h2 className="text-2xl font-semibold tracking-tight text-ink">OpenCode & AGY engine status</h2>
        <p className="mt-1 max-w-[68ch] text-sm text-ink-secondary">
          OpenCode is the primary agent engine; AGY is the backup only after safe reconciliation and budget check.
        </p>
      </div>

      <AgentRelay
        engines={engines}
        quotas={snapshot?.quotas ?? []}
        tasks={snapshot?.tasks ?? []}
      />

      <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
        {engines.map((engine) => {
          const statusTone =
            engine.status === 'ready'
              ? 'ok'
              : engine.status === 'degraded' || engine.status === 'cooldown'
                ? 'warn'
                : engine.status === 'busy'
                  ? 'accent'
                  : 'neutral';
          return (
            <SpotlightCard
              key={engine.id}
              tone={statusTone === 'ok' ? 'ok' : statusTone === 'warn' ? 'warn' : 'accent'}
              className="flex flex-col p-6"
            >
              <div className="flex items-start justify-between gap-3">
                <div>
                  <h3 className="text-base font-semibold text-ink">{engine.name}</h3>
                  <p className="text-xs capitalize text-ink-muted">{engine.role} agent engine</p>
                </div>
                <StatusBadge
                  tone={statusTone}
                  icon={engine.status === 'offline' ? 'offline' : engine.status === 'ready' ? 'check' : 'warn'}
                  label={engine.status}
                />
              </div>

              <p className="mt-3 text-xs leading-relaxed text-ink-secondary">{engine.note}</p>

              <dl className="mt-5 space-y-2 text-xs">
                <div className="flex justify-between gap-2">
                  <dt className="text-ink-muted">Version</dt>
                  <dd className="font-mono text-ink">{engine.version}</dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-ink-muted">OS sandbox gate (E06)</dt>
                  <dd className="flex items-center gap-1 font-medium">
                    {engine.sandbox_verified ? (
                      <>
                        <ShieldCheck className="h-3.5 w-3.5 text-ok" aria-hidden="true" />
                        <span className="text-ok">Verified</span>
                      </>
                    ) : (
                      <>
                        <ShieldOff className="h-3.5 w-3.5 text-warn" aria-hidden="true" />
                        <span className="text-warn">Not verified (writes disabled)</span>
                      </>
                    )}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-ink-muted">Engine session</dt>
                  <dd className="font-mono text-ink">{engine.session_id ?? 'None'}</dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-ink-muted">Last check</dt>
                  <dd className="font-mono tabular-nums text-ink">{formatDateTime(engine.last_probe_at)}</dd>
                </div>
              </dl>

              <div className="mt-5 flex items-center justify-between pt-2">
                <span className="text-xs text-ink-secondary">
                  {engine.enabled ? 'Eligible when healthy' : 'Disabled by owner'}
                </span>
                <button
                  type="button"
                  disabled={busyAction}
                  onClick={() =>
                    void updateSettings(
                      engine.id === 'opencode'
                        ? { opencode_enabled: !engine.enabled }
                        : { agy_backup_enabled: !engine.enabled },
                    )
                  }
                  aria-pressed={engine.enabled}
                  className="rounded-full bg-elevated px-4 py-1.5 text-xs font-medium text-ink transition-colors hover:bg-raised disabled:opacity-50"
                >
                  {engine.enabled ? 'Disable' : 'Enable'}
                </button>
              </div>
            </SpotlightCard>
          );
        })}
      </div>
    </div>
  );
}
