import { useJarvis } from '../../context/JarvisContext';
import { formatDateTime } from '../../utils/format';
import { LoadingSkeleton, StatePanel } from '../layout/EmptyState';
import { StatusBadge } from '../layout/StatusBadge';
import { AgentGateCard } from '../ui/AgentGateCard';

export function PermissionsView() {
  const { snapshot, loading, decideApproval, busyAction } = useJarvis();

  if (loading && !snapshot) return <LoadingSkeleton label="Loading permission requests" />;

  const approvals = snapshot?.approvals ?? [];
  const pending = approvals.filter((a) => !a.consumed_at && a.decision === 'pending');
  const resolved = approvals.filter((a) => a.consumed_at || a.decision !== 'pending');

  return (
    <div className="space-y-8 py-2">
      <div>
        <h2 className="text-2xl font-semibold tracking-tight text-ink">Application permission requests</h2>
        <p className="mt-1 max-w-[68ch] text-sm text-ink-secondary">
          Deny-by-default R0–R3 policy broker. One-time grants bind to the exact task, effect, target, hash, and expiry.
        </p>
      </div>

      <dl className="flex flex-wrap gap-x-8 gap-y-2 text-xs">
        {[
          { tier: 'R0', desc: 'Read-only, in-scope', cls: 'text-ok' },
          { tier: 'R1', desc: 'Scoped reversible', cls: 'text-info' },
          { tier: 'R2', desc: 'One-time grant required', cls: 'text-warn' },
          { tier: 'R3', desc: 'Denied in P0', cls: 'text-danger' },
        ].map((item) => (
          <div key={item.tier} className="flex items-baseline gap-2">
            <dt className={`font-mono font-semibold ${item.cls}`}>{item.tier}</dt>
            <dd className="text-ink-secondary">{item.desc}</dd>
          </div>
        ))}
      </dl>

      <section className="space-y-4">
        <h3 className="text-sm font-semibold text-ink">Pending review ({pending.length})</h3>
        {pending.length === 0 ? (
          <StatePanel
            variant="empty"
            title="No pending permission requests"
            description="When an R2 operation requires owner authorization, its exact target, diff, and hash will appear here."
          />
        ) : (
          pending.map((grant) => (
            <AgentGateCard
              key={grant.grant_id}
              grant={grant}
              busy={busyAction}
              onDecide={decideApproval}
            />
          ))
        )}
      </section>

      {resolved.length > 0 ? (
        <section className="space-y-3">
          <h3 className="text-sm font-semibold text-ink">Consumed & resolved grants</h3>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead className="border-b border-line text-ink-muted">
                <tr>
                  <th scope="col" className="py-2.5 pr-3 font-medium">Effect</th>
                  <th scope="col" className="px-3 py-2.5 font-medium">Target</th>
                  <th scope="col" className="px-3 py-2.5 font-medium">Tier</th>
                  <th scope="col" className="px-3 py-2.5 font-medium">Decision</th>
                  <th scope="col" className="py-2.5 pl-3 font-medium">Consumed</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {resolved.map((g) => (
                  <tr key={g.grant_id} className="hover:bg-surface/50">
                    <td className="py-2.5 pr-3 font-mono text-ink">{g.effect_id}</td>
                    <td className="px-3 py-2.5 font-mono text-ink-secondary">{g.target}</td>
                    <td className="px-3 py-2.5 font-mono text-ink">{g.policy_tier}</td>
                    <td className="px-3 py-2.5">
                      <StatusBadge
                        tone={g.decision === 'approve' ? 'ok' : 'danger'}
                        icon={g.decision === 'approve' ? 'check' : 'danger'}
                        label={g.decision}
                      />
                    </td>
                    <td className="py-2.5 pl-3 font-mono tabular-nums text-ink-muted">{formatDateTime(g.consumed_at)}</td>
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
