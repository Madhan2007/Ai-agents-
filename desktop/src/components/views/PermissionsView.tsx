import { Check, ShieldAlert, X } from 'lucide-react';
import { useJarvis } from '../../context/JarvisContext';
import { formatDateTime, isExpired, shortId } from '../../utils/format';
import { LoadingSkeleton, StatePanel } from '../layout/EmptyState';
import { StatusBadge } from '../layout/StatusBadge';

export function PermissionsView() {
  const { snapshot, loading, decideApproval, busyAction } = useJarvis();

  if (loading && !snapshot) return <LoadingSkeleton label="Loading permission requests" />;

  const approvals = snapshot?.approvals ?? [];
  const pending = approvals.filter((a) => !a.consumed_at && a.decision === 'pending');
  const resolved = approvals.filter((a) => a.consumed_at || a.decision !== 'pending');

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-lg font-semibold text-ink">Application permission requests</h2>
        <p className="text-xs text-ink-secondary">
          Deny-by-default R0–R3 policy broker. One-time grants are bound to the exact task, effect, target, arguments
          hash, and expiry. Replayed or altered grants are rejected.
        </p>
      </div>

      {/* Policy tier legend */}
      <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
        {[
          { tier: 'R0', desc: 'Read-only, in-scope', cls: 'border-ok/30 bg-ok-soft/30 text-ok' },
          { tier: 'R1', desc: 'Scoped reversible', cls: 'border-info/30 bg-info-soft/30 text-info' },
          { tier: 'R2', desc: 'One-time grant required', cls: 'border-warn/30 bg-warn-soft/30 text-warn' },
          { tier: 'R3', desc: 'Denied in P0', cls: 'border-danger/30 bg-danger-soft/30 text-danger' },
        ].map((item) => (
          <div key={item.tier} className={`rounded-[var(--radius-control)] border px-3 py-2 ${item.cls}`}>
            <span className="font-mono font-semibold">{item.tier}</span>
            <p className="mt-0.5 text-ink-secondary">{item.desc}</p>
          </div>
        ))}
      </div>

      {/* Pending queue */}
      <section className="space-y-3">
        <h3 className="text-sm font-semibold text-ink">Pending review ({pending.length})</h3>
        {pending.length === 0 ? (
          <StatePanel
            variant="empty"
            title="No pending permission requests"
            description="When an R2 operation requires owner authorization, its exact target, diff, and hash will appear here."
          />
        ) : (
          pending.map((grant) => {
            const expired = isExpired(grant.expiry);
            const blocked = grant.policy_tier === 'R3' || expired;
            return (
              <article
                key={grant.grant_id}
                className="rounded-[var(--radius-panel)] border border-warn/40 bg-surface p-5 space-y-4"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <StatusBadge
                        tone={grant.policy_tier === 'R3' ? 'danger' : 'warn'}
                        icon="shield"
                        label={`Tier ${grant.policy_tier}`}
                      />
                      <span className="font-mono text-xs text-ink-muted">
                        Grant {grant.grant_id} · Task {shortId(grant.task_id, 12)}
                      </span>
                      {expired ? <StatusBadge tone="danger" label="Expired" /> : null}
                    </div>
                    <h4 className="mt-2 text-base font-semibold text-ink">{grant.effect_id}</h4>
                    <p className="mt-0.5 text-xs text-ink-secondary">{grant.consequence}</p>
                  </div>

                  <div className="flex gap-2">
                    <button
                      type="button"
                      disabled={busyAction}
                      onClick={() => void decideApproval(grant.grant_id, 'deny')}
                      className="inline-flex items-center gap-1.5 rounded-[var(--radius-control)] border border-danger/50 bg-danger-soft px-3.5 py-2 text-xs font-semibold text-danger hover:bg-danger hover:text-white disabled:opacity-50"
                    >
                      <X className="h-3.5 w-3.5" aria-hidden="true" />
                      Deny
                    </button>
                    <button
                      type="button"
                      disabled={busyAction || blocked}
                      onClick={() => void decideApproval(grant.grant_id, 'approve')}
                      className="inline-flex items-center gap-1.5 rounded-[var(--radius-control)] bg-ok px-3.5 py-2 text-xs font-semibold text-canvas hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      <Check className="h-3.5 w-3.5" aria-hidden="true" />
                      Approve once
                    </button>
                  </div>
                </div>

                <dl className="grid grid-cols-1 gap-2 rounded-[var(--radius-control)] border border-line bg-canvas p-3 text-xs sm:grid-cols-2">
                  <div>
                    <dt className="text-ink-muted">Target</dt>
                    <dd className="mt-0.5 font-mono text-ink break-all">{grant.target}</dd>
                  </div>
                  <div>
                    <dt className="text-ink-muted">Scope</dt>
                    <dd className="mt-0.5 font-mono text-ink">{grant.scope}</dd>
                  </div>
                  <div className="sm:col-span-2">
                    <dt className="text-ink-muted">Canonical arguments SHA-256</dt>
                    <dd className="mt-0.5 font-mono text-[11px] text-ink-secondary break-all">{grant.args_hash}</dd>
                  </div>
                  <div>
                    <dt className="text-ink-muted">Tool</dt>
                    <dd className="mt-0.5 font-mono text-ink">{grant.tool_id}</dd>
                  </div>
                  <div>
                    <dt className="text-ink-muted">Expires</dt>
                    <dd className="mt-0.5 font-mono text-ink">{formatDateTime(grant.expiry)}</dd>
                  </div>
                </dl>

                {grant.diff_preview ? (
                  <div>
                    <p className="mb-1 text-xs font-medium text-ink-secondary">Observed diff preview</p>
                    <pre className="overflow-x-auto rounded-[var(--radius-control)] border border-line bg-canvas p-3 font-mono text-xs leading-relaxed">
                      {grant.diff_preview.split('\n').map((line, i) => {
                        const cls =
                          line.startsWith('+') && !line.startsWith('+++')
                            ? 'text-ok bg-ok-soft/30'
                            : line.startsWith('-') && !line.startsWith('---')
                              ? 'text-danger bg-danger-soft/30'
                              : line.startsWith('@@')
                                ? 'text-accent'
                                : 'text-ink-secondary';
                        return (
                          <div key={i} className={`px-1 ${cls}`}>
                            {line || ' '}
                          </div>
                        );
                      })}
                    </pre>
                  </div>
                ) : null}

                {grant.policy_tier === 'R3' ? (
                  <p className="flex items-center gap-1.5 text-xs text-danger">
                    <ShieldAlert className="h-4 w-4" aria-hidden="true" />
                    R3 operations cannot be approved in P0 release mode.
                  </p>
                ) : null}
              </article>
            );
          })
        )}
      </section>

      {/* Resolved grant ledger */}
      {resolved.length > 0 ? (
        <section className="space-y-3">
          <h3 className="text-sm font-semibold text-ink">Consumed & resolved grants</h3>
          <div className="overflow-x-auto rounded-[var(--radius-panel)] border border-line bg-surface">
            <table className="w-full border-collapse text-left text-xs">
              <thead className="border-b border-line bg-raised text-ink-secondary">
                <tr>
                  <th scope="col" className="px-4 py-2 font-medium">Effect</th>
                  <th scope="col" className="px-3 py-2 font-medium">Target</th>
                  <th scope="col" className="px-3 py-2 font-medium">Tier</th>
                  <th scope="col" className="px-3 py-2 font-medium">Decision</th>
                  <th scope="col" className="px-3 py-2 font-medium">Consumed</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {resolved.map((g) => (
                  <tr key={g.grant_id}>
                    <td className="px-4 py-2.5 font-mono text-ink">{g.effect_id}</td>
                    <td className="px-3 py-2.5 font-mono text-ink-secondary">{g.target}</td>
                    <td className="px-3 py-2.5 font-mono text-ink">{g.policy_tier}</td>
                    <td className="px-3 py-2.5">
                      <StatusBadge
                        tone={g.decision === 'approve' ? 'ok' : 'danger'}
                        icon={g.decision === 'approve' ? 'check' : 'danger'}
                        label={g.decision}
                      />
                    </td>
                    <td className="px-3 py-2.5 font-mono text-ink-muted">{formatDateTime(g.consumed_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}
    </div>
  );
}
