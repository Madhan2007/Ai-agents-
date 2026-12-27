import { ChevronRight, Mic, MicOff, Send, Square, Volume2, VolumeX } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { useJarvis } from '../../context/JarvisContext';
import type { VoiceState } from '../../types/jarvis';
import { StatusBadge } from '../layout/StatusBadge';

const SAMPLE_UTTERANCES = [
  'what time is it',
  'status',
  'remember Test Tamil and English voice benchmarks',
  'delete temp files',
];

const STATE_ORDER: VoiceState[] = ['IDLE', 'LISTENING', 'TRANSCRIBING', 'REVIEW', 'PROCESSING', 'SPEAKING'];

export function VoiceView() {
  const { snapshot, sendChat, updateSettings, isEmergencyStopped, pushToast } = useJarvis();
  const [voiceState, setVoiceState] = useState<VoiceState>('IDLE');
  const [transcript, setTranscript] = useState('');
  const [voiceError, setVoiceError] = useState<string | null>(null);
  const [sampleIdx, setSampleIdx] = useState(0);
  const timerRef = useRef<number | null>(null);

  const muted = Boolean(snapshot?.settings.voice_muted);
  const deviceName = snapshot?.settings.audio_device ?? 'System Default Microphone';
  const language = snapshot?.settings.voice_language ?? 'en-US';
  const pttKey = snapshot?.settings.push_to_talk_key ?? 'Space';

  useEffect(() => {
    return () => {
      if (timerRef.current) window.clearTimeout(timerRef.current);
      if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
        window.speechSynthesis.cancel();
      }
    };
  }, []);

  useEffect(() => {
    if (isEmergencyStopped) {
      if (timerRef.current) window.clearTimeout(timerRef.current);
      if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
        window.speechSynthesis.cancel();
      }
      setVoiceState('IDLE');
    }
  }, [isEmergencyStopped]);

  const startCapture = () => {
    if (isEmergencyStopped) {
      pushToast('warn', 'Cannot start voice capture while emergency stop is active.');
      return;
    }
    setVoiceError(null);
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }
    setVoiceState('LISTENING');
  };

  const stopCaptureAndTranscribe = () => {
    if (voiceState !== 'LISTENING') return;
    setVoiceState('TRANSCRIBING');
    // Offline-safe deterministic fixture transcription simulation; never sends raw audio externally.
    timerRef.current = window.setTimeout(() => {
      const nextText = SAMPLE_UTTERANCES[sampleIdx % SAMPLE_UTTERANCES.length];
      setSampleIdx((i) => i + 1);
      setTranscript(nextText);
      setVoiceState('REVIEW');
    }, 550);
  };

  const handleStopAll = () => {
    if (timerRef.current) window.clearTimeout(timerRef.current);
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }
    setVoiceState('IDLE');
    pushToast('info', 'Voice capture and speech output stopped.');
  };

  const handleDispatchTranscript = async () => {
    const text = transcript.trim();
    if (!text) {
      setVoiceError('Transcript is empty. Speak again or type a command.');
      return;
    }
    setVoiceState('PROCESSING');
    setVoiceError(null);
    await sendChat(text, 'voice');
    setTranscript('');
    if (!muted && typeof window !== 'undefined' && 'speechSynthesis' in window) {
      setVoiceState('SPEAKING');
      const utter = new SpeechSynthesisUtterance('Command processed. Check the conversation transcript for verified output.');
      utter.rate = snapshot?.settings.tts_speed ?? 1;
      utter.lang = language;
      utter.onend = () => setVoiceState('IDLE');
      utter.onerror = () => setVoiceState('IDLE');
      window.speechSynthesis.speak(utter);
    } else {
      setVoiceState('IDLE');
    }
  };

  const isListening = voiceState === 'LISTENING';
  const isBusy = voiceState === 'TRANSCRIBING' || voiceState === 'PROCESSING';

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-ink">Voice interaction & push-to-talk</h2>
          <p className="text-xs text-ink-secondary">
            Local audio pipeline only. Raw microphone audio is never persisted or sent to cloud APIs by default.
            Voice cannot authorize R2/R3 actions.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void updateSettings({ voice_muted: !muted })}
          aria-pressed={muted}
          className="inline-flex items-center gap-1.5 rounded-[var(--radius-control)] border border-line-strong bg-raised px-3 py-1.5 text-xs font-medium text-ink hover:border-accent/50"
        >
          {muted ? <VolumeX className="h-4 w-4 text-warn" aria-hidden="true" /> : <Volume2 className="h-4 w-4 text-ok" aria-hidden="true" />}
          {muted ? 'Unmute TTS' : 'Mute TTS'}
        </button>
      </div>

      {/* Pipeline state strip */}
      <div className="flex flex-wrap items-center gap-1.5 rounded-[var(--radius-panel)] border border-line bg-surface p-3" aria-label="Voice pipeline state">
        {STATE_ORDER.map((s, idx) => (
          <span key={s} className="inline-flex items-center gap-1.5">
            <StatusBadge
              tone={voiceState === s ? (s === 'LISTENING' ? 'danger' : 'accent') : 'neutral'}
              icon={voiceState === s && (s === 'TRANSCRIBING' || s === 'PROCESSING') ? 'loading' : undefined}
              label={s}
            />
            {idx < STATE_ORDER.length - 1 ? (
              <ChevronRight className="h-3.5 w-3.5 text-ink-muted" aria-hidden="true" />
            ) : null}
          </span>
        ))}
      </div>

      {/* Tactile Push-to-Talk console */}
      <section className="flex flex-col items-center rounded-[var(--radius-panel)] border border-line bg-surface px-6 py-6 text-center">
        <div className="relative flex h-32 w-32 items-center justify-center">
          {isListening ? (
            <span
              className="animate-voice-ring absolute inset-0 rounded-full border-2 border-danger/60 bg-danger-soft/40"
              aria-hidden="true"
            />
          ) : null}
          <button
            type="button"
            disabled={isBusy || isEmergencyStopped}
            onClick={() => (isListening ? stopCaptureAndTranscribe() : startCapture())}
            aria-label={isListening ? 'Stop listening and transcribe' : 'Start push-to-talk listening'}
            className={`relative z-10 flex h-24 w-24 flex-col items-center justify-center rounded-full border-2 transition-colors ${
              isListening
                ? 'border-danger bg-danger text-white'
                : 'border-accent/60 bg-accent-soft text-accent hover:bg-accent hover:text-canvas'
            } disabled:opacity-45`}
          >
            {isListening ? (
              <MicOff className="h-8 w-8" aria-hidden="true" />
            ) : (
              <Mic className="h-8 w-8" aria-hidden="true" />
            )}
            <span className="mt-1.5 text-[11px] font-semibold">
              {isListening ? 'Release / Stop' : 'Hold or Click'}
            </span>
          </button>
        </div>

        <p className="mt-4 text-sm font-medium text-ink">
          {voiceState === 'IDLE' && 'Microphone idle — no always-on listener active.'}
          {voiceState === 'LISTENING' && 'Capturing local utterance… click again to finish and transcribe.'}
          {voiceState === 'TRANSCRIBING' && 'Running local speech-to-text transcription…'}
          {voiceState === 'REVIEW' && 'Review or edit the transcript before sending.'}
          {voiceState === 'PROCESSING' && 'Routing verified transcript to JARVIS core…'}
          {voiceState === 'SPEAKING' && 'Speaking reply locally. Click Stop to interrupt.'}
        </p>

        <div className="mt-3 flex flex-wrap items-center justify-center gap-3 text-xs text-ink-muted">
          <span>Device: {deviceName}</span>
          <span>Language: {language}</span>
          <span>PTT key: <kbd className="rounded border border-line-strong bg-raised px-1.5 py-0.5 font-mono text-[11px]">{pttKey}</kbd></span>
        </div>

        <div className="mt-4 flex flex-wrap justify-center gap-2">
          <button
            type="button"
            disabled={voiceState === 'IDLE'}
            onClick={handleStopAll}
            className="inline-flex items-center gap-1.5 rounded-[var(--radius-control)] border border-danger/40 bg-danger-soft px-3.5 py-1.5 text-xs font-medium text-danger hover:bg-danger hover:text-white disabled:cursor-not-allowed disabled:border-line-strong disabled:bg-raised disabled:text-ink-muted"
          >
            <Square className="h-3.5 w-3.5" aria-hidden="true" />
            Stop audio
          </button>
        </div>
      </section>

      {/* Reviewable transcript surface (typed fallback always available) */}
      <section className="rounded-[var(--radius-panel)] border border-line bg-surface p-4">
        <label htmlFor="voice-transcript" className="block text-sm font-medium text-ink">
          Transcript review & typed fallback
        </label>
        <p className="mt-0.5 text-xs text-ink-secondary">
          Simulated local STT fills a sample command until Faster-Whisper / Sherpa-ONNX is enabled. Edit freely before sending.
        </p>
        <textarea
          id="voice-transcript"
          rows={3}
          value={transcript}
          onChange={(e) => {
            setTranscript(e.target.value);
            if (e.target.value && voiceState === 'IDLE') setVoiceState('REVIEW');
          }}
          placeholder="Transcript appears here after push-to-talk, or type directly…"
          className="mt-2.5 w-full rounded-[var(--radius-control)] border border-line-strong bg-canvas p-3 text-sm text-ink placeholder:text-ink-muted focus:border-accent"
        />
        {voiceError ? (
          <p role="alert" className="mt-2 text-xs text-danger">
            {voiceError}
          </p>
        ) : null}
        <div className="mt-3 flex justify-end gap-2">
          <button
            type="button"
            onClick={() => {
              setTranscript('');
              setVoiceState('IDLE');
            }}
            className="rounded-[var(--radius-control)] border border-line-strong bg-raised px-3 py-2 text-xs font-medium text-ink-secondary hover:text-ink"
          >
            Clear
          </button>
          <button
            type="button"
            disabled={!transcript.trim() || isBusy || isEmergencyStopped}
            onClick={() => void handleDispatchTranscript()}
            className="inline-flex items-center gap-1.5 rounded-[var(--radius-control)] border border-transparent bg-accent px-4 py-2 text-xs font-semibold text-canvas hover:bg-accent-hover disabled:cursor-not-allowed disabled:border-line-strong disabled:bg-raised disabled:text-ink-muted"
          >
            <Send className="h-3.5 w-3.5" aria-hidden="true" />
            Send transcript
          </button>
        </div>
      </section>
    </div>
  );
}
