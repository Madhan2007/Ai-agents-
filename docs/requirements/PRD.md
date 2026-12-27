# JARVIS product requirements — starter draft

Objective: a reliable local-first voice/text assistant that performs authorized tasks without exhausting inference allowances.

| ID | Requirement | Acceptance condition |
|---|---|---|
| FR-01 | Text requests and responses | Text session completes without microphone access. |
| FR-02 | Voice requests and responses | Local STT/TTS path supports push-to-talk; typed fallback available. |
| FR-03 | Local-first routing | Recognized safe local command produces zero agent or auxiliary requests. |
| FR-04 | Primary agent | Eligible complex task routes to OpenCode. |
| FR-05 | Backup agent | AGY used only when primary is unavailable and continuation is safe. |
| FR-06 | Auxiliary inference | Eligible lightweight request uses Groq, then eligible OpenRouter, then Gemini; no automatic call for every input. |
| FR-07 | Persistent state | Task history and approvals survive restart; uncertain effects reconcile before repeat. |
| FR-08 | Controlled execution | Unauthorized action cannot run; sensitive actions require scoped approval. |
| FR-09 | Cancellation | Stop prevents new steps and attempts bounded cancellation of active work. |
| NFR-01 | Quota conservation | All auxiliary calls are budgeted; 429 produces cooldown; no unapproved paid fallback. |
| NFR-02 | Privacy | No image/video; no continuous cloud audio; no credential or raw transcript logging by default. |
| NFR-03 | Reliability | Offline local capabilities remain available; errors accurately report partial progress. |

Out of scope: vision, camera, videos, swarm orchestration, multi-user hosting, and uncontrolled autonomy. Exact hardware, languages, supported models, UI, numeric latency targets and OS remain to be confirmed.
