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
  const [bridgeMode, setBridgeMode] = useState<BridgeMode>(initialClient?.mode ?? 'fixtures');
  const [connectionState, setConnectionState] = useState<ConnectionState>(
    initialClient?.mode === 'live' ? 'connected' : initialClient?.mode === 'offline' ? 'offline' : 'fixtures',
  );
  const [bridgeUrl, setBridgeUrl] = useState('http://127.0.0.1:8765');
  const [sessionToken, setSessionToken] = useState('');
  const [stopModalOpen, setStopModalOpen] = useState(false);
  const [lastStopResult, setLastStopResult] = useState<EmergencyStopResult | null>(null);
  const [busyAction, setBusyAction] = useState(false);
  const [streamingDraft, setStreamingDraft] = useState<string | null>(null);
  const [toasts, setToasts] = useState<ToastNotice[]>([]);

  const clientRef = useRef<JarvisBridgeClient>(initialClient ?? new FixtureBridgeClient());
  const streamAbortRef = useRef<AbortController | null>(null);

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
    setLoading(true);
    setError(null);
    try {
      const next = await clientRef.current.getSnapshot();
      setSnapshot(next);
      setConnectionState(bridgeMode === 'live' ? 'connected' : 'fixtures');
      syncTrayState(next);
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Unable to reach local bridge.';
      setError(msg);
      if (bridgeMode === 'live') setConnectionState('disconnected');
    } finally {
      setLoading(false);
    }
  }, [bridgeMode, syncTrayState]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // Lightweight live-mode heartbeat & automatic reconnection with bounded backoff
  useEffect(() => {
    if (bridgeMode !== 'live') return;
    let cancelled = false;
    let timerId: number | undefined;
    let attempts = 0;

    const tick = async () => {
      try {
        await clientRef.current.getHealth();
        if (cancelled) return;
        const wasDisconnected = attempts > 0;
        attempts = 0;
        setConnectionState('connected');
        if (wasDisconnected) {
          const next = await clientRef.current.getSnapshot();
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
  }, [bridgeMode, pushToast, syncTrayState]);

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
      const targetUrl = (url ?? bridgeUrl).trim();
      const targetToken = token ?? sessionToken;
      setError(null);
      setLoading(true);
      try {
        if (mode === 'offline') {
          setBridgeMode('offline');
          setConnectionState('offline');
          setBridgeUrl(targetUrl);
          setLoading(false);
          pushToast('warn', 'Switched to offline mode.');
          return;
        }
        if (mode === 'fixtures') {
          clientRef.current = new FixtureBridgeClient();
          setBridgeMode('fixtures');
          setConnectionState('fixtures');
          const next = await clientRef.current.getSnapshot();
          setSnapshot(next);
          syncTrayState(next);
          setLoading(false);
          pushToast('info', 'Using Test Fixtures (simulated data).');
          return;
        }
        const http = new HttpBridgeClient(targetUrl, targetToken);
        await http.getHealth();
        const next = await http.getSnapshot();
        clientRef.current = http;
        setBridgeMode('live');
        setConnectionState('connected');
        setBridgeUrl(targetUrl);
        setSessionToken(targetToken);
        setSnapshot(next);
        syncTrayState(next);
        pushToast('ok', 'Connected to live local Python bridge.');
      } catch (err) {
        const msg = err instanceof Error ? err.message : 'Bridge connection failed.';
        setError(msg);
        if (mode === 'live') setConnectionState('disconnected');
        pushToast('danger', msg);
      } finally {
        setLoading(false);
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
      setConnectionState('disconnected');
      pushToast('info', 'Managed local bridge stopped gracefully.');
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to stop managed Python bridge.';
      pushToast('danger', msg);
    }
  }, [pushToast]);

  const runPreflight = useCallback(async (): Promise<PreflightReport | null> => {
    if (bridgeMode === 'offline') return null;
    try {
      return await clientRef.current.getPreflight();
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Preflight check failed.';
      pushToast('warn', msg);
      return null;
    }
  }, [bridgeMode, pushToast]);

  const runAction = useCallback(
    async <T,>(fn: () => Promise<T>, successMessage?: string): Promise<T | undefined> => {
      if (bridgeMode === 'offline') {
        pushToast('warn', 'Offline mode — action blocked until reconnected.');
        return undefined;
      }
      setBusyAction(true);
      setError(null);
      try {
        const result = await fn();
        const next = await clientRef.current.getSnapshot();
        setSnapshot(next);
        setStreamingDraft(null);
        syncTrayState(next);
        if (successMessage) pushToast('ok', successMessage);
        return result;
      } catch (err) {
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
      const streamFn = clientRef.current.streamChat?.bind(clientRef.current);
      if (!streamFn) {
        await runAction(() => clientRef.current.sendChat(text, source));
        return;
      }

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
            if (ev.event === 'message.delta') {
              setStreamingDraft((prev) => (prev ?? '') + ev.data.delta);
            }
          },
          controller.signal,
        );
        const next = await clientRef.current.getSnapshot();
        setSnapshot(next);
        setStreamingDraft(null);
        syncTrayState(next);
      } catch (err) {
        if (!(err instanceof DOMException && err.name === 'AbortError')) {
          const msg = err instanceof Error ? err.message : 'Message dispatch failed.';
          pushToast('danger', msg);
        }
      } finally {
        streamAbortRef.current = null;
        setStreamingDraft(null);
        setBusyAction(false);
      }
    },
    [bridgeMode, pushToast, runAction, syncTrayState],
  );

  const createMemory = useCallback(
    async (input: CreateMemoryInput) => {
      await runAction(() => clientRef.current.createMemory(input), 'Memory saved locally.');
    },
    [runAction],
  );

  const updateMemory = useCallback(
    async (id: string, input: UpdateMemoryInput) => {
      await runAction(() => clientRef.current.updateMemory(id, input), 'Memory updated.');
    },
    [runAction],
  );

  const deleteMemory = useCallback(
    async (id: string) => {
      await runAction(() => clientRef.current.deleteMemory(id), 'Memory deleted.');
    },
    [runAction],
  );

  const decideApproval = useCallback(
    async (grantId: string, decision: 'approve' | 'deny') => {
      const verb = decision === 'approve' ? 'Approval grant consumed.' : 'Action denied and logged.';
      await runAction(() => clientRef.current.decideApproval(grantId, decision), verb);
    },
    [runAction],
  );

  const cancelTask = useCallback(
    async (taskId: string) => {
      await runAction(() => clientRef.current.cancelTask(taskId), 'Cancellation recorded.');
    },
    [runAction],
  );

  const updateSettings = useCallback(
    async (patch: Partial<AppSettings>) => {
      await runAction(() => clientRef.current.updateSettings(patch), 'Settings saved.');
    },
    [runAction],
  );

  const triggerEmergencyStop = useCallback(
    async (reason: string) => {
      setBusyAction(true);
      try {
        abortStream();
        if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
          window.speechSynthesis.cancel();
        }
        if (bridgeMode !== 'offline') {
          const res = await clientRef.current.emergencyStop(reason);
          setLastStopResult(res);
          const next = await clientRef.current.getSnapshot();
          setSnapshot(next);
          syncTrayState(next);
        }
        if (isTauriEnvironment()) {
          await invoke('emergency_stop_bridge').catch(() => undefined);
        }
        pushToast('danger', 'Emergency stop engaged. New dispatches are blocked.');
      } catch (err) {
        const msg = err instanceof Error ? err.message : 'Emergency stop encountered an error.';
        pushToast('danger', msg);
      } finally {
        setBusyAction(false);
      }
    },
    [abortStream, bridgeMode, pushToast, syncTrayState],
  );

  const resumeFromStop = useCallback(async () => {
    await runAction(async () => {
      await clientRef.current.resumeSystem();
      setLastStopResult(null);
      setStopModalOpen(false);
    }, 'JARVIS resumed in safe local-first mode.');
  }, [runAction]);

  const isEmergencyStopped = Boolean(snapshot?.health.emergency_stopped);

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
      stopModalOpen,
      lastStopResult,
      busyAction,
      streamingDraft,
      toasts,
      dismissToast,
      pushToast,
      refresh,
      runPreflight,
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
