import { Play, Save, Square } from 'lucide-react';
import { useEffect, useState, type FormEvent } from 'react';
import { isTauriEnvironment } from '../../bridge/httpClient';
import { useJarvis } from '../../context/JarvisContext';
import type { BridgeMode, PolicyTier } from '../../types/jarvis';

export function SettingsView() {
  const {
    snapshot,
    bridgeMode,
    bridgeUrl,
    connectBridge,
    startManagedBridge,
    stopManagedBridge,
    connectionState,
    updateSettings,
    busyAction,
  } = useJarvis();

  const [targetMode, setTargetMode] = useState<BridgeMode>(bridgeMode);
  const [urlInput, setUrlInput] = useState(bridgeUrl);
  const [tokenInput, setTokenInput] = useState('');
  const [audioDevice, setAudioDevice] = useState(snapshot?.settings.audio_device ?? 'System Default Microphone');
  const [voiceLang, setVoiceLang] = useState(snapshot?.settings.voice_language ?? 'en-US');
  const [ttsSpeed, setTtsSpeed] = useState(snapshot?.settings.tts_speed ?? 1.0);
  const [pttKey, setPttKey] = useState(snapshot?.settings.push_to_talk_key ?? 'Space');
  const [retentionDays, setRetentionDays] = useState(snapshot?.settings.retention_days ?? 30);
  const [reserveMargin, setReserveMargin] = useState(snapshot?.settings.reserve_margin_percent ?? 20);
  const [policyTier, setPolicyTier] = useState<PolicyTier>(snapshot?.settings.default_policy_tier ?? 'R0');
  const [workspacePath, setWorkspacePath] = useState(snapshot?.settings.workspace_path ?? '');

  useEffect(() => {
    setTargetMode(bridgeMode);
  }, [bridgeMode]);

  useEffect(() => {
    if (!snapshot) return;
    setAudioDevice(snapshot.settings.audio_device);
    setVoiceLang(snapshot.settings.voice_language);
    setTtsSpeed(snapshot.settings.tts_speed);
    setPttKey(snapshot.settings.push_to_talk_key);
    setRetentionDays(snapshot.settings.retention_days);
    setReserveMargin(snapshot.settings.reserve_margin_percent);
    setPolicyTier(snapshot.settings.default_policy_tier);
    setWorkspacePath(snapshot.settings.workspace_path);
  }, [snapshot]);

  const handleConnect = async (e: FormEvent) => {
    e.preventDefault();
    await connectBridge(targetMode, urlInput, tokenInput);
  };

  const handleSavePrefs = async (e: FormEvent) => {
    e.preventDefault();
    await updateSettings({
      audio_device: audioDevice,
      voice_language: voiceLang,
      tts_speed: Number(ttsSpeed),
      push_to_talk_key: pttKey,
      retention_days: Math.max(1, Number(retentionDays)),
      reserve_margin_percent: Math.min(50, Math.max(0, Number(reserveMargin))),
      default_policy_tier: policyTier,
      workspace_path: workspacePath.trim(),
    });
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-lg font-semibold text-ink">Application settings</h2>
        <p className="text-xs text-ink-secondary">
          Configure local bridge connectivity, audio preferences, retention, and safety caps. API keys are never stored
          in this UI or committed to Git.
        </p>
      </div>

      {/* Bridge connection */}
      <form
        onSubmit={(e) => void handleConnect(e)}
        className="rounded-[var(--radius-panel)] border border-line bg-surface p-5 space-y-4"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-ink">Python backend bridge</h3>
            <p className="text-xs text-ink-secondary">
              Loopback-only IPC (127.0.0.1 / localhost) authenticated with an ephemeral session token.
            </p>
          </div>
          {isTauriEnvironment() ? (
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => void startManagedBridge()}
                className="inline-flex items-center gap-1.5 rounded-[var(--radius-control)] border border-accent/40 bg-accent-soft px-3 py-1.5 text-xs font-semibold text-accent hover:bg-accent hover:text-canvas"
              >
                <Play className="h-3.5 w-3.5" aria-hidden="true" />
                Start local bridge
              </button>
              <button
                type="button"
                onClick={() => void stopManagedBridge()}
                className="inline-flex items-center gap-1.5 rounded-[var(--radius-control)] border border-line-strong bg-raised px-3 py-1.5 text-xs font-medium text-ink hover:border-danger/50 hover:text-danger"
              >
                <Square className="h-3.5 w-3.5" aria-hidden="true" />
                Stop bridge
              </button>
            </div>
          ) : null}
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <div>
            <label htmlFor="bridge-mode" className="block text-xs font-medium text-ink-secondary">
              Connection mode
            </label>
            <select
              id="bridge-mode"
              value={targetMode}
              onChange={(e) => setTargetMode(e.target.value as BridgeMode)}
              className="mt-1 w-full rounded-[var(--radius-control)] border border-line-strong bg-canvas px-3 py-2 text-sm text-ink"
            >
              <option value="fixtures">Test fixtures (simulated)</option>
              <option value="live">Live local Python bridge</option>
              <option value="offline">Offline mode</option>
            </select>
          </div>
          <div>
            <label htmlFor="bridge-url" className="block text-xs font-medium text-ink-secondary">
              Loopback URL
            </label>
            <input
              id="bridge-url"
              type="text"
              value={urlInput}
              onChange={(e) => setUrlInput(e.target.value)}
              disabled={targetMode !== 'live'}
              placeholder="http://127.0.0.1:8765"
              className="mt-1 w-full rounded-[var(--radius-control)] border border-line-strong bg-canvas px-3 py-2 font-mono text-sm text-ink disabled:cursor-not-allowed disabled:opacity-50"
            />
          </div>
          <div>
            <label htmlFor="bridge-token" className="block text-xs font-medium text-ink-secondary">
              Session token (in-memory only)
            </label>
            <input
              id="bridge-token"
              type="password"
              value={tokenInput}
              onChange={(e) => setTokenInput(e.target.value)}
              disabled={targetMode !== 'live'}
              placeholder="Paste token from bridge console"
              autoComplete="off"
              className="mt-1 w-full rounded-[var(--radius-control)] border border-line-strong bg-canvas px-3 py-2 font-mono text-sm text-ink disabled:cursor-not-allowed disabled:opacity-50"
            />
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-xs text-ink-muted">
            Connection state: <span className="font-mono text-ink-secondary">{connectionState}</span>
          </span>
          <button
            type="submit"
            className="rounded-[var(--radius-control)] bg-accent px-4 py-2 text-xs font-semibold text-canvas hover:bg-accent-hover"
          >
            Apply connection
          </button>
        </div>
      </form>

      {/* Preferences */}
      <form
        onSubmit={(e) => void handleSavePrefs(e)}
        className="rounded-[var(--radius-panel)] border border-line bg-surface p-5 space-y-4"
      >
        <h3 className="text-sm font-semibold text-ink">Voice, retention & safety</h3>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <div>
            <label htmlFor="set-audio" className="block text-xs font-medium text-ink-secondary">
              Audio input device
            </label>
            <input
              id="set-audio"
              type="text"
              value={audioDevice}
              onChange={(e) => setAudioDevice(e.target.value)}
              className="mt-1 w-full rounded-[var(--radius-control)] border border-line-strong bg-canvas px-3 py-2 text-sm text-ink"
            />
          </div>

          <div>
            <label htmlFor="set-lang" className="block text-xs font-medium text-ink-secondary">
              Speech language
            </label>
            <select
              id="set-lang"
              value={voiceLang}
              onChange={(e) => setVoiceLang(e.target.value)}
              className="mt-1 w-full rounded-[var(--radius-control)] border border-line-strong bg-canvas px-3 py-2 text-sm text-ink"
            >
              <option value="en-US">English (en-US)</option>
              <option value="ta-IN">Tamil (ta-IN, experimental)</option>
            </select>
          </div>

          <div>
            <label htmlFor="set-speed" className="block text-xs font-medium text-ink-secondary">
              TTS speed ({ttsSpeed.toFixed(1)}x)
            </label>
            <input
              id="set-speed"
              type="range"
              min="0.7"
              max="1.5"
              step="0.1"
              value={ttsSpeed}
              onChange={(e) => setTtsSpeed(Number(e.target.value))}
              className="mt-2.5 w-full accent-accent"
            />
          </div>

          <div>
            <label htmlFor="set-ptt" className="block text-xs font-medium text-ink-secondary">
              Push-to-talk key
            </label>
            <input
              id="set-ptt"
              type="text"
              value={pttKey}
              onChange={(e) => setPttKey(e.target.value)}
              className="mt-1 w-full rounded-[var(--radius-control)] border border-line-strong bg-canvas px-3 py-2 font-mono text-sm text-ink"
            />
          </div>

          <div>
            <label htmlFor="set-retention" className="block text-xs font-medium text-ink-secondary">
              History retention (days)
            </label>
            <input
              id="set-retention"
              type="number"
              min={1}
              max={365}
              value={retentionDays}
              onChange={(e) => setRetentionDays(Number(e.target.value))}
              className="mt-1 w-full rounded-[var(--radius-control)] border border-line-strong bg-canvas px-3 py-2 font-mono text-sm text-ink tabular-nums"
            />
          </div>

          <div>
            <label htmlFor="set-reserve" className="block text-xs font-medium text-ink-secondary">
              Quota reserve margin (%)
            </label>
            <input
              id="set-reserve"
              type="number"
              min={0}
              max={50}
              value={reserveMargin}
              onChange={(e) => setReserveMargin(Number(e.target.value))}
              className="mt-1 w-full rounded-[var(--radius-control)] border border-line-strong bg-canvas px-3 py-2 font-mono text-sm text-ink tabular-nums"
            />
          </div>

          <div>
            <label htmlFor="set-policy" className="block text-xs font-medium text-ink-secondary">
              Default policy tier
            </label>
            <select
              id="set-policy"
              value={policyTier}
              onChange={(e) => setPolicyTier(e.target.value as PolicyTier)}
              className="mt-1 w-full rounded-[var(--radius-control)] border border-line-strong bg-canvas px-3 py-2 text-sm text-ink"
            >
              <option value="R0">R0 — Read-only (recommended)</option>
              <option value="R1">R1 — Scoped reversible</option>
            </select>
          </div>

          <div className="sm:col-span-2">
            <label htmlFor="set-workspace" className="block text-xs font-medium text-ink-secondary">
              Authorized workspace scope (optional)
            </label>
            <input
              id="set-workspace"
              type="text"
              value={workspacePath}
              onChange={(e) => setWorkspacePath(e.target.value)}
              placeholder="Selected disposable project directory"
              className="mt-1 w-full rounded-[var(--radius-control)] border border-line-strong bg-canvas px-3 py-2 font-mono text-sm text-ink"
            />
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line pt-4 text-xs text-ink-muted">
          <span>Excluded inputs enforced: image, camera, video, visual-screen. Paid budget locked at $0.00.</span>
          <button
            type="submit"
            disabled={busyAction}
            className="inline-flex items-center gap-1.5 rounded-[var(--radius-control)] bg-accent px-4 py-2 text-xs font-semibold text-canvas hover:bg-accent-hover disabled:opacity-50"
          >
            <Save className="h-3.5 w-3.5" aria-hidden="true" />
            Save settings
          </button>
        </div>
      </form>
    </div>
  );
}
