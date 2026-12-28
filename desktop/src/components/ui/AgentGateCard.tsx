import { Check, ChevronDown, ChevronUp, ShieldAlert, X } from 'lucide-react';
import { useState } from 'react';
import type { ApprovalGrant } from '../../types/jarvis';
import { formatDateTime, isExpired, shortId } from '../../utils/format';
import { StatusBadge } from '../layout/StatusBadge';

interface AgentGateCardProps {
  grant: ApprovalGrant;
  busy: boolean;
  onDecide: (grantId: string, decision: 'approve' | 'deny') => Promise<void>;
}

/**
 * Calm, borderless human-in-the-loop approval sheet inspired by Agent Gate
 * (https://reactbits.dev/micro/agent-gate, MIT + Commons Clause).
 *
 * Uses only real ApprovalGrant fields and bound read-only scopes — never
 * fabricates selectable permissions or weakens R0-R3 deny-by-default gating.
 */
export function AgentGateCard({ grant, busy, onDecide }: AgentGateCardProps) {
  const [detailsOpen, setDetailsOpen] = useState(true);
  const expired = isExpired(grant.expiry);
  const isR3 = grant.policy_tier === 'R3';
  const blocked = isR3 || expired;

  return (
    <article
      className={`rounded-2xl p-6 ${
        isR3 ? 'bg-danger-soft/70' : 'bg-warn-soft/70'
      }`}
    >
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <StatusBadge
              tone={isR3 ? 'danger' : 'warn'}
              icon="shield"
              label={`Tier ${grant.policy_tier}`}
            />
            <span className="font-mono text-[11px] text-ink-muted">
              Grant {grant.grant_id} / Task {shortId(grant.task_id, 12)}
            </span>
            {expired ? <StatusBadge tone="danger" label="Expired" /> : null}
          </div>
          <h4 className="mt-2 text-base font-semibold text-ink">{grant.effect_id}</h4>
          <p className="mt-0.5 text-sm text-ink-secondary">{grant.consequence}</p>
        </div>

        <div className="flex shrink-0 gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={() => void onDecide(grant.grant_id, 'deny')}
            className="inline-flex items-center gap-1.5 rounded-full bg-elevated px-4 py-2 text-xs font-medium text-danger transition-colors hover:bg-danger hover:text-white disabled:opacity-50"
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />
            Deny
          </button>
          <button
            type="button"
            disabled={busy || blocked}
            onClick={() => void onDecide(grant.grant_id, 'approve')}
            className="inline-flex items-center gap-1.5 rounded-full bg-ok px-4 py-2 text-xs font-medium text-white transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
          >
            <Check className="h-3.5 w-3.5" aria-hidden="true" />
            Approve once
          </button>
        </div>
      </div>

      <dl className="mt-5 grid grid-cols-1 gap-x-8 gap-y-2.5 text-xs sm:grid-cols-2">
        <div>
          <dt className="text-ink-muted">Target</dt>
          <dd className="mt-0.5 break-all font-mono text-ink">{grant.target}</dd>
        </div>
        <div>
          <dt className="text-ink-muted">Bound scope (read-only)</dt>
          <dd className="mt-0.5 font-mono text-ink">{grant.scope}</dd>
        </div>
      </dl>

      <div className="mt-4 pt-2">
        <button
          type="button"
          aria-expanded={detailsOpen}
          onClick={() => setDetailsOpen((o) => !o)}
          className="inline-flex items-center gap-1.5 text-xs font-medium text-ink-secondary hover:text-ink"
        >
          {detailsOpen ? (
            <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
          ) : (
            <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
          )}
          {detailsOpen ? 'Hide verification details' : 'Show verification details'}
        </button>

        {detailsOpen ? (
          <div className="mt-3 space-y-3">
            <dl className="grid grid-cols-1 gap-x-8 gap-y-2 text-xs sm:grid-cols-2">
              <div className="sm:col-span-2">
                <dt className="text-ink-muted">Canonical arguments SHA-256</dt>
                <dd className="mt-0.5 break-all font-mono text-[11px] text-ink-secondary">{grant.args_hash}</dd>
              </div>
              <div>
                <dt className="text-ink-muted">Tool</dt>
                <dd className="mt-0.5 font-mono text-ink">{grant.tool_id}</dd>
              </div>
              <div>
                <dt className="text-ink-muted">Expires</dt>
                <dd className="mt-0.5 font-mono tabular-nums text-ink">{formatDateTime(grant.expiry)}</dd>
              </div>
            </dl>

            {grant.diff_preview ? (
              <div>
                <p className="mb-1.5 text-xs font-medium text-ink-secondary">Observed diff preview</p>
                <pre className="overflow-x-auto rounded-xl bg-canvas p-3.5 font-mono text-xs leading-relaxed">
                  {grant.diff_preview.split('\n').map((line, i) => {
                    const cls =
                      line.startsWith('+') && !line.startsWith('+++')
                        ? 'text-ok bg-ok-soft'
                        : line.startsWith('-') && !line.startsWith('---')
                          ? 'text-danger bg-danger-soft'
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
          </div>
        ) : null}
      </div>

      {isR3 ? (
        <p className="mt-3 flex items-center gap-1.5 text-xs text-danger">
          <ShieldAlert className="h-4 w-4 shrink-0" aria-hidden="true" />
          R3 operations cannot be approved in P0 release mode.
        </p>
      ) : null}
    </article>
  );
}
