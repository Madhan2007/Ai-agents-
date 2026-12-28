import { CheckCircle2, Circle, Clock, OctagonX, ShieldAlert, XCircle } from 'lucide-react';
import { useJarvis } from '../../context/JarvisContext';
import { formatDateTime, shortId } from '../../utils/format';
import { LoadingSkeleton, StatePanel } from '../layout/EmptyState';
import { routeTone, StatusBadge, taskStatusBadge } from '../layout/StatusBadge';
import { AgentRelay } from '../ui/AgentRelay';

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
              className="rounded-full bg-ink px-5 py-2 text-sm font-medium text-canvas hover:opacity-85"
            >
              Open chat
            </button>
            <button
              type="button"
              onClick={() => setActiveView('history')}
              className="rounded-full bg-surface px-4 py-2 text-sm text-ink hover:bg-raised"
            >
              View history
            </button>
          </div>
        }
      />
    );
  }

  return (
    <div className="space-y-8 py-2">
      <div>
        <h2 className="text-2xl font-semibold tracking-tight text-ink">Live task execution progress</h2>
        <p className="mt-1 text-sm text-ink-secondary">
          Only observed state-machine transitions are shown. Progress is never fabricated.
        </p>
      </div>

      <div className="space-y-8">
        {activeTasks.map((task) => {
          const badge = taskStatusBadge(task.status);
          const isRunning = task.status === 'RUNNING' || task.status === 'VERIFYING';
          return (
            <section key={task.id} className="rounded-2xl bg-surface/65 p-6">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                    <StatusBadge tone={badge.tone} icon={badge.icon} label={task.status} />
                    <StatusBadge tone={routeTone(task.route)} label={`Route: ${task.route}`} />
                    <span className={`text-xs font-medium ${task.policy_tier === 'R0' ? 'text-ok' : 'text-warn'}`}>
                      Tier {task.policy_tier}
                    </span>
                    <span className="font-mono text-[11px] text-ink-muted">
                      v{task.version} {shortId(task.id, 12)}
                    </span>
                  </div>
                  <h3 className="mt-2.5 text-base font-semibold text-ink">{task.request_ref}</h3>
                  {task.summary ? <p className="mt-1 max-w-[68ch] text-xs leading-relaxed text-ink-secondary">{task.summary}</p> : null}
                </div>

                <div className="flex gap-2">
                  {task.status === 'WAITING_APPROVAL' ? (
                    <button
                      type="button"
                      onClick={() => setActiveView('permissions')}
                      className="rounded-full bg-warn px-4 py-2 text-xs font-medium text-white hover:opacity-90"
                    >
                      Review approval
                    </button>
                  ) : null}
                  <button
                    type="button"
                    disabled={busyAction}
                    onClick={() => void cancelTask(task.id)}
                    className="inline-flex items-center gap-1.5 rounded-full bg-danger-soft px-4 py-2 text-xs font-medium text-danger hover:bg-danger hover:text-white disabled:opacity-50"
                  >
                    <OctagonX className="h-3.5 w-3.5" aria-hidden="true" />
                    Cancel task
                  </button>
                </div>
              </div>

              {isRunning ? (
                <div className="mt-5 h-0.5 w-full overflow-hidden rounded-full bg-raised" aria-label="Task in progress">
                  <div className="animate-indeterminate h-full w-1/3 rounded-full bg-accent" />
                </div>
              ) : null}

              <ol className="mt-6 space-y-3.5 border-l border-line-strong pl-5">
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
                      <Icon className={`absolute -left-[29px] top-0.5 h-4 w-4 rounded-full bg-surface ${tone}`} aria-hidden="true" />
                      <div className="flex flex-wrap items-baseline justify-between gap-2">
                        <span className={`text-sm font-medium ${step.status === 'pending' ? 'text-ink-muted' : 'text-ink'}`}>
                          {step.label}
                        </span>
                        <span className="font-mono text-[11px] tabular-nums text-ink-muted">
                          {step.timestamp ? formatDateTime(step.timestamp) : 'Pending'}
                        </span>
                      </div>
                      {step.detail ? <p className="mt-0.5 text-xs text-ink-secondary">{step.detail}</p> : null}
                    </li>
                  );
                })}
              </ol>

              <div className="mt-4">
                <AgentRelay
                  compact
                  engines={snapshot?.engines ?? []}
                  quotas={snapshot?.quotas ?? []}
                  tasks={tasks}
                  activeRoute={task.route}
                />
              </div>
            </section>
          );
        })}
      </div>
    </div>
  );
}
