import { AlertTriangle, OctagonX, Play, X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { useJarvis } from '../../context/JarvisContext';
import { formatTime } from '../../utils/format';

export function EmergencyStopModal() {
  const {
    stopModalOpen,
    setStopModalOpen,
    isEmergencyStopped,
    stopFailure,
    lastStopResult,
    connectionState,
    triggerEmergencyStop,
    resumeFromStop,
    busyAction,
  } = useJarvis();
  const canResume = connectionState === 'connected' || connectionState === 'fixtures';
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
      className="fixed inset-0 z-50 flex items-center justify-center bg-ink/30 p-4 backdrop-blur-[2px]"
      role="dialog"
      aria-modal="true"
      aria-labelledby="stop-dialog-title"
    >
      <div className="w-full max-w-md rounded-2xl bg-elevated p-6 shadow-[0_20px_60px_rgba(0,0,0,0.16)] ring-1 ring-black/[0.06]">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <OctagonX className="h-5 w-5 shrink-0 text-danger" aria-hidden="true" />
            <div>
              <h2 id="stop-dialog-title" className="text-base font-semibold text-ink">
                {isEmergencyStopped ? 'Emergency stop active' : 'Emergency stop & cancel'}
              </h2>
              <p className="text-xs text-ink-secondary">Halts speech, cancels active tasks, invalidates pending grants.</p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setStopModalOpen(false)}
            aria-label="Close stop dialog"
            className="rounded-full p-1.5 text-ink-muted hover:bg-surface hover:text-ink"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        {isEmergencyStopped ? (
          <div className="mt-5 space-y-4">
            <div className="rounded-xl bg-danger-soft px-4 py-3 text-sm text-ink">
              <p className="font-medium text-danger">
                {lastStopResult?.reconciliation_required || stopFailure
                  ? 'Stop latched — reconciliation required'
                  : 'Execution halted'}
              </p>
              {lastStopResult ? (
                <dl className="mt-2 space-y-1 text-xs text-ink-secondary">
                  <div className="flex justify-between">
                    <dt>Stopped at</dt>
                    <dd className="font-mono tabular-nums">{formatTime(lastStopResult.stopped_at)}</dd>
                  </div>
                  <div className="flex justify-between">
                    <dt>Tasks cancelled</dt>
                    <dd className="font-mono tabular-nums">{lastStopResult.cancelled_tasks}</dd>
                  </div>
                  <div className="flex justify-between">
                    <dt>Reconciliation required</dt>
                    <dd className={lastStopResult.reconciliation_required ? 'font-semibold text-warn' : ''}>
                      {lastStopResult.reconciliation_required ? 'Yes' : 'No'}
                    </dd>
                  </div>
                </dl>
              ) : (
                <p className="mt-1 text-xs text-ink-secondary">
                  No new tasks or tool calls can run until you explicitly resume.
                </p>
              )}
              {stopFailure || lastStopResult?.error ? (
                <p role="alert" className="mt-2 text-xs font-medium text-danger">
                  {stopFailure ?? lastStopResult?.error}
                </p>
              ) : null}
              {!canResume ? (
                <p className="mt-2 text-xs text-warn">
                  Bridge disconnected. Reconnect to the live bridge before explicitly resuming.
                </p>
              ) : null}
            </div>

            <div className="flex justify-end gap-2">
              <button
                ref={cancelBtnRef}
                type="button"
                onClick={() => setStopModalOpen(false)}
                className="rounded-full px-4 py-2 text-xs font-medium text-ink-secondary hover:bg-surface hover:text-ink"
              >
                Keep stopped
              </button>
              <button
                type="button"
                disabled={busyAction || !canResume}
                onClick={() => void resumeFromStop()}
                className="inline-flex items-center gap-1.5 rounded-full bg-ok px-5 py-2 text-xs font-medium text-white hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-45"
              >
                <Play className="h-3.5 w-3.5" aria-hidden="true" />
                Resume safe mode
              </button>
            </div>
          </div>
        ) : (
          <div className="mt-5 space-y-4">
            <div className="flex items-start gap-2 rounded-xl bg-warn-soft px-3.5 py-2.5 text-xs text-warn">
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
                className="mt-1.5 w-full rounded-xl bg-surface px-3.5 py-2.5 text-sm text-ink focus:bg-elevated focus:outline-none focus:ring-2 focus:ring-accent/40"
              />
            </div>

            <div className="flex justify-end gap-2">
              <button
                ref={cancelBtnRef}
                type="button"
                onClick={() => setStopModalOpen(false)}
                className="rounded-full px-4 py-2 text-xs font-medium text-ink-secondary hover:bg-surface hover:text-ink"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={busyAction}
                onClick={() => void triggerEmergencyStop(reason.trim() || 'Emergency stop triggered')}
                className="inline-flex items-center gap-1.5 rounded-full bg-danger px-5 py-2 text-xs font-medium text-white hover:opacity-90 disabled:opacity-50"
              >
                <OctagonX className="h-3.5 w-3.5" aria-hidden="true" />
                Stop everything now
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
