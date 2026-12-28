import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { invoke } from '@tauri-apps/api/core';
import { FixtureBridgeClient } from '../bridge/fixtureClient';
import { HttpBridgeClient, isTauriEnvironment } from '../bridge/httpClient';
import type {
  AppSettings,
  BridgeMode,
  ConnectionState,
  CreateMemoryInput,
  EmergencyStopResult,
  InputSource,
  JarvisBridgeClient,
  JarvisSnapshot,
  PreflightReport,
  TrayStateSnapshot,
  UpdateMemoryInput,
  ViewId,
  VoiceReviewRequest,
  VoiceReviewResult,
  VoiceSpeakRequest,
  VoiceSpeakResult,
  VoiceStartRequest,
  VoiceStartResult,
  VoiceStatusContract,
  VoiceStopResult,
} from '../types/jarvis';

export interface ToastNotice {
  id: string;
  tone: 'ok' | 'warn' | 'danger' | 'info';
  text: string;
}

interface TauriBridgeInfo {
  managed: boolean;
  running: boolean;
  url: string;
  token: string | null;
  mode: string;
  emergency_stopped?: boolean;
  stop_reason?: string | null;
}

interface JarvisContextValue {
  activeView: ViewId;
  setActiveView: (view: ViewId) => void;
  snapshot: JarvisSnapshot | null;
  loading: boolean;
  error: string | null;
  bridgeMode: BridgeMode;
  connectionState: ConnectionState;
  bridgeUrl: string;
  hasToken: boolean;
  isEmergencyStopped: boolean;
  stopFailure: string | null;
  stopModalOpen: boolean;
  setStopModalOpen: (open: boolean) => void;
  lastStopResult: EmergencyStopResult | null;
  busyAction: boolean;
  streamingDraft: string | null;
  isStreaming: boolean;
  toasts: ToastNotice[];
  dismissToast: (id: string) => void;
  pushToast: (tone: ToastNotice['tone'], text: string) => void;
  refresh: () => Promise<void>;
  runPreflight: () => Promise<PreflightReport | null>;
  getVoiceStatus: () => Promise<VoiceStatusContract | null>;
  startVoiceCapture: (input?: VoiceStartRequest) => Promise<VoiceStartResult>;
  stopVoiceCapture: (timeoutSec?: number) => Promise<VoiceStopResult>;
  reviewVoiceTranscript: (input: VoiceReviewRequest) => Promise<VoiceReviewResult>;
  speakVoice: (input: VoiceSpeakRequest) => Promise<VoiceSpeakResult>;
  stopVoiceSpeaking: (reason?: string) => Promise<VoiceStatusContract | null>;
  cancelVoiceSession: (reason?: string, clearReview?: boolean) => Promise<VoiceStatusContract | null>;
  connectBridge: (mode: BridgeMode, url?: string, token?: string) => Promise<void>;
  startManagedBridge: () => Promise<void>;
  stopManagedBridge: () => Promise<void>;
  sendChat: (text: string, source: InputSource) => Promise<void>;
  abortStream: () => void;
  createMemory: (input: CreateMemoryInput) => Promise<void>;
  updateMemory: (id: string, input: UpdateMemoryInput) => Promise<void>;
  deleteMemory: (id: string) => Promise<void>;
  decideApproval: (grantId: string, decision: 'approve' | 'deny') => Promise<void>;
  cancelTask: (taskId: string) => Promise<void>;
  updateSettings: (patch: Partial<AppSettings>) => Promise<void>;
  triggerEmergencyStop: (reason: string) => Promise<void>;
  resumeFromStop: () => Promise<void>;
}

const JarvisContext = createContext<JarvisContextValue | null>(null);

interface JarvisProviderProps {
  children: ReactNode;
  initialClient?: JarvisBridgeClient;
}

export function JarvisProvider({ children, initialClient }: JarvisProviderProps) {
  const [activeView, setActiveView] = useState<ViewId>('chat');
  const [snapshot, setSnapshot] = useState<JarvisSnapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [bridgeMode, setBridgeMode] = useState<BridgeMode>(initialClient?.mode ?? 'live');
  const [connectionState, setConnectionState] = useState<ConnectionState>(
    initialClient?.mode === 'live'
      ? 'connected'
      : initialClient?.mode === 'offline'
        ? 'offline'
        : initialClient?.mode === 'fixtures'
          ? 'fixtures'
          : 'disconnected',
  );
  const [bridgeUrl, setBridgeUrl] = useState('http://127.0.0.1:8765');
  const [sessionToken, setSessionToken] = useState('');
  const [clientRevision, setClientRevision] = useState(0);
  const [stopModalOpen, setStopModalOpen] = useState(false);
  const [lastStopResult, setLastStopResult] = useState<EmergencyStopResult | null>(null);
  const [emergencyStopLatched, setEmergencyStopLatched] = useState(false);
  const [stopFailure, setStopFailure] = useState<string | null>(null);
  const [busyAction, setBusyAction] = useState(false);
  const [streamingDraft, setStreamingDraft] = useState<string | null>(null);
  const [toasts, setToasts] = useState<ToastNotice[]>([]);

  const clientRef = useRef<JarvisBridgeClient | null>(initialClient ?? null);
  const streamAbortRef = useRef<AbortController | null>(null);
  const autoStartAttemptedRef = useRef(false);
  const connectAttemptIdRef = useRef(0);
  const emergencyStopLatchedRef = useRef(false);

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const pushToast = useCallback((tone: ToastNotice['tone'], text: string) => {
    const id = `toast-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
    setToasts((prev) => [{ id, tone, text }, ...prev].slice(0, 4));
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 4500);
  }, []);

  const syncTrayState = useCallback((next: JarvisSnapshot) => {
    if (!isTauriEnvironment()) return;
    const pending = next.approvals.filter((a) => !a.consumed_at && a.decision === 'pending').length;
    const active = next.tasks.filter((t) =>
      ['RECEIVED', 'ROUTED', 'WAITING_APPROVAL', 'RUNNING', 'VERIFYING'].includes(t.status),
    ).length;
    const trayPayload: TrayStateSnapshot = {
      voice_state: 'idle',
      tooltip: next.health.emergency_stopped
        ? 'JARVIS — Emergency Stop Active'
        : `JARVIS — ${next.health.mode === 'live' ? 'Live' : 'Fixtures'} (${active} active, ${pending} approval)`,
      microphone_active: false,
      muted: next.settings.voice_muted,
      backend_connected: next.health.backend_loaded,
      emergency_stopped: next.health.emergency_stopped,
      pending_approvals: pending,
      active_tasks: active,
    };
    void invoke('update_tray_status', { trayState: trayPayload }).catch(() => undefined);
  }, []);

  const refresh = useCallback(async () => {
    if (bridgeMode === 'offline') {
      setLoading(false);
      setConnectionState('offline');
      setError('Offline mode active. Reconnect to the local bridge or switch to Test Fixtures.');
      return;
    }
    const client = clientRef.current;
    if (!client) {
      setLoading(false);
      setConnectionState('disconnected');
      setError((prev) =>
        prev ??
        (isTauriEnvironment()
          ? 'Local Python bridge is not running. Start the local bridge in Settings to connect.'
          : 'Live local bridge is not connected. Start jarvis_desktop_bridge/server.py and enter its session token in Settings.'),
      );
      return;
    }
    const attemptId = connectAttemptIdRef.current;
    setLoading(true);
    setError(null);
    try {
      const next = await client.getSnapshot();
      if (attemptId !== connectAttemptIdRef.current || clientRef.current !== client) return;
      if (next.health.emergency_stopped) {
        emergencyStopLatchedRef.current = true;
        setEmergencyStopLatched(true);
      }
      setSnapshot(next);
      setConnectionState(client.mode === 'live' ? 'connected' : 'fixtures');
      syncTrayState(next);
    } catch (err) {
      if (attemptId !== connectAttemptIdRef.current || clientRef.current !== client) return;
      const msg = err instanceof Error ? err.message : 'Unable to reach local bridge.';
      setError(msg);
      if (client.mode === 'live') setConnectionState('disconnected');
    } finally {
      if (attemptId === connectAttemptIdRef.current) {
        setLoading(false);
      }
    }
  }, [bridgeMode, syncTrayState]);

  // Initial startup: attach to injected client, or auto-start/attach real local bridge in Tauri.
  // Never silently fall back to Test Fixtures.
  useEffect(() => {
    if (initialClient) {
      void refresh();
      return;
    }
    if (autoStartAttemptedRef.current) return;
    autoStartAttemptedRef.current = true;

    if (!isTauriEnvironment()) {
      setLoading(false);
      setConnectionState('disconnected');
      setError(
        'Live local bridge is not connected. Start jarvis_desktop_bridge/server.py and paste its ephemeral session token in Settings.',
      );
      return;
    }

    let cancelled = false;
    const bootstrapLiveBridge = async () => {
      setLoading(true);
      setError(null);
      try {
        let info = await invoke<TauriBridgeInfo>('get_bridge_info');
        if (!info.running || !info.token) {
          info = await invoke<TauriBridgeInfo>('start_local_bridge', { port: 8765 });
        }
        if (cancelled) return;
        if (!info.running || !info.token) {
          throw new Error('Local Python bridge did not return a running session token.');
        }
        const http = new HttpBridgeClient(info.url, info.token);
        await http.getHealth();
        const next = await http.getSnapshot();
        if (cancelled) return;
        if (info.emergency_stopped || next.health.emergency_stopped) {
          emergencyStopLatchedRef.current = true;
          setEmergencyStopLatched(true);
        }
        clientRef.current = http;
        setBridgeMode('live');
        setConnectionState('connected');
        setBridgeUrl(info.url);
        setSessionToken(info.token);
        setSnapshot(next);
        setClientRevision((r) => r + 1);
        syncTrayState(next);
      } catch (err) {
        if (cancelled) return;
        const msg = err instanceof Error ? err.message : 'Failed to start local Python bridge.';
        clientRef.current = null;
        setSnapshot(null);
        setBridgeMode('live');
        setConnectionState('disconnected');
        setError(msg);
        pushToast('danger', msg);
      } finally {
        if (!cancelled) setLoading(false);
      }
    };

    void bootstrapLiveBridge();
    return () => {
      cancelled = true;
    };
  }, [initialClient, pushToast, refresh, syncTrayState]);

  // Lightweight live-mode heartbeat & automatic reconnection with bounded backoff
  useEffect(() => {
    if (bridgeMode !== 'live' || !clientRef.current || clientRef.current.mode !== 'live') return;
    let cancelled = false;
    let timerId: number | undefined;
    let attempts = 0;

    const tick = async () => {
      const client = clientRef.current;
      if (!client || client.mode !== 'live') return;
      try {
        await client.getHealth();
        if (cancelled) return;
        const wasDisconnected = attempts > 0;
        attempts = 0;
        setConnectionState('connected');
        if (wasDisconnected) {
          const next = await client.getSnapshot();
          if (!cancelled) {
            setSnapshot(next);
            setError(null);
            syncTrayState(next);
            pushToast('ok', 'Reconnected to local Python bridge.');
          }
        }
        timerId = window.setTimeout(() => void tick(), 10000);
      } catch {
        if (cancelled) return;
        attempts += 1;
        setConnectionState(attempts <= 3 ? 'reconnecting' : 'disconnected');
        const backoff = Math.min(15000, 1500 * Math.pow(1.6, attempts - 1));
        timerId = window.setTimeout(() => void tick(), backoff);
      }
    };

    timerId = window.setTimeout(() => void tick(), 10000);
    return () => {
      cancelled = true;
      if (timerId !== undefined) window.clearTimeout(timerId);
    };
  }, [bridgeMode, clientRevision, pushToast, syncTrayState]);

  // Global keyboard shortcut: Ctrl/Cmd + Shift + X triggers Emergency Stop dialog immediately
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.shiftKey && e.key.toLowerCase() === 'x') {
        e.preventDefault();
        setStopModalOpen(true);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  const connectBridge = useCallback(
    async (mode: BridgeMode, url?: string, token?: string) => {
      const attemptId = ++connectAttemptIdRef.current;
      const targetUrl = (url ?? bridgeUrl).trim();
      const targetToken = token ?? sessionToken;

      // Cancel any in-flight stream before switching bridge clients or modes.
      streamAbortRef.current?.abort();
      streamAbortRef.current = null;
      setStreamingDraft(null);
      setError(null);
      setLoading(true);

      if (mode === 'offline') {
        clientRef.current = null;
        setSnapshot(null);
        setBridgeMode('offline');
        setConnectionState('offline');
        setBridgeUrl(targetUrl);
        setSessionToken('');
        setClientRevision((r) => r + 1);
        setLoading(false);
        pushToast('warn', 'Switched to offline mode.');
        return;
      }

      if (mode === 'fixtures') {
        try {
          const fixture = new FixtureBridgeClient();
          const next = await fixture.getSnapshot();
          if (attemptId !== connectAttemptIdRef.current) return;
          clientRef.current = fixture;
          setBridgeMode('fixtures');
          setConnectionState('fixtures');
          setSessionToken('');
          setSnapshot(next);
          setClientRevision((r) => r + 1);
          syncTrayState(next);
          pushToast('info', 'Using Test Fixtures (simulated data).');
        } catch (err) {
          if (attemptId !== connectAttemptIdRef.current) return;
          const msg = err instanceof Error ? err.message : 'Failed to initialize Test Fixtures.';
          clientRef.current = null;
          setSnapshot(null);
          setConnectionState('disconnected');
          setError(msg);
          pushToast('danger', msg);
        } finally {
          if (attemptId === connectAttemptIdRef.current) {
            setLoading(false);
          }
        }
        return;
      }

      // Live transition: fail closed immediately so prior fixture client, snapshot,
      // banner, counts, and mutable actions can never survive a failed attempt.
      clientRef.current = null;
      setSnapshot(null);
      setBridgeMode('live');
      setConnectionState('disconnected');
      setBridgeUrl(targetUrl);
      setSessionToken('');
      setClientRevision((r) => r + 1);

      try {
        const http = new HttpBridgeClient(targetUrl, targetToken);
        await http.getHealth();
        if (attemptId !== connectAttemptIdRef.current) return;
        let next = await http.getSnapshot();
        if (attemptId !== connectAttemptIdRef.current) return;

        // Fail closed: if stop is latched locally (e.g., across reconnect/restart)
        // and the newly connected bridge does not yet report stopped, re-apply it.
        if (emergencyStopLatchedRef.current && !next.health.emergency_stopped) {
          const reStop = await http.emergencyStop(
            'Re-applied latched emergency stop after reconnect/restart',
          );
          setLastStopResult(reStop);
          next = await http.getSnapshot();
          if (attemptId !== connectAttemptIdRef.current) return;
        } else if (next.health.emergency_stopped) {
          emergencyStopLatchedRef.current = true;
          setEmergencyStopLatched(true);
        }

        clientRef.current = http;
        setBridgeMode('live');
        setConnectionState('connected');
        setBridgeUrl(targetUrl);
        setSessionToken(targetToken);
        setSnapshot(next);
        setClientRevision((r) => r + 1);
        syncTrayState(next);
        if (emergencyStopLatchedRef.current || next.health.emergency_stopped) {
          pushToast('warn', 'Connected to live bridge with emergency stop still latched.');
        } else {
          pushToast('ok', 'Connected to live local Python bridge.');
        }
      } catch (err) {
        if (attemptId !== connectAttemptIdRef.current) return;
        const msg = err instanceof Error ? err.message : 'Bridge connection failed.';
        clientRef.current = null;
        setSnapshot(null);
        setBridgeMode('live');
        setConnectionState('disconnected');
        setSessionToken('');
        setError(msg);
        pushToast('danger', msg);
      } finally {
        if (attemptId === connectAttemptIdRef.current) {
          setLoading(false);
        }
      }
    },
    [bridgeUrl, sessionToken, pushToast, syncTrayState],
  );

  const startManagedBridge = useCallback(async () => {
    if (!isTauriEnvironment()) {
      pushToast('warn', 'Managed bridge startup is only available inside the Tauri desktop app.');
      return;
    }
    try {
      const info = await invoke<TauriBridgeInfo>('start_local_bridge', { port: 8765 });
      if (info.emergency_stopped) {
        emergencyStopLatchedRef.current = true;
        setEmergencyStopLatched(true);
      }
      if (info.running && info.token) {
        await connectBridge('live', info.url, info.token);
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to start managed Python bridge.';
      pushToast('danger', msg);
    }
  }, [connectBridge, pushToast]);

  const stopManagedBridge = useCallback(async () => {
    if (!isTauriEnvironment()) {
      pushToast('warn', 'Managed bridge shutdown is only available inside the Tauri desktop app.');
      return;
    }
    try {
      await invoke<string>('stop_local_bridge');
      connectAttemptIdRef.current += 1;
      clientRef.current = null;
      setSessionToken('');
      setConnectionState('disconnected');
      setClientRevision((r) => r + 1);
      setError('Managed local bridge stopped. Click Start local bridge to restart.');
      pushToast('info', 'Managed local bridge stopped gracefully.');
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to stop managed Python bridge.';
      pushToast('danger', msg);
    }
  }, [pushToast]);

  const runPreflight = useCallback(async (): Promise<PreflightReport | null> => {
    const client = clientRef.current;
    if (bridgeMode === 'offline' || !client) return null;
    try {
      return await client.getPreflight();
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Preflight check failed.';
      pushToast('warn', msg);
      return null;
    }
  }, [bridgeMode, pushToast]);

  const getVoiceStatus = useCallback(async (): Promise<VoiceStatusContract | null> => {
    const client = clientRef.current;
    if (bridgeMode === 'offline' || !client) return null;
    try {
      return await client.getVoiceStatus();
    } catch {
      return null;
    }
  }, [bridgeMode]);

  const requireVoiceClient = useCallback((): JarvisBridgeClient => {
    if (bridgeMode === 'offline') {
      throw new Error('Offline mode active — local bridge is disconnected.');
    }
    const client = clientRef.current;
    if (!client) {
      throw new Error('Local Python bridge is not connected.');
    }
    return client;
  }, [bridgeMode]);

  const startVoiceCapture = useCallback(
    async (input: VoiceStartRequest = {}): Promise<VoiceStartResult> => {
      const client = requireVoiceClient();
      return client.startVoiceCapture(input);
    },
    [requireVoiceClient],
  );

  const stopVoiceCapture = useCallback(
    async (timeoutSec = 15): Promise<VoiceStopResult> => {
      const client = requireVoiceClient();
      return client.stopVoiceCapture(timeoutSec);
    },
    [requireVoiceClient],
  );

  const reviewVoiceTranscript = useCallback(
    async (input: VoiceReviewRequest): Promise<VoiceReviewResult> => {
      const client = requireVoiceClient();
      const result = await client.reviewVoiceTranscript(input);
      if (input.accepted && result.ok) {
        const next = await client.getSnapshot();
        setSnapshot(next);
        syncTrayState(next);
      }
      return result;
    },
    [requireVoiceClient, syncTrayState],
  );

  const speakVoice = useCallback(
    async (input: VoiceSpeakRequest): Promise<VoiceSpeakResult> => {
      const client = requireVoiceClient();
      return client.speakVoice(input);
    },
    [requireVoiceClient],
  );

  const stopVoiceSpeaking = useCallback(
    async (reason = 'tts_interrupted'): Promise<VoiceStatusContract | null> => {
      const client = clientRef.current;
      if (bridgeMode === 'offline' || !client) return null;
      return client.stopVoiceSpeaking(reason);
    },
    [bridgeMode],
  );

  const cancelVoiceSession = useCallback(
    async (reason = 'user_cancelled', clearReview = true): Promise<VoiceStatusContract | null> => {
      const client = clientRef.current;
      if (bridgeMode === 'offline' || !client) return null;
      return client.cancelVoiceSession(reason, clearReview);
    },
    [bridgeMode],
  );

  const runAction = useCallback(
    async <T,>(fn: (client: JarvisBridgeClient) => Promise<T>, successMessage?: string): Promise<T | undefined> => {
      if (bridgeMode === 'offline') {
        pushToast('warn', 'Offline mode — action blocked until reconnected.');
        return undefined;
      }
      const client = clientRef.current;
      if (!client) {
        pushToast('warn', 'Local Python bridge is not connected. Start or connect the bridge in Settings.');
        return undefined;
      }
      const attemptId = connectAttemptIdRef.current;
      setBusyAction(true);
      setError(null);
      try {
        const result = await fn(client);
        const next = await client.getSnapshot();
        if (attemptId !== connectAttemptIdRef.current || clientRef.current !== client) return undefined;
        setSnapshot(next);
        setStreamingDraft(null);
        syncTrayState(next);
        if (successMessage) pushToast('ok', successMessage);
        return result;
      } catch (err) {
        if (attemptId !== connectAttemptIdRef.current || clientRef.current !== client) return undefined;
        const msg = err instanceof Error ? err.message : 'Action failed.';
        pushToast('danger', msg);
        return undefined;
      } finally {
        setBusyAction(false);
      }
    },
    [bridgeMode, pushToast, syncTrayState],
  );

  const abortStream = useCallback(() => {
    streamAbortRef.current?.abort();
    streamAbortRef.current = null;
    setStreamingDraft(null);
  }, []);

  const sendChat = useCallback(
    async (text: string, source: InputSource) => {
      if (bridgeMode === 'offline') {
        pushToast('warn', 'Offline mode — action blocked until reconnected.');
        return;
      }
      const client = clientRef.current;
      if (!client) {
        pushToast('warn', 'Local Python bridge is not connected. Start or connect the bridge in Settings.');
        return;
      }
      const streamFn = client.streamChat?.bind(client);
      if (!streamFn) {
        await runAction((c) => c.sendChat(text, source));
        return;
      }

      const attemptId = connectAttemptIdRef.current;
      setBusyAction(true);
      setError(null);
      setStreamingDraft('');
      const controller = new AbortController();
      streamAbortRef.current = controller;
      try {
        await streamFn(
          text,
          source,
          (ev) => {
            if (attemptId !== connectAttemptIdRef.current || clientRef.current !== client) return;
            if (ev.event === 'message.delta') {
              setStreamingDraft((prev) => (prev ?? '') + ev.data.delta);
            }
          },
          controller.signal,
        );
        const next = await client.getSnapshot();
        if (attemptId !== connectAttemptIdRef.current || clientRef.current !== client) return;
        setSnapshot(next);
        setStreamingDraft(null);
        syncTrayState(next);
      } catch (err) {
        if (attemptId !== connectAttemptIdRef.current || clientRef.current !== client) return;
        if (!(err instanceof DOMException && err.name === 'AbortError')) {
          const msg = err instanceof Error ? err.message : 'Message dispatch failed.';
          pushToast('danger', msg);
        }
      } finally {
        if (streamAbortRef.current === controller) {
          streamAbortRef.current = null;
          setStreamingDraft(null);
        }
        setBusyAction(false);
      }
    },
    [bridgeMode, pushToast, runAction, syncTrayState],
  );

  const createMemory = useCallback(
    async (input: CreateMemoryInput) => {
      await runAction((c) => c.createMemory(input), 'Memory saved locally.');
    },
    [runAction],
  );

  const updateMemory = useCallback(
    async (id: string, input: UpdateMemoryInput) => {
      await runAction((c) => c.updateMemory(id, input), 'Memory updated.');
    },
    [runAction],
  );

  const deleteMemory = useCallback(
    async (id: string) => {
      await runAction((c) => c.deleteMemory(id), 'Memory deleted.');
    },
    [runAction],
  );

  const decideApproval = useCallback(
    async (grantId: string, decision: 'approve' | 'deny') => {
      const verb = decision === 'approve' ? 'Approval grant consumed.' : 'Action denied and logged.';
      await runAction((c) => c.decideApproval(grantId, decision), verb);
    },
    [runAction],
  );

  const cancelTask = useCallback(
    async (taskId: string) => {
      await runAction((c) => c.cancelTask(taskId), 'Cancellation recorded.');
    },
    [runAction],
  );

  const updateSettings = useCallback(
    async (patch: Partial<AppSettings>) => {
      await runAction((c) => c.updateSettings(patch), 'Settings saved.');
    },
    [runAction],
  );

  const triggerEmergencyStop = useCallback(
    async (reason: string) => {
      // Fail closed immediately before awaiting network/IPC calls.
      emergencyStopLatchedRef.current = true;
      setEmergencyStopLatched(true);
      setStopFailure(null);
      setBusyAction(true);

      const failures: string[] = [];
      let stopRes: EmergencyStopResult | null = null;
      let reconciliationRequired = false;

      try {
        abortStream();
        if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
          window.speechSynthesis.cancel();
        }
        const client = clientRef.current;
        if (bridgeMode !== 'offline' && client) {
          try {
            await client.cancelVoiceSession('emergency_stop', true);
          } catch (voiceErr) {
            reconciliationRequired = true;
            failures.push(
              `Voice cancel unverified: ${voiceErr instanceof Error ? voiceErr.message : 'unknown error'}`,
            );
          }

          try {
            stopRes = await client.emergencyStop(reason);
            if (!stopRes.stopped) {
              reconciliationRequired = true;
              failures.push('Bridge did not acknowledge emergency stop.');
            }
            if (stopRes.reconciliation_required) {
              reconciliationRequired = true;
              failures.push(stopRes.error || 'Bridge reported reconciliation required.');
            }
            const next = await client.getSnapshot();
            setSnapshot(next);
            syncTrayState(next);
          } catch (stopErr) {
            reconciliationRequired = true;
            failures.push(
              `Bridge stop unacknowledged: ${stopErr instanceof Error ? stopErr.message : 'unknown error'}`,
            );
          }
        } else {
          reconciliationRequired = true;
          failures.push('Bridge not connected — backend stop could not be acknowledged.');
        }

        if (isTauriEnvironment()) {
          try {
            await invoke('emergency_stop_bridge', { reason });
            connectAttemptIdRef.current += 1;
            clientRef.current = null;
            setSessionToken('');
            setConnectionState('disconnected');
            setClientRevision((r) => r + 1);
          } catch (hostErr) {
            reconciliationRequired = true;
            failures.push(
              `Native bridge termination failed: ${hostErr instanceof Error ? hostErr.message : 'unknown error'}`,
            );
          }
        }

        const errorSummary = failures.length > 0 ? failures.join(' | ') : null;
        setStopFailure(errorSummary);
        setLastStopResult({
          stopped: stopRes ? stopRes.stopped : true,
          reason,
          stopped_at: stopRes?.stopped_at ?? new Date().toISOString(),
          cancelled_tasks: stopRes?.cancelled_tasks ?? 0,
          reconciliation_required: reconciliationRequired,
          ...(errorSummary ? { error: errorSummary } : {}),
        });

        if (errorSummary) {
          pushToast('danger', `Emergency stop latched with reconciliation required: ${errorSummary}`);
        } else {
          pushToast('danger', 'Emergency stop engaged and latched. Explicit resume required.');
        }
      } finally {
        setBusyAction(false);
      }
    },
    [abortStream, bridgeMode, pushToast, syncTrayState],
  );

  const resumeFromStop = useCallback(async () => {
    if (bridgeMode === 'offline' || !clientRef.current) {
      const msg = 'Cannot resume while bridge is disconnected. Reconnect to the live bridge first.';
      setStopFailure(msg);
      pushToast('warn', msg);
      return;
    }

    const client = clientRef.current;
    const attemptId = connectAttemptIdRef.current;
    setBusyAction(true);
    setError(null);
    try {
      await client.resumeSystem();
      const next = await client.getSnapshot();
      if (attemptId !== connectAttemptIdRef.current || clientRef.current !== client) return;
      if (next.health.emergency_stopped) {
        throw new Error('Bridge still reports emergency_stopped=true after resume request.');
      }
      if (isTauriEnvironment()) {
        await invoke('clear_emergency_stop_latch');
      }
      emergencyStopLatchedRef.current = false;
      setEmergencyStopLatched(false);
      setStopFailure(null);
      setLastStopResult(null);
      setSnapshot(next);
      syncTrayState(next);
      setStopModalOpen(false);
      pushToast('ok', 'JARVIS resumed in safe local-first mode.');
    } catch (err) {
      // Fail closed: stop remains latched until an explicit resume succeeds everywhere.
      emergencyStopLatchedRef.current = true;
      setEmergencyStopLatched(true);
      const msg = err instanceof Error ? err.message : 'Resume failed; stop remains latched.';
      setStopFailure(msg);
      pushToast('danger', msg);
    } finally {
      setBusyAction(false);
    }
  }, [bridgeMode, pushToast, syncTrayState]);

  const isEmergencyStopped = emergencyStopLatched || Boolean(snapshot?.health.emergency_stopped);

  const value = useMemo<JarvisContextValue>(
    () => ({
      activeView,
      setActiveView,
      snapshot,
      loading,
      error,
      bridgeMode,
      connectionState,
      bridgeUrl,
      hasToken: Boolean(sessionToken),
      isEmergencyStopped,
      stopFailure,
      stopModalOpen,
      setStopModalOpen,
      lastStopResult,
      busyAction,
      streamingDraft,
      isStreaming: streamingDraft !== null,
      toasts,
      dismissToast,
      pushToast,
      refresh,
      runPreflight,
      getVoiceStatus,
      startVoiceCapture,
      stopVoiceCapture,
      reviewVoiceTranscript,
      speakVoice,
      stopVoiceSpeaking,
      cancelVoiceSession,
      connectBridge,
      startManagedBridge,
      stopManagedBridge,
      sendChat,
      abortStream,
      createMemory,
      updateMemory,
      deleteMemory,
      decideApproval,
      cancelTask,
      updateSettings,
      triggerEmergencyStop,
      resumeFromStop,
    }),
    [
      activeView,
      snapshot,
      loading,
      error,
      bridgeMode,
      connectionState,
      bridgeUrl,
      sessionToken,
      isEmergencyStopped,
      stopFailure,
      stopModalOpen,
      lastStopResult,
      busyAction,
      streamingDraft,
      toasts,
      dismissToast,
      pushToast,
      refresh,
      runPreflight,
      getVoiceStatus,
      startVoiceCapture,
      stopVoiceCapture,
      reviewVoiceTranscript,
      speakVoice,
      stopVoiceSpeaking,
      cancelVoiceSession,
      connectBridge,
      startManagedBridge,
      stopManagedBridge,
      sendChat,
      abortStream,
      createMemory,
      updateMemory,
      deleteMemory,
      decideApproval,
      cancelTask,
      updateSettings,
      triggerEmergencyStop,
      resumeFromStop,
    ],
  );

  return <JarvisContext.Provider value={value}>{children}</JarvisContext.Provider>;
}

export function useJarvis(): JarvisContextValue {
  const ctx = useContext(JarvisContext);
  if (!ctx) throw new Error('useJarvis must be used inside JarvisProvider');
  return ctx;
}
