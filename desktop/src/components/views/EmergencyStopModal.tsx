import { AlertTriangle, OctagonX, Play, X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { useJarvis } from '../../context/JarvisContext';
import { formatTime } from '../../utils/format';

export function EmergencyStopModal() {
  const {
    stopModalOpen,
    setStopModalOpen,
    isEmergencyStopped,
    lastStopResult,
    triggerEmergencyStop,
    resumeFromStop,
    busyAction,
  } = useJarvis();
  const [reason, setReason] = useState('Manual stop from desktop console');
  const cancelBtnRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!stopModalOpen) return;
    cancelBtnRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setStopModalOpen(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [stopModalOpen, setStopModalOpen]);

  if (!stopModalOpen) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="stop-dialog-title"
    >
      <div className="w-full max-w-lg rounded-[var(--radius-panel)] border border-danger/50 bg-surface p-6">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <span className="flex h-9 w-9 items-center justify-center rounded-full border border-danger/40 bg-danger-soft text-danger">
              <OctagonX className="h-5 w-5" aria-hidden="true" />
            </span>
            <div>
              <h2 id="stop-dialog-title" className="text-base font-semibold text-ink">
                {isEmergencyStopped ? 'Emergency stop active' : 'Emergency stop & cancel'}
              </h2>
              <p className="text-xs text-ink-muted">Halts speech, cancels active tasks, invalidates pending grants.</p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setStopModalOpen(false)}
            aria-label="Close stop dialog"
            className="rounded-[var(--radius-control)] p-1 text-ink-secondary hover:bg-raised hover:text-ink"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        {isEmergencyStopped ? (
          <div className="mt-5 space-y-4">
            <div className="rounded-[var(--radius-control)] border border-danger/30 bg-danger-soft/60 p-3.5 text-sm text-ink">
              <p className="font-medium text-danger">Execution halted</p>
              {lastStopResult ? (
                <dl className="mt-2 space-y-1 text-xs text-ink-secondary">
                  <div className="flex justify-between">
                    <dt>Stopped at</dt>
                    <dd className="font-mono">{formatTime(lastStopResult.stopped_at)}</dd>
                  </div>
                  <div className="flex justify-between">
                    <dt>Tasks cancelled</dt>
                    <dd className="font-mono tabular-nums">{lastStopResult.cancelled_tasks}</dd>
                  </div>
                  <div className="flex justify-between">
                    <dt>Reconciliation required</dt>
                    <dd>{lastStopResult.reconciliation_required ? 'Yes' : 'No'}</dd>
                  </div>
                </dl>
              ) : (
                <p className="mt-1 text-xs text-ink-secondary">
                  No new tasks or tool calls can run until you explicitly resume.
                </p>
              )}
            </div>

            <div className="flex justify-end gap-2">
              <button
                ref={cancelBtnRef}
                type="button"
                onClick={() => setStopModalOpen(false)}
                className="rounded-[var(--radius-control)] border border-line-strong bg-raised px-3.5 py-2 text-sm text-ink hover:bg-elevated"
              >
                Keep stopped
              </button>
              <button
                type="button"
                disabled={busyAction}
                onClick={() => void resumeFromStop()}
                className="inline-flex items-center gap-1.5 rounded-[var(--radius-control)] bg-ok px-4 py-2 text-sm font-semibold text-canvas hover:opacity-90 disabled:opacity-50"
              >
                <Play className="h-4 w-4" aria-hidden="true" />
                Resume safe mode
              </button>
            </div>
          </div>
        ) : (
          <div className="mt-5 space-y-4">
            <div className="flex items-start gap-2 rounded-[var(--radius-control)] border border-warn/30 bg-warn-soft/60 p-3 text-xs text-warn">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <span>
                In-flight host effects that cannot be verified as stopped will enter reconciliation before any retry.
                No blind replays occur.
              </span>
            </div>

            <div>
              <label htmlFor="stop-reason" className="block text-xs font-medium text-ink-secondary">
                Stop reason (recorded in redacted audit log)
              </label>
              <input
                id="stop-reason"
                type="text"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                className="mt-1.5 w-full rounded-[var(--radius-control)] border border-line-strong bg-canvas px-3 py-2 text-sm text-ink focus:border-accent"
              />
            </div>

            <div className="flex justify-end gap-2">
              <button
                ref={cancelBtnRef}
                type="button"
                onClick={() => setStopModalOpen(false)}
                className="rounded-[var(--radius-control)] border border-line-strong bg-raised px-3.5 py-2 text-sm text-ink hover:bg-elevated"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={busyAction}
                onClick={() => void triggerEmergencyStop(reason.trim() || 'Emergency stop triggered')}
                className="inline-flex items-center gap-1.5 rounded-[var(--radius-control)] bg-danger px-4 py-2 text-sm font-semibold text-white hover:opacity-90 disabled:opacity-50"
              >
                <OctagonX className="h-4 w-4" aria-hidden="true" />
                Stop everything now
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
