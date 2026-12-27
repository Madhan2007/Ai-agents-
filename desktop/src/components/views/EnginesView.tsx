import { Cpu, ShieldCheck, ShieldOff } from 'lucide-react';
import { useJarvis } from '../../context/JarvisContext';
import { formatDateTime } from '../../utils/format';
import { LoadingSkeleton } from '../layout/EmptyState';
import { StatusBadge } from '../layout/StatusBadge';

export function EnginesView() {
  const { snapshot, loading, updateSettings, busyAction } = useJarvis();

  if (loading && !snapshot) return <LoadingSkeleton label="Loading engine status" />;

  const engines = snapshot?.engines ?? [];

  return (
    <div className="space-y-5">
      <div>
        <h2 className="text-lg font-semibold text-ink">OpenCode & AGY engine status</h2>
        <p className="text-xs text-ink-secondary">
          OpenCode is the primary agent engine; AGY is the backup only after safe reconciliation and budget check.
          Sessions are isolated per engine and never cross-resumed.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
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
            <section
              key={engine.id}
              className="flex flex-col rounded-[var(--radius-panel)] border border-line bg-surface p-5"
            >
              <div className="flex items-start justify-between gap-3">
                <div className="flex items-center gap-3">
                  <span className="flex h-10 w-10 items-center justify-center rounded-[var(--radius-control)] border border-line-strong bg-raised text-accent">
                    <Cpu className="h-5 w-5" aria-hidden="true" />
                  </span>
                  <div>
                    <h3 className="text-base font-semibold text-ink">{engine.name}</h3>
                    <p className="text-xs text-ink-muted capitalize">{engine.role} agent engine</p>
                  </div>
                </div>
                <StatusBadge
                  tone={statusTone}
                  icon={engine.status === 'offline' ? 'offline' : engine.status === 'ready' ? 'check' : 'warn'}
                  label={engine.status}
                />
              </div>

              <p className="mt-3 text-xs leading-relaxed text-ink-secondary">{engine.note}</p>

              <dl className="mt-4 space-y-2 border-t border-line pt-3 text-xs">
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
                  <dd className="font-mono text-ink">{formatDateTime(engine.last_probe_at)}</dd>
                </div>
              </dl>

              <div className="mt-4 flex flex-wrap gap-1.5">
                {engine.capabilities.map((cap) => (
                  <span
                    key={cap}
                    className="rounded-md border border-line bg-canvas px-2 py-0.5 font-mono text-[11px] text-ink-secondary"
                  >
                    {cap}
                  </span>
                ))}
              </div>

              <div className="mt-5 flex items-center justify-between border-t border-line pt-3">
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
                  className="rounded-[var(--radius-control)] border border-line-strong bg-raised px-3 py-1.5 text-xs font-medium text-ink hover:border-accent/50 disabled:opacity-50"
                >
                  {engine.enabled ? 'Disable' : 'Enable'}
                </button>
              </div>
            </section>
          );
        })}
      </div>

      {/* Explicit routing rule summary */}
      <section className="rounded-[var(--radius-panel)] border border-line bg-surface p-4 text-xs text-ink-secondary">
        <h3 className="font-semibold text-ink">Routing discipline</h3>
        <p className="mt-1 leading-relaxed">
          Deterministic local commands bypass all engines. Eligible agent tasks call OpenCode once (no same-provider retry).
          AGY activates only on eligible primary failure after receipts are reconciled and backup budget permits.
          Auxiliary APIs (Groq, OpenRouter, Gemini) remain a separate path and never cascade into agent engines.
        </p>
      </section>
    </div>
  );
}
