import { CheckCircle2, ChevronLeft, ChevronRight } from 'lucide-react';
import { useState } from 'react';
import { useJarvis } from '../../context/JarvisContext';
import { StatusBadge } from '../layout/StatusBadge';

const STEPS = [
  { id: 1, title: 'Environment & safety' },
  { id: 2, title: 'Voice & privacy' },
  { id: 3, title: 'Engines & quota' },
  { id: 4, title: 'Confirm baseline' },
] as const;

export function WizardView() {
  const { snapshot, updateSettings, setActiveView, pushToast, busyAction } = useJarvis();
  const [step, setStep] = useState(1);
  const [safetyAck, setSafetyAck] = useState(false);
  const [language, setLanguage] = useState(snapshot?.settings.voice_language ?? 'en-US');
  const [auxEnabled, setAuxEnabled] = useState(Boolean(snapshot?.settings.auxiliary_enabled));
  const [workspacePath, setWorkspacePath] = useState(snapshot?.settings.workspace_path ?? '');

  const finishWizard = async () => {
    await updateSettings({
      voice_language: language,
      auxiliary_enabled: auxEnabled,
      paid_overage_consent: false,
      paid_budget_usd: 0,
      default_policy_tier: 'R0',
      workspace_path: workspacePath.trim(),
      wizard_completed: true,
    });
    pushToast('ok', 'Initial configuration saved. Ready in local-first mode.');
    setActiveView('chat');
  };

  return (
    <div className="mx-auto w-full max-w-2xl space-y-6">
      <div>
        <h2 className="text-lg font-semibold text-ink">Initial configuration wizard</h2>
        <p className="text-xs text-ink-secondary">
          Review local-first defaults before enabling optional engines or auxiliary inference.
        </p>
      </div>

      {/* Sequential step indicator (legitimate numbered sequence) */}
      <ol className="grid grid-cols-2 gap-2 sm:grid-cols-4" aria-label="Setup steps">
        {STEPS.map((s) => (
          <li
            key={s.id}
            className={`rounded-[var(--radius-control)] border px-3 py-2 text-xs ${
              step === s.id
                ? 'border-accent/50 bg-accent-soft text-accent font-medium'
                : step > s.id
                  ? 'border-ok/30 bg-ok-soft text-ok'
                  : 'border-line bg-surface text-ink-muted'
            }`}
          >
            <span className="font-mono">{s.id}.</span> {s.title}
          </li>
        ))}
      </ol>

      <section className="rounded-[var(--radius-panel)] border border-line bg-surface p-6 space-y-4">
        {step === 1 ? (
          <>
            <h3 className="text-base font-semibold text-ink">Confirm security boundaries</h3>
            <ul className="space-y-2 text-sm text-ink-secondary">
              <li className="flex items-start gap-2">
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-ok" aria-hidden="true" />
                Single-user local-first text and audio only. No image, camera, or video input.
              </li>
              <li className="flex items-start gap-2">
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-ok" aria-hidden="true" />
                Default policy tier is R0 (read-only). Destructive R3 commands are denied.
              </li>
              <li className="flex items-start gap-2">
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-ok" aria-hidden="true" />
                Unrestricted shell access and public network listeners remain disabled.
              </li>
            </ul>
            <div>
              <label htmlFor="wiz-workspace" className="block text-xs font-medium text-ink-secondary">
                Authorized workspace path (optional)
              </label>
              <input
                id="wiz-workspace"
                type="text"
                value={workspacePath}
                onChange={(e) => setWorkspacePath(e.target.value)}
                placeholder="Select a disposable project directory"
                className="mt-1 w-full rounded-[var(--radius-control)] border border-line-strong bg-canvas px-3 py-2 font-mono text-sm text-ink"
              />
            </div>
            <label className="flex cursor-pointer items-start gap-2.5 pt-2 text-sm text-ink">
              <input
                type="checkbox"
                checked={safetyAck}
                onChange={(e) => setSafetyAck(e.target.checked)}
                className="mt-1 h-4 w-4 accent-accent"
              />
              <span>I understand model outputs are untrusted data and approvals are explicit per action.</span>
            </label>
          </>
        ) : step === 2 ? (
          <>
            <h3 className="text-base font-semibold text-ink">Local voice & privacy defaults</h3>
            <p className="text-sm text-ink-secondary">
              Push-to-talk captures short utterances only while engaged. Raw audio is never saved to disk or sent
              externally by default. Typed input is always available as fallback.
            </p>
            <div>
              <label htmlFor="wiz-lang" className="block text-xs font-medium text-ink-secondary">
                Primary language
              </label>
              <select
                id="wiz-lang"
                value={language}
                onChange={(e) => setLanguage(e.target.value)}
                className="mt-1 w-full rounded-[var(--radius-control)] border border-line-strong bg-canvas px-3 py-2 text-sm text-ink"
              >
                <option value="en-US">English (en-US)</option>
                <option value="ta-IN">Tamil (ta-IN, pending benchmark)</option>
              </select>
            </div>
          </>
        ) : step === 3 ? (
          <>
            <h3 className="text-base font-semibold text-ink">Agent engines & auxiliary API opt-in</h3>
            <p className="text-sm text-ink-secondary">
              OpenCode is the primary agent engine; AGY is the backup. Direct auxiliary APIs (Groq → OpenRouter → Gemini)
              stay disabled by default with a $0.00 paid budget cap.
            </p>
            <label className="flex cursor-pointer items-start gap-2.5 rounded-[var(--radius-control)] border border-line bg-canvas p-3 text-sm text-ink">
              <input
                type="checkbox"
                checked={auxEnabled}
                onChange={(e) => setAuxEnabled(e.target.checked)}
                className="mt-1 h-4 w-4 accent-accent"
              />
              <span>
                Enable auxiliary text gateway later (requires configuring authorized limits first; paid fallback stays
                blocked).
              </span>
            </label>
          </>
        ) : (
          <>
            <h3 className="text-base font-semibold text-ink">Confirm baseline configuration</h3>
            <dl className="space-y-2 rounded-[var(--radius-control)] border border-line bg-canvas p-4 text-xs">
              <div className="flex justify-between">
                <dt className="text-ink-muted">Policy tier</dt>
                <dd><StatusBadge tone="ok" label="R0 (read-only)" /></dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-ink-muted">Speech language</dt>
                <dd className="font-mono text-ink">{language}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-ink-muted">Auxiliary APIs</dt>
                <dd className="font-mono text-ink">{auxEnabled ? 'Enabled (limits required)' : 'Disabled (P0 default)'}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-ink-muted">Paid overage cap</dt>
                <dd className="font-mono text-ok">$0.00 (blocked)</dd>
              </div>
            </dl>
          </>
        )}

        <div className="flex items-center justify-between border-t border-line pt-4">
          <button
            type="button"
            disabled={step === 1}
            onClick={() => setStep((s) => Math.max(1, s - 1))}
            className="inline-flex items-center gap-1 rounded-[var(--radius-control)] border border-line-strong bg-raised px-3.5 py-2 text-xs font-medium text-ink disabled:opacity-40"
          >
            <ChevronLeft className="h-4 w-4" aria-hidden="true" />
            Back
          </button>

          {step < 4 ? (
            <button
              type="button"
              disabled={step === 1 && !safetyAck}
              onClick={() => setStep((s) => Math.min(4, s + 1))}
              className="inline-flex items-center gap-1 rounded-[var(--radius-control)] bg-accent px-4 py-2 text-xs font-semibold text-canvas hover:bg-accent-hover disabled:opacity-40"
            >
              Continue
              <ChevronRight className="h-4 w-4" aria-hidden="true" />
            </button>
          ) : (
            <button
              type="button"
              disabled={busyAction}
              onClick={() => void finishWizard()}
              className="rounded-[var(--radius-control)] bg-ok px-4 py-2 text-xs font-semibold text-canvas hover:opacity-90 disabled:opacity-50"
            >
              Complete setup
            </button>
          )}
        </div>
      </section>
    </div>
  );
}
