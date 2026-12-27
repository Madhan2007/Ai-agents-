import { Lock } from 'lucide-react';
import { useJarvis } from '../../context/JarvisContext';
import { formatDateTime, formatNumber, safePercent } from '../../utils/format';
import { LoadingSkeleton } from '../layout/EmptyState';
import { StatusBadge } from '../layout/StatusBadge';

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
    <div className="space-y-1">
      <div className="flex items-baseline justify-between text-xs">
        <span className="text-ink-secondary">{label}</span>
        <span className="font-mono tabular-nums text-ink">
          {formatNumber(used)} / {formatNumber(limit)}
          {pct !== null ? ` (${pct}%)` : ''}
        </span>
      </div>
      <div className="relative h-2 w-full overflow-hidden rounded-full bg-raised">
        {pct !== null ? (
          <>
            <div
              className={`h-full transition-all duration-200 ${
                pct >= reservePosition ? 'bg-warn' : 'bg-accent'
              }`}
              style={{ width: `${pct}%` }}
            />
            <span
              aria-hidden="true"
              title={`${reserveMarginPercent}% reserve margin`}
              className="absolute inset-y-0 w-px bg-ink/70"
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
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-ink">Groq, OpenRouter & Gemini quota monitoring</h2>
          <p className="text-xs text-ink-secondary">
            Separate auxiliary text path only. Missing quota is never treated as unlimited; reserve margin protects
            account headroom.
          </p>
        </div>
        <button
          type="button"
          disabled={busyAction}
          aria-pressed={auxEnabled}
          onClick={() => void updateSettings({ auxiliary_enabled: !auxEnabled })}
          className={`rounded-[var(--radius-control)] border px-3.5 py-2 text-xs font-semibold ${
            auxEnabled
              ? 'border-warn/50 bg-warn-soft text-warn'
              : 'border-line-strong bg-raised text-ink hover:border-accent/50'
          }`}
        >
          {auxEnabled ? 'Auxiliary path enabled' : 'Auxiliary disabled (P0 default)'}
        </button>
      </div>

      {/* Paid overage safety strip */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-[var(--radius-panel)] border border-ok/30 bg-ok-soft/50 px-4 py-2.5 text-xs text-ok">
        <span className="flex items-center gap-2 font-medium">
          <Lock className="h-4 w-4 shrink-0" aria-hidden="true" />
          Paid overage protection: {paidConsent ? 'Owner consent recorded' : 'Blocked ($0.00 default cap)'}
        </span>
        <span className="font-mono tabular-nums">
          Reserve margin: {snapshot?.settings.reserve_margin_percent ?? 20}% ({100 - (snapshot?.settings.reserve_margin_percent ?? 20)}% usable cap)
        </span>
      </div>

      {/* Provider rows */}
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
            <section key={q.provider} className="rounded-[var(--radius-panel)] border border-line bg-surface p-5">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xs text-ink-muted">Order {q.order}</span>
                    <h3 className="text-base font-semibold text-ink">{q.label}</h3>
                    <StatusBadge
                      tone={badgeTone}
                      icon={q.status === 'cooldown' ? 'clock' : q.status === 'exhausted' ? 'danger' : undefined}
                      label={q.status}
                    />
                    <StatusBadge
                      tone={q.usage_certainty === 'actual' ? 'ok' : q.usage_certainty === 'estimated' ? 'info' : 'warn'}
                      label={`Usage: ${q.usage_certainty}`}
                    />
                  </div>
                  <p className="mt-1 text-xs text-ink-secondary">{q.note}</p>
                </div>

                {q.cooldown_until ? (
                  <span className="font-mono text-xs text-warn">
                    Cooldown until {formatDateTime(q.cooldown_until)}
                  </span>
                ) : null}
              </div>

              <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-3">
                <MeterBar
                  label="Requests / minute (RPM)"
                  used={q.rpm_used}
                  limit={q.rpm_limit}
                  reserveMarginPercent={q.reserve_margin_percent}
                />
                <MeterBar
                  label="Tokens / minute (TPM)"
                  used={q.tpm_used}
                  limit={q.tpm_limit}
                  reserveMarginPercent={q.reserve_margin_percent}
                />
                <MeterBar
                  label="Requests / day (RPD)"
                  used={q.rpd_used}
                  limit={q.rpd_limit}
                  reserveMarginPercent={q.reserve_margin_percent}
                />
              </div>
            </section>
          );
        })}
      </div>
    </div>
  );
}
