import { CheckCircle2, Circle, Clock, OctagonX, ShieldAlert, XCircle } from 'lucide-react';
import { useJarvis } from '../../context/JarvisContext';
import { formatDateTime, shortId } from '../../utils/format';
import { LoadingSkeleton, StatePanel } from '../layout/EmptyState';
import { routeTone, StatusBadge, taskStatusBadge } from '../layout/StatusBadge';

export function ActiveTaskView() {
  const { snapshot, loading, cancelTask, busyAction, setActiveView } = useJarvis();

  if (loading && !snapshot) return <LoadingSkeleton label="Loading active tasks" />;

  const tasks = snapshot?.tasks ?? [];
  const activeTasks = tasks.filter((t) =>
    ['RECEIVED', 'ROUTED', 'WAITING_INPUT', 'WAITING_APPROVAL', 'RUNNING', 'VERIFYING', 'RECONCILING', 'PAUSED_QUOTA', 'CANCELLING'].includes(
      t.status,
    ),
  );

  if (activeTasks.length === 0) {
    return (
      <StatePanel
        variant="empty"
        title="No active tasks"
        description="JARVIS executes at most one active task in P0 mode. Start a request in Chat or inspect completed runs in Task history."
        action={
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => setActiveView('chat')}
              className="rounded-[var(--radius-control)] bg-accent px-4 py-2 text-sm font-semibold text-canvas"
            >
              Open chat
            </button>
            <button
              type="button"
              onClick={() => setActiveView('history')}
              className="rounded-[var(--radius-control)] border border-line-strong bg-raised px-4 py-2 text-sm text-ink"
            >
              View history
            </button>
          </div>
        }
      />
    );
  }

  return (
    <div className="space-y-5">
      <div>
        <h2 className="text-lg font-semibold text-ink">Live task execution progress</h2>
        <p className="text-xs text-ink-secondary">
          Only observed state-machine transitions are shown. Progress is never fabricated.
        </p>
      </div>

      {activeTasks.map((task) => {
        const badge = taskStatusBadge(task.status);
        const isRunning = task.status === 'RUNNING' || task.status === 'VERIFYING';
        return (
          <section key={task.id} className="rounded-[var(--radius-panel)] border border-line bg-surface p-5">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <StatusBadge tone={badge.tone} icon={badge.icon} label={task.status} />
                  <StatusBadge tone={routeTone(task.route)} label={`Route: ${task.route}`} />
                  <StatusBadge tone={task.policy_tier === 'R0' ? 'ok' : 'warn'} icon="shield" label={`Tier ${task.policy_tier}`} />
                  <span className="font-mono text-xs text-ink-muted">v{task.version} · {shortId(task.id, 12)}</span>
                </div>
                <h3 className="mt-2.5 text-base font-semibold text-ink">{task.request_ref}</h3>
                {task.summary ? <p className="mt-1 text-xs text-ink-secondary">{task.summary}</p> : null}
              </div>

              <div className="flex gap-2">
                {task.status === 'WAITING_APPROVAL' ? (
                  <button
                    type="button"
                    onClick={() => setActiveView('permissions')}
                    className="rounded-[var(--radius-control)] bg-warn px-3.5 py-2 text-xs font-semibold text-canvas hover:opacity-90"
                  >
                    Review approval
                  </button>
                ) : null}
                <button
                  type="button"
                  disabled={busyAction}
                  onClick={() => void cancelTask(task.id)}
                  className="inline-flex items-center gap-1.5 rounded-[var(--radius-control)] border border-danger/50 bg-danger-soft px-3.5 py-2 text-xs font-semibold text-danger hover:bg-danger hover:text-white disabled:opacity-50"
                >
                  <OctagonX className="h-3.5 w-3.5" aria-hidden="true" />
                  Cancel task
                </button>
              </div>
            </div>

            {/* Indeterminate bar only when task is actively running */}
            {isRunning ? (
              <div className="mt-4 h-1 w-full overflow-hidden rounded-full bg-raised" aria-label="Task in progress">
                <div className="animate-indeterminate h-full w-1/3 rounded-full bg-accent" />
              </div>
            ) : null}

            {/* State-machine step timeline */}
            <ol className="mt-5 space-y-3 border-l border-line-strong pl-5">
              {task.steps.map((step, idx) => {
                const Icon =
                  step.status === 'done'
                    ? CheckCircle2
                    : step.status === 'active'
                      ? Clock
                      : step.status === 'denied'
                        ? ShieldAlert
                        : step.status === 'failed' || step.status === 'cancelled'
                          ? XCircle
                          : Circle;
                const tone =
                  step.status === 'done'
                    ? 'text-ok'
                    : step.status === 'active'
                      ? 'text-accent'
                      : step.status === 'denied' || step.status === 'failed' || step.status === 'cancelled'
                        ? 'text-danger'
                        : 'text-ink-muted';
                return (
                  <li key={`${task.id}-step-${idx}`} className="relative">
                    <Icon
                      className={`absolute -left-[29px] top-0.5 h-4 w-4 bg-surface ${tone}`}
                      aria-hidden="true"
                    />
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                      <span className={`text-sm font-medium ${step.status === 'pending' ? 'text-ink-muted' : 'text-ink'}`}>
                        {step.label}
                      </span>
                      <span className="font-mono text-[11px] text-ink-muted">
                        {step.timestamp ? formatDateTime(step.timestamp) : 'Pending'}
                      </span>
                    </div>
                    {step.detail ? <p className="mt-0.5 text-xs text-ink-secondary">{step.detail}</p> : null}
                  </li>
                );
              })}
            </ol>
          </section>
        );
      })}
    </div>
  );
}
