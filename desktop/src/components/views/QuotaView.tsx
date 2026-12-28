import { Lock } from 'lucide-react';
import { useJarvis } from '../../context/JarvisContext';
import { formatDateTime, formatNumber, safePercent } from '../../utils/format';
import { LoadingSkeleton } from '../layout/EmptyState';
import { StatusBadge } from '../layout/StatusBadge';
import { SpotlightCard } from '../ui/SpotlightCard';

function MeterBar({
  label,
  used,
  limit,
  reserveMarginPercent,
}: {
  label: string;
  used: number;
  limit: number | null;
  reserveMarginPercent: number;
}) {
  const pct = safePercent(used, limit);
  const reservePosition = Math.max(0, 100 - reserveMarginPercent);
  return (
    <div className="space-y-1.5">
      <div className="flex items-baseline justify-between text-xs">
        <span className="text-ink-secondary">{label}</span>
        <span className="font-mono tabular-nums text-ink">
          {formatNumber(used)} / {formatNumber(limit)}
          {pct !== null ? ` (${pct}%)` : ''}
        </span>
      </div>
      <div className="relative h-1.5 w-full overflow-hidden rounded-full bg-raised">
        {pct !== null ? (
          <>
            <div
              className={`h-full rounded-full transition-all duration-200 ${
                pct >= reservePosition ? 'bg-warn' : 'bg-accent'
              }`}
              style={{ width: `${pct}%` }}
            />
            <span
              aria-hidden="true"
              title={`${reserveMarginPercent}% reserve margin`}
              className="absolute inset-y-0 w-px bg-ink/50"
              style={{ left: `${reservePosition}%` }}
            />
          </>
        ) : (
          <div className="h-full w-full bg-line-strong/40" />
        )}
      </div>
    </div>
  );
}

export function QuotaView() {
  const { snapshot, loading, updateSettings, busyAction } = useJarvis();

  if (loading && !snapshot) return <LoadingSkeleton label="Loading quota metrics" />;

  const quotas = snapshot?.quotas ?? [];
  const auxEnabled = Boolean(snapshot?.settings.auxiliary_enabled);
  const paidConsent = Boolean(snapshot?.settings.paid_overage_consent);

  return (
    <div className="space-y-7 py-2">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-2xl font-semibold tracking-tight text-ink">Groq, OpenRouter & Gemini quota monitoring</h2>
          <p className="mt-1 max-w-[68ch] text-sm text-ink-secondary">
            Separate auxiliary text path only. Missing quota is never treated as unlimited.
          </p>
        </div>
        <button
          type="button"
          disabled={busyAction}
          aria-pressed={auxEnabled}
          onClick={() => void updateSettings({ auxiliary_enabled: !auxEnabled })}
          className={`rounded-full px-4 py-2 text-xs font-medium transition-colors ${
            auxEnabled ? 'bg-warn-soft text-warn' : 'bg-surface text-ink hover:bg-raised'
          }`}
        >
          {auxEnabled ? 'Auxiliary path enabled' : 'Auxiliary disabled (P0 default)'}
        </button>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-ok-soft px-4 py-2.5 text-xs text-ok">
        <span className="flex items-center gap-2 font-medium">
          <Lock className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          Paid overage protection: {paidConsent ? 'Owner consent recorded' : 'Blocked ($0.00 default cap)'}
        </span>
        <span className="font-mono tabular-nums">
          Reserve margin: {snapshot?.settings.reserve_margin_percent ?? 20}% ({100 - (snapshot?.settings.reserve_margin_percent ?? 20)}% usable cap)
        </span>
      </div>

      <div className="space-y-4">
        {quotas.map((q) => {
          const badgeTone =
            q.status === 'healthy'
              ? 'ok'
              : q.status === 'cooldown'
                ? 'warn'
                : q.status === 'exhausted'
                  ? 'danger'
                  : 'neutral';
          return (
            <SpotlightCard
              key={q.provider}
              tone={q.status === 'healthy' ? 'ok' : q.status === 'cooldown' ? 'warn' : 'neutral'}
              className="p-6"
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                    <span className="font-mono text-[11px] text-ink-muted">Order {q.order}</span>
                    <h3 className="text-base font-semibold text-ink">{q.label}</h3>
                    <StatusBadge
                      tone={badgeTone}
                      icon={q.status === 'cooldown' ? 'clock' : q.status === 'exhausted' ? 'danger' : undefined}
                      label={q.status}
                    />
                    <span className="text-xs text-ink-muted">Usage: {q.usage_certainty}</span>
                  </div>
                  <p className="mt-1 text-xs text-ink-secondary">{q.note}</p>
                </div>

                {q.cooldown_until ? (
                  <span className="font-mono text-xs tabular-nums text-warn">
                    Cooldown until {formatDateTime(q.cooldown_until)}
                  </span>
                ) : null}
              </div>

              <div className="mt-5 grid grid-cols-1 gap-5 md:grid-cols-3">
                <MeterBar label="Requests / minute (RPM)" used={q.rpm_used} limit={q.rpm_limit} reserveMarginPercent={q.reserve_margin_percent} />
                <MeterBar label="Tokens / minute (TPM)" used={q.tpm_used} limit={q.tpm_limit} reserveMarginPercent={q.reserve_margin_percent} />
                <MeterBar label="Requests / day (RPD)" used={q.rpd_used} limit={q.rpd_limit} reserveMarginPercent={q.reserve_margin_percent} />
              </div>
            </SpotlightCard>
          );
        })}
      </div>
    </div>
  );
}
