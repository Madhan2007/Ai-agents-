import { AlertTriangle, Info, Mic, MicOff, Send, Square, Volume2, VolumeX, X } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { BridgeRequestError } from '../../bridge/httpClient';
import { useJarvis } from '../../context/JarvisContext';
import type { VoiceState, VoiceStatusContract } from '../../types/jarvis';
import { SignalOrb } from '../ui/SignalOrb';

const STATE_ORDER: VoiceState[] = ['IDLE', 'LISTENING', 'TRANSCRIBING', 'REVIEW', 'PROCESSING', 'SPEAKING'];

function mapControllerState(raw?: string): VoiceState {
  switch ((raw ?? '').toLowerCase()) {
    case 'listening':
      return 'LISTENING';
    case 'transcribing':
      return 'TRANSCRIBING';
    case 'review':
      return 'REVIEW';
    case 'processing':
      return 'PROCESSING';
    case 'speaking':
      return 'SPEAKING';
    case 'stopping':
      return 'STOPPING';
    case 'cancelled':
      return 'CANCELLED';
    case 'error':
      return 'ERROR';
    default:
      return 'IDLE';
  }
}

function extractPendingText(status: VoiceStatusContract): string | null {
  const raw = status.pending_transcript;
  if (!raw) return null;
  if (typeof raw === 'string') return raw;
  return typeof raw.text === 'string' ? raw.text : null;
}

function formatBridgeError(err: unknown): { code: string | null; message: string } {
  if (err instanceof BridgeRequestError) {
    return { code: err.errorCode ?? null, message: err.message };
  }
  if (err instanceof Error) {
    return { code: null, message: err.message };
  }
  return { code: null, message: 'Voice operation failed.' };
}

export function VoiceView() {
  const {
    snapshot,
    bridgeMode,
    connectionState,
    getVoiceStatus,
    startVoiceCapture,
    stopVoiceCapture,
    reviewVoiceTranscript,
    speakVoice,
    stopVoiceSpeaking,
    cancelVoiceSession,
    sendChat,
    updateSettings,
    isEmergencyStopped,
    pushToast,
  } = useJarvis();

  const [voiceState, setVoiceState] = useState<VoiceState>('IDLE');
  const [remoteVoiceStatus, setRemoteVoiceStatus] = useState<VoiceStatusContract | null>(null);
  const [pendingTurnId, setPendingTurnId] = useState<string | null>(null);
  const [transcript, setTranscript] = useState('');
  const [voiceError, setVoiceError] = useState<{ code: string | null; message: string } | null>(null);
  const [statusLoading, setStatusLoading] = useState(false);

  const actionLockRef = useRef(false);
  const activeCaptureRef = useRef(false);
  const mountedRef = useRef(true);
  const cancelRef = useRef(cancelVoiceSession);

  useEffect(() => {
    cancelRef.current = cancelVoiceSession;
  }, [cancelVoiceSession]);

  const isLive = bridgeMode === 'live';
  const isFixtures = bridgeMode === 'fixtures';
  const isDisconnected = bridgeMode === 'offline' || (isLive && connectionState === 'disconnected');
  const muted = Boolean(snapshot?.settings.voice_muted ?? remoteVoiceStatus?.muted);
  const workerConnected = Boolean(remoteVoiceStatus?.voice_worker_connected);
  const captureReady = isFixtures || Boolean(workerConnected && (remoteVoiceStatus?.capture_ready ?? true));
  const sttReady = isFixtures || Boolean(workerConnected && (remoteVoiceStatus?.stt_ready ?? true));
  const ttsReady = Boolean(workerConnected && remoteVoiceStatus?.tts_ready);
  const deviceName = remoteVoiceStatus?.audio_device ?? snapshot?.settings.audio_device ?? 'System Default Microphone';
  const language = remoteVoiceStatus?.language ?? snapshot?.settings.voice_language ?? 'en-US';
  const pttKey = remoteVoiceStatus?.push_to_talk_key ?? snapshot?.settings.push_to_talk_key ?? 'Space';

  const lastAssistantReply = [...(snapshot?.messages ?? [])]
    .reverse()
    .find((m) => m.role === 'assistant' && m.content.trim().length > 0)?.content;

  const refreshVoiceStatus = useCallback(async () => {
    if (bridgeMode === 'offline') {
      setRemoteVoiceStatus(null);
      return;
    }
    setStatusLoading(true);
    try {
      const status = await getVoiceStatus();
      if (!mountedRef.current) return;
      setRemoteVoiceStatus(status);
      if (status) {
        const mapped = mapControllerState(status.state);
        const pendingText = extractPendingText(status);
        if (pendingText !== null && status.review_required) {
          setTranscript((prev) => (prev.trim() ? prev : pendingText));
          setPendingTurnId(status.turn_id ?? 'pending-review');
          setVoiceState('REVIEW');
        } else {
          setVoiceState(mapped === 'LISTENING' ? 'LISTENING' : mapped === 'SPEAKING' ? 'SPEAKING' : 'IDLE');
        }
        activeCaptureRef.current = Boolean(status.microphone_active || mapped === 'LISTENING');
      }
    } finally {
      if (mountedRef.current) setStatusLoading(false);
    }
  }, [bridgeMode, getVoiceStatus]);

  useEffect(() => {
    mountedRef.current = true;
    void refreshVoiceStatus();
    return () => {
      mountedRef.current = false;
      if (activeCaptureRef.current) {
        activeCaptureRef.current = false;
        void cancelRef.current('view_unmounted', false).catch(() => undefined);
      }
    };
  }, [refreshVoiceStatus, connectionState]);

  useEffect(() => {
    if (isEmergencyStopped) {
      activeCaptureRef.current = false;
      setVoiceState('IDLE');
      setPendingTurnId(null);
      setVoiceError({ code: 'EMERGENCY_STOPPED', message: 'Emergency stop is active. Voice capture and playback are halted.' });
    }
  }, [isEmergencyStopped]);

  const canStartCapture =
    !isEmergencyStopped &&
    !isDisconnected &&
    (isFixtures || (workerConnected && captureReady && sttReady));

  const startCapture = async () => {
    if (actionLockRef.current) return;
    if (isEmergencyStopped) {
      setVoiceError({ code: 'EMERGENCY_STOPPED', message: 'Cannot start voice capture while emergency stop is active.' });
      return;
    }
    if (isDisconnected) {
      setVoiceError({ code: 'BRIDGE_DISCONNECTED', message: 'Local Python bridge is disconnected. Use typed input once reconnected.' });
      return;
    }
    if (isLive && !workerConnected) {
      setVoiceError({
        code: 'VOICE_WORKER_UNAVAILABLE',
        message: 'Local voice session controller is not attached. No simulated transcript or cloud fallback was used.',
      });
      return;
    }

    actionLockRef.current = true;
    setVoiceError(null);
    try {
      const res = await startVoiceCapture({ language });
      if (!mountedRef.current) return;
      if (!res.ok) {
        activeCaptureRef.current = false;
        setVoiceState('ERROR');
        setVoiceError({
          code: res.error_code ?? null,
          message: res.error_message ?? 'Unable to start local voice capture.',
        });
        return;
      }
      activeCaptureRef.current = true;
      setPendingTurnId(res.turn_id ?? null);
      setVoiceState('LISTENING');
    } catch (err) {
      if (!mountedRef.current) return;
      activeCaptureRef.current = false;
      setVoiceState('ERROR');
      setVoiceError(formatBridgeError(err));
    } finally {
      actionLockRef.current = false;
    }
  };

  const stopCaptureAndTranscribe = async () => {
    if (actionLockRef.current || voiceState !== 'LISTENING') return;
    actionLockRef.current = true;
    setVoiceState('TRANSCRIBING');
    setVoiceError(null);
    try {
      const res = await stopVoiceCapture(15);
      if (!mountedRef.current) return;
      activeCaptureRef.current = false;
      if (!res.ok) {
        setVoiceState(res.error_code === 'CANCELLED' ? 'IDLE' : 'ERROR');
        setVoiceError({
          code: res.error_code ?? null,
          message: res.error_message ?? 'Transcription failed. No sample transcript was substituted.',
        });
        return;
      }
      const text = res.transcript?.text?.trim() ?? '';
      if (!text) {
        setVoiceState('IDLE');
        setPendingTurnId(null);
        setVoiceError({
          code: res.error_code ?? 'EMPTY_TRANSCRIPT',
          message: 'No speech transcript was produced. Retry capture or type your command below.',
        });
        return;
      }
      setTranscript(text);
      setPendingTurnId(res.turn_id ?? 'pending-review');
      setVoiceState('REVIEW');
    } catch (err) {
      if (!mountedRef.current) return;
      activeCaptureRef.current = false;
      setVoiceState('ERROR');
      setVoiceError(formatBridgeError(err));
    } finally {
      actionLockRef.current = false;
    }
  };

  const handleCancelSession = async () => {
    if (actionLockRef.current && voiceState !== 'LISTENING' && voiceState !== 'TRANSCRIBING') return;
    actionLockRef.current = true;
    try {
      activeCaptureRef.current = false;
      const status = await cancelVoiceSession('user_cancelled', true);
      if (!mountedRef.current) return;
      if (status) setRemoteVoiceStatus(status);
      setPendingTurnId(null);
      setTranscript('');
      setVoiceState('IDLE');
      setVoiceError(null);
      pushToast('info', 'Voice session cancelled.');
    } catch (err) {
      if (!mountedRef.current) return;
      setVoiceError(formatBridgeError(err));
    } finally {
      actionLockRef.current = false;
    }
  };

  const handleStopSpeaking = async () => {
    if (actionLockRef.current) return;
    actionLockRef.current = true;
    try {
      const status = await stopVoiceSpeaking('user_stopped_tts');
      if (!mountedRef.current) return;
      if (status) setRemoteVoiceStatus(status);
      setVoiceState(pendingTurnId ? 'REVIEW' : 'IDLE');
      pushToast('info', 'Speech playback stopped.');
    } catch (err) {
      if (!mountedRef.current) return;
      setVoiceError(formatBridgeError(err));
    } finally {
      actionLockRef.current = false;
    }
  };

  const handleSpeakReply = async () => {
    if (actionLockRef.current || !lastAssistantReply) return;
    if (isEmergencyStopped) {
      setVoiceError({ code: 'EMERGENCY_STOPPED', message: 'Cannot speak while emergency stop is active.' });
      return;
    }
    if (muted) {
      setVoiceError({ code: 'MUTED', message: 'Voice output is muted. Unmute TTS before speaking.' });
      return;
    }
    actionLockRef.current = true;
    setVoiceError(null);
    setVoiceState('SPEAKING');
    try {
      const res = await speakVoice({ text: lastAssistantReply });
      if (!mountedRef.current) return;
      if (!res.ok) {
        setVoiceState(pendingTurnId ? 'REVIEW' : 'IDLE');
        setVoiceError({
          code: res.error_code ?? null,
          message: res.error_message ?? 'Local TTS playback failed.',
        });
        return;
      }
      setVoiceState(mapControllerState(res.state) === 'SPEAKING' ? 'SPEAKING' : pendingTurnId ? 'REVIEW' : 'IDLE');
    } catch (err) {
      if (!mountedRef.current) return;
      setVoiceState(pendingTurnId ? 'REVIEW' : 'IDLE');
      setVoiceError(formatBridgeError(err));
    } finally {
      actionLockRef.current = false;
    }
  };

  const handleDiscardTranscript = async () => {
    if (actionLockRef.current) return;
    actionLockRef.current = true;
    try {
      if (pendingTurnId && !isDisconnected) {
        await reviewVoiceTranscript({ accepted: false });
      }
      if (!mountedRef.current) return;
      setTranscript('');
      setPendingTurnId(null);
      setVoiceError(null);
      setVoiceState('IDLE');
    } catch (err) {
      if (!mountedRef.current) return;
      setVoiceError(formatBridgeError(err));
    } finally {
      actionLockRef.current = false;
    }
  };

  const handleDispatchTranscript = async () => {
    if (actionLockRef.current) return;
    const text = transcript.trim();
    if (!text) {
      setVoiceError({ code: 'EMPTY_TRANSCRIPT', message: 'Transcript is empty. Capture audio or type a command.' });
      return;
    }
    if (isEmergencyStopped) {
      setVoiceError({ code: 'EMERGENCY_STOPPED', message: 'Emergency stop is active. Resume before submitting commands.' });
      return;
    }

    actionLockRef.current = true;
    setVoiceState('PROCESSING');
    setVoiceError(null);
    try {
      if (pendingTurnId) {
        const res = await reviewVoiceTranscript({
          accepted: true,
          edited_text: text,
          speak_reply: false,
        });
        if (!mountedRef.current) return;
        if (!res.ok) {
          setVoiceState('REVIEW');
          setVoiceError({
            code: res.error_code ?? null,
            message: res.error_message ?? 'Transcript submission failed.',
          });
          return;
        }
        setTranscript('');
        setPendingTurnId(null);
        setVoiceState('IDLE');
        pushToast('ok', 'Reviewed transcript submitted.');
      } else {
        await sendChat(text, 'voice');
        if (!mountedRef.current) return;
        setTranscript('');
        setVoiceState('IDLE');
      }
    } catch (err) {
      if (!mountedRef.current) return;
      setVoiceState(pendingTurnId ? 'REVIEW' : 'ERROR');
      setVoiceError(formatBridgeError(err));
    } finally {
      actionLockRef.current = false;
    }
  };

  const isListening = voiceState === 'LISTENING';
  const isSpeaking = voiceState === 'SPEAKING';
  const isBusy = voiceState === 'TRANSCRIBING' || voiceState === 'PROCESSING';

  return (
    <div className="space-y-8 py-2">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-2xl font-semibold tracking-tight text-ink">Voice interaction & push-to-talk</h2>
          <p className="mt-1 text-sm text-ink-secondary">
            Local loopback controller. Transcripts always require review before submission.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void updateSettings({ voice_muted: !muted })}
          aria-pressed={muted}
          className="inline-flex items-center gap-1.5 rounded-full bg-surface px-3.5 py-1.5 text-xs font-medium text-ink transition-colors hover:bg-raised"
        >
          {muted ? (
            <VolumeX className="h-3.5 w-3.5 text-warn" aria-hidden="true" />
          ) : (
            <Volume2 className="h-3.5 w-3.5 text-ok" aria-hidden="true" />
          )}
          {muted ? 'Unmute TTS' : 'Mute TTS'}
        </button>
      </div>

      {/* Honest status strip (borderless soft wash) */}
      {isFixtures ? (
        <div role="note" className="flex items-start gap-2.5 rounded-xl bg-warn-soft px-4 py-3 text-xs leading-relaxed text-warn">
          <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>
            Test Fixtures mode — push-to-talk returns a simulated sample transcript for workflow testing only.
            Connect the live local Python bridge for real voice controller calls.
          </span>
        </div>
      ) : isDisconnected ? (
        <div role="alert" className="flex items-start gap-2.5 rounded-xl bg-danger-soft px-4 py-3 text-xs leading-relaxed text-danger">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>
            Local Python bridge is disconnected. Voice capture and TTS are unavailable; no sample transcript or cloud
            fallback is used.
          </span>
        </div>
      ) : !workerConnected && !statusLoading ? (
        <div role="note" className="flex items-start gap-2.5 rounded-xl bg-warn-soft px-4 py-3 text-xs leading-relaxed text-warn">
          <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>
            {remoteVoiceStatus?.note ??
              'Local voice session controller is not attached on the bridge. Typed input remains fully operational.'}
          </span>
        </div>
      ) : null}

      {/* Centered Signal Orb stage (open canvas, zero boxes) */}
      <section className="flex flex-col items-center py-4 text-center">
        <SignalOrb state={voiceState} muted={muted} unavailable={!isListening && !canStartCapture}>
          <button
            type="button"
            disabled={isBusy || isEmergencyStopped || (!isListening && !canStartCapture)}
            onClick={() => void (isListening ? stopCaptureAndTranscribe() : startCapture())}
            aria-label={isListening ? 'Stop listening and transcribe' : 'Start push-to-talk listening'}
            className={`flex h-16 w-16 shrink-0 flex-col items-center justify-center rounded-full transition-colors ${
              isListening
                ? 'bg-danger text-white'
                : 'bg-ink text-canvas hover:opacity-85'
            } disabled:cursor-not-allowed disabled:bg-raised disabled:text-ink-muted`}
          >
            {isListening ? (
              <MicOff className="h-5 w-5" aria-hidden="true" />
            ) : (
              <Mic className="h-5 w-5" aria-hidden="true" />
            )}
            <span className="mt-0.5 text-[10px] font-medium">
              {isListening ? 'Stop' : isFixtures ? 'Preview' : 'Talk'}
            </span>
          </button>
        </SignalOrb>

        <p className="mt-4 text-base font-medium text-ink">
          {voiceState === 'IDLE' && (canStartCapture ? 'Ready for push-to-talk' : 'Voice capture unavailable')}
          {voiceState === 'LISTENING' && 'Capturing audio on local bridge…'}
          {voiceState === 'TRANSCRIBING' && 'Transcribing locally…'}
          {voiceState === 'REVIEW' && 'Review transcript before sending'}
          {voiceState === 'PROCESSING' && 'Submitting reviewed transcript…'}
          {voiceState === 'SPEAKING' && 'Speaking reply locally…'}
          {voiceState === 'ERROR' && 'Voice error — typed input ready'}
        </p>

        <ol className="mt-3 flex flex-wrap justify-center gap-x-4 gap-y-1 text-[11px]" aria-label="Voice pipeline state">
          {STATE_ORDER.map((s) => (
            <li
              key={s}
              aria-current={voiceState === s ? 'step' : undefined}
              className={`font-mono ${
                voiceState === s
                  ? s === 'LISTENING'
                    ? 'font-semibold text-danger'
                    : 'font-semibold text-accent'
                  : 'text-ink-muted/70'
              }`}
            >
              {s}
            </li>
          ))}
        </ol>

        <div className="mt-5 flex flex-wrap justify-center gap-2">
          <button
            type="button"
            disabled={!isListening && !isBusy && !pendingTurnId}
            onClick={() => void handleCancelSession()}
            className="inline-flex items-center gap-1.5 rounded-full bg-surface px-4 py-1.5 text-xs font-medium text-ink hover:bg-raised disabled:cursor-not-allowed disabled:opacity-40"
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />
            Cancel
          </button>
          <button
            type="button"
            disabled={isEmergencyStopped || muted || !lastAssistantReply || isBusy || isListening || (isLive && !ttsReady)}
            onClick={() => void handleSpeakReply()}
            className="inline-flex items-center gap-1.5 rounded-full bg-surface px-4 py-1.5 text-xs font-medium text-ink hover:bg-raised disabled:cursor-not-allowed disabled:opacity-40"
          >
            <Volume2 className="h-3.5 w-3.5" aria-hidden="true" />
            Speak reply
          </button>
          <button
            type="button"
            disabled={!isSpeaking}
            onClick={() => void handleStopSpeaking()}
            className="inline-flex items-center gap-1.5 rounded-full bg-danger-soft px-4 py-1.5 text-xs font-medium text-danger hover:bg-danger hover:text-white disabled:cursor-not-allowed disabled:bg-surface disabled:text-ink-muted"
          >
            <Square className="h-3.5 w-3.5" aria-hidden="true" />
            Stop audio
          </button>
        </div>

        <p className="mt-4 text-xs text-ink-muted">
          {isFixtures ? 'Fixture preview' : workerConnected ? 'Controller attached' : 'Controller unavailable'}
          {' · '}Capture {captureReady ? 'on' : 'off'} / STT {sttReady ? 'on' : 'off'} / TTS {ttsReady ? 'on' : 'off'}
          {' · '}{deviceName} ({language}, key {pttKey})
        </p>
      </section>

      {/* Open transcript review & typed fallback surface */}
      <section className="mx-auto w-full max-w-2xl space-y-2.5">
        <div className="flex items-baseline justify-between gap-2">
          <label htmlFor="voice-transcript" className="text-sm font-semibold text-ink">
            Transcript review & typed fallback
          </label>
          {pendingTurnId ? <span className="text-xs font-medium text-warn">Review required</span> : null}
        </div>
        <textarea
          id="voice-transcript"
          rows={4}
          value={transcript}
          onChange={(e) => {
            setTranscript(e.target.value);
            if (e.target.value && voiceState === 'IDLE') setVoiceState('REVIEW');
          }}
          placeholder={
            isFixtures
              ? 'Transcript appears here after push-to-talk preview, or type directly…'
              : 'Transcript appears here after local capture, or type directly…'
          }
          className="w-full rounded-2xl bg-surface p-4 text-sm leading-relaxed text-ink placeholder:text-ink-muted focus:bg-elevated focus:outline-none focus:ring-2 focus:ring-accent/40"
        />
        {voiceError ? (
          <p role="alert" className="rounded-xl bg-danger-soft px-3.5 py-2.5 text-xs text-danger">
            {voiceError.code ? <span className="mr-1.5 font-mono font-semibold">[{voiceError.code}]</span> : null}
            {voiceError.message}
          </p>
        ) : null}
        <div className="flex justify-end gap-2 pt-1">
          <button
            type="button"
            onClick={() => void handleDiscardTranscript()}
            className="rounded-full px-4 py-2 text-xs font-medium text-ink-secondary hover:bg-surface hover:text-ink"
          >
            Clear
          </button>
          <button
            type="button"
            disabled={!transcript.trim() || isBusy || isListening || isEmergencyStopped}
            onClick={() => void handleDispatchTranscript()}
            className="inline-flex items-center gap-1.5 rounded-full bg-ink px-5 py-2 text-xs font-medium text-canvas hover:opacity-85 disabled:cursor-not-allowed disabled:bg-raised disabled:text-ink-muted"
          >
            <Send className="h-3.5 w-3.5" aria-hidden="true" />
            Send transcript
          </button>
        </div>
      </section>
    </div>
  );
}
