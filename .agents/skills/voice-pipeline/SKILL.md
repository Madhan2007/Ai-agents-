---
name: voice-pipeline
description: "Implement and evaluate local text-to-speech, speech-to-text, wake word, audio input and voice UX."
---

# voice pipeline

Read the root AGENTS.md before starting.

Start with push-to-talk and local STT/TTS; keep wake word optional. Separate audio capture, transcription and synthesis from the reasoning gateway. Validate audio devices, interruption, cancellation, silence handling and typed fallback. Do not send raw audio externally without explicit scope. Benchmark latency and accuracy on actual hardware, including mixed-language speech if requested. Document model licenses and resource usage.
