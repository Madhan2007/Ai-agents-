import type { ReactNode } from 'react';
import type { VoiceState } from '../../types/jarvis';

interface SignalOrbProps {
  state: VoiceState;
  muted?: boolean;
  unavailable?: boolean;
  children?: ReactNode;
}

/**
 * Dependency-free SVG + CSS voice state indicator inspired by the Signal Orb
 * pattern (https://reactbits.dev/micro/signal-orb, MIT + Commons Clause).
 *
 * Uses zero WebGL/canvas dependencies, respects prefers-reduced-motion, and
 * pairs visual rings strictly with real VoiceState values plus visible text.
 */
export function SignalOrb({ state, muted = false, unavailable = false, children }: SignalOrbProps) {
  const isListening = state === 'LISTENING';
  const isThinking = state === 'TRANSCRIBING' || state === 'PROCESSING';
  const isReview = state === 'REVIEW';
  const isSpeaking = state === 'SPEAKING';
  const isError = state === 'ERROR';

  const ringColor = unavailable
    ? 'stroke-line-strong'
    : isListening
      ? 'stroke-danger'
      : isError
        ? 'stroke-danger'
        : isReview
          ? 'stroke-warn'
          : isSpeaking || isThinking
            ? 'stroke-accent'
            : 'stroke-line-strong';

  const outerRingClass = isListening
    ? 'animate-orb-breathe fill-danger-soft/80'
    : isSpeaking
      ? 'animate-orb-breathe fill-accent-soft/90'
      : 'fill-transparent';

  const statusText = unavailable
    ? 'Unavailable'
    : isListening
      ? 'Mic active'
      : isThinking
        ? state === 'TRANSCRIBING'
          ? 'Transcribing'
          : 'Processing'
        : isReview
          ? 'Review pending'
          : isSpeaking
            ? muted
              ? 'Muted'
              : 'Speaking'
            : isError
              ? 'Error'
              : 'Idle';

  return (
    <div className="relative inline-flex h-24 w-24 shrink-0 items-center justify-center" data-voice-orb-state={state}>
      <svg
        viewBox="0 0 96 96"
        className="pointer-events-none absolute inset-0 h-full w-full"
        aria-hidden="true"
      >
        {/* Ambient breathing halo only during active listening/speaking */}
        <circle
          cx="48"
          cy="48"
          r="45"
          className={outerRingClass}
          style={{ transformOrigin: '48px 48px' }}
        />
        {/* Crisp architectural base ring */}
        <circle
          cx="48"
          cy="48"
          r="43"
          fill="none"
          strokeWidth="1.5"
          className={ringColor}
          strokeOpacity={isListening || isSpeaking || isThinking || isReview || isError ? 0.65 : 0.75}
        />
        {/* Orbiting progress arc strictly for transcribing/processing */}
        {isThinking ? (
          <circle
            cx="48"
            cy="48"
            r="43"
            fill="none"
            strokeWidth="2.5"
            strokeLinecap="round"
            strokeDasharray="48 222"
            className="animate-orb-orbit stroke-accent"
            style={{ transformOrigin: '48px 48px' }}
          />
        ) : null}
      </svg>

      <div className="relative z-10 flex items-center justify-center">{children}</div>
      <span className="sr-only" role="status" aria-live="polite">
        Voice indicator state: {statusText}
      </span>
    </div>
  );
}
