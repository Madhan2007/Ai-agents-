# Voice and User Experience Design

Version 0.1 | 27 December 2026 | Text and audio only

## 1. Interface principles

Start with CLI plus local push-to-talk. Typed interaction is always available, including when audio devices or inference are unavailable. Display transcript and state; use a user-selected generic licensed voice with no imitation requirement. Never show fake engine readiness or success. No image, video, camera or visual screen processing.

## 2. Voice processing pipeline

```mermaid
flowchart TD
  A[User presses to talk] --> B[Local mic capture]
  B --> C[Silence/endpoint detection]
  C --> D[Local speech-to-text]
  D --> E[Transcript display and review]
  E --> F[Core request]
  F --> G[Verified text output]
  G --> H[Local text-to-speech]
  H --> I[Speaker, interruptible]
  J[Typed input] --> F
  K[Stop / mute] --> F
  K --> H
```

P0 push-to-talk and short utterance duration bound; no always-on listener. Optional VAD (voice activity detection) to stop silence. Candidate sounddevice for capture, Faster-Whisper small/base CPU int8 for STT, local OS TTS or Piper/Kokoro/Sherpa-ONNX after license and language checks. Home Assistant's [local Assist pipeline](https://www.home-assistant.io/voice_control/voice_remote_local_assistant/) demonstrates local separation of STT, intent and TTS. Faster-Whisper [repository benchmarks](https://github.com/SYSTRAN/faster-whisper) show quantized CPU/GPU options; results vary by hardware and audio, not our measurements.

Piper engine and voice licenses are separate; check [Piper licensing guide](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/LICENSING.md) and actual voice model card before downloading or distribution. Do not promise Tamil/Tanglish synthesized voice without verifying available compatible voices. Record original model/license/revision and obtain models from authorized sources.

## 3. Interaction states and privacy

IDLE → LISTENING → TRANSCRIBING → REVIEW (if unclear/sensitive) → PROCESSING → SPEAKING → IDLE. Any state can go ERROR; fallback to typed input. STOPPING blocks new steps, cancels active TTS/work, shows reconciliation if needed. Audio controller must not feed synthesized speech back as command: suspend capture during playback by default; explicit push-to-talk interruption stops TTS first. Do not automatically dispatch commands on wake word detection. Use visible/audible microphone indicator; stop capture promptly on release, timeout and cancel.

Private local audio buffer kept only for processing; do not persist by default and delete transient audio on completion/error. Send transcript to external engine only if selected task needs it and data policy permits. No remote STT/TTS fallback automatically. Voice transcript is not proof of identity or confirmation for destructive/irreversible actions; require explicit typed or trusted UI approval.

## 4. User-facing views

| View / command | Essential content |
|---|---|
| Conversation | User text/transcript, assistant answer, engine/route indicator, timestamps/status |
| Active task | Task ID, phase, completed/remaining steps when known, stop; do not invent progress |
| Approval | Exact tool, target, args/diff, risk, expiry, approve/deny |
| Status | Configured engine/model, eligibility, cooldown and known/estimated/unknown usage; local mode |
| Memory | List explicit notes/preferences, edit/delete and provenance |
| Settings | Audio device, language, speech speed/voice, mute, push-to-talk, user-approved budgets |

Desktop UI P1: use native clear keyboard navigation, microphone indicator, persistent Stop, separate review surface and error feedback. Visual UI is output only, not image input. All actions use same domain contracts as CLI; no direct SDK or tool invocation.

## 5. Evaluation and quality targets

Record target OS, CPU/RAM/GPU, audio device, model revision and language. Use opt-in recorded or synthetic test commands with no private data. Proposed English and Tamil/mixed speech corpus: short commands, numbers/file names, quiet/noisy variants, accents, silence and interruption; 20 examples per supported language group before claiming support. Measure word/character error rate and task-intent accuracy, p50/p95 endpoint-to-transcript latency, TTS first-audio latency, RT factor and peak RAM. Proposed p95 STT 3 seconds for short requests on confirmed hardware; set final accuracy threshold after baseline; never silently convert doubtful sensitive command. Measure wake-word false activations and miss rate before P1 enablement. All language support and actual voice performance remain untested.
