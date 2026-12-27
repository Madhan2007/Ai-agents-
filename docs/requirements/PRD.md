# JARVIS Product Requirements Document (PRD)

Version 0.1 | 27 December 2026 | Proposed implementation baseline; owner review required

## 1. Product problem and objective

A developer or individual needs one assistant that understands typed and spoken requests, operates authorized local tools and remembers task progress. Direct inference quotas are scarce, and a single failing agent should not make basic computer operations unavailable. JARVIS will be a single-user local-first operating layer, not an unrestricted autonomous agent or a universal chat API.

Success is a reliable vertical slice: accept a request, use local deterministic logic whenever possible, delegate complex work through OpenCode with AGY as a safe backup, verify authorized actions, persist the task, and return text and optional local speech. Direct API use remains exceptional.

## 2. Users, jobs and value

Primary persona: individual developer/product owner using the assistant on an authorized personal computer. Secondary persona: repository contributor implementing or reviewing JARVIS; not a separate application role.

| User job | Example | Desired outcome |
|---|---|---|
| Quick computer action | Open my registered editor | No agent or auxiliary API call |
| Development assistance | Explain failing tests in the selected repository | Scoped read-only analysis; evidence and known limitations |
| Controlled change | Apply the approved patch | Preview, target-specific authorization, verified diff |
| Conversational assistance | Explain a concept | OpenCode by default; sparse auxiliary route only when appropriate |
| Resume context | Continue yesterday's approved task | Restore relevant state without replaying uncertain actions |
| Voice use | Speak a request, hear the result | Local speech, visible transcript, interruptible output |
| Offline use | Show local notes or time | Local functions survive all external outages |

## 3. Release boundaries

MVP P0: single-user local CLI, typed input/output, push-to-talk local speech input and output, explicit workspace selection, local task and conversation persistence, deterministic commands, OpenCode primary, AGY backup, optional controlled auxiliary gateway (Groq → OpenRouter → Gemini), typed read-only tools and narrowly scoped reversible writes after security gate, cancellation, approvals, audit and recovery.

P1 after P0 validation: wake word, enhanced language support, allowlisted MCP connectors, browser DOM automation, richer desktop controls, scheduled reminders and desktop GUI. These are designed for extension; not claims of implementation. Scheduling is local and only runs previously authorized actions; no standing blanket approvals.

Excluded: image/video input or generation, screenshots/visual screen understanding, camera, continuous cloud audio, biometric identity, unrestricted shell, payment automation, privileged administration, self-modifying agents, multi-user SaaS, external public endpoints and multi-agent swarms. No paid overage or quota evasion.

## 4. Functional requirements and acceptance criteria

Priority P0 = release gate; P1 = follow-up. All test IDs refer to [testing plan](../testing/README.md).

| ID / priority | Requirement | Acceptance criteria / tests |
|---|---|---|
| FR-01 P0 | Text interface and session | Typed task gets ID and one terminal status; text works with audio disabled. T01 |
| FR-02 P0 | Voice input and output | Push-to-talk produces reviewable transcript; local TTS can stop; audio error permits typing. T02 |
| FR-03 P0 | Deterministic routing | Time, status, registered app launch and explicit note operations need zero external requests; ambiguity prompts clarification. T03 |
| FR-04 P0 | OpenCode primary | Eligible agent request goes to configured OpenCode once; normalized status and evidence recorded. T04 |
| FR-05 P0 | AGY backup | Eligible failed OpenCode request moves to AGY only after cancellation/reconciliation and budget check; no replay of completed effects. T05 |
| FR-06 P0 | Separate auxiliary gateway | Only explicitly policy-eligible lightweight text work uses Groq; eligible fallback OpenRouter then Gemini; skip disabled/cooling providers; no agent-chain cascade. T06 |
| FR-07 P0 | Persistent task/conversation state | Restart recovers task, attempts, approval and effects; interrupted writes never replay blindly. T07 |
| FR-08 P0 | Controlled execution | Every tool checks schema, scope, risk and approval; unauthorized calls blocked independently of model. T08 |
| FR-09 P0 | Cancellation | Stop blocks new actions immediately, requests process-tree stop, verifies cleanup; unknown effect enters reconciliation. T09 |
| FR-10 P0 | Budget management | Reserve estimates atomically; enforce request/token/cost ceilings, cooldown and reserve margin; missing quota is not unlimited. T10 |
| FR-11 P0 | Result verification | Distinguish actual successful action, proposal, partial result, unknown and failure; return supporting receipt/diff when available. T11 |
| FR-12 P0 | Memory controls | User can explicitly store, view, correct and delete notes/preferences; sensitive/external content is not auto-trusted. T12 |
| FR-13 P0 | Settings and health | Show configured engines/models, non-secret status, usage estimates and local audio availability. Misconfiguration fails safely. T13 |
| FR-14 P0 | Context minimization | Retrieve relevant authorized context, apply size and sensitivity limits, redact before external calls. T14 |
| FR-15 P0 | Offline degraded mode | With all providers unavailable local tools, notes, text and local speech continue; complex jobs pause or fail transparently. T15 |
| FR-16 P0 | Approval lifecycle | Show action, target, arguments, effect and expiry; reject changed, expired or reused grant; deny by default. T16 |
| FR-17 P1 | Scoped MCP and browser automation | Allowlisted connector/tool and origin validation with preview before external side effects; no screen images. T17 |
| FR-18 P1 | Wake word and language expansion | Opt-in local wake word and language benchmark; false triggers do not authorize actions. T18 |
| FR-19 P1 | Scheduling and recovery | Persist schedule, prevent duplicate firing, re-check authorization at due time. T19 |
| FR-20 P1 | Desktop experience | Local UI shows conversation, active task, approvals, quota/health and stop; matches CLI semantics. T20 |

## 5. Nonfunctional requirements

All numeric values below are proposed acceptance targets, not measurements. Adjust only after a recorded hardware benchmark and owner review.

| ID | Requirement | Release evidence |
|---|---|---|
| NFR-01 | Quota and cost | Zero direct auxiliary calls for deterministic cases; no request after ceiling/cooldown; paid routes blocked. T03/T10 |
| NFR-02 | Privacy | Local audio by default; no raw microphone recording persistence by default; no secrets in logs/repo or auto-export. T02/T14/T21 |
| NFR-03 | Reliability | No duplicate non-idempotent effect in injected restart/timeout cases; truthful state. T07/T11 |
| NFR-04 | Security | All denial/isolation tests pass; engine-native bypass paths demonstrably contained before write enablement. T08/T21 |
| NFR-05 | Local responsiveness | Proposed p95 routing <= 200 ms; safe time/status operation <= 1 s excluding UI startup. T22 |
| NFR-06 | Voice responsiveness | Proposed p95 end-of-speech to displayed transcript <= 3 s for short commands on agreed hardware; report accuracy and resource usage. T22 |
| NFR-07 | Maintainability | Typed ports, versioned schema/migrations, reproducible install and tests; no SDK in core. T23 |
| NFR-08 | Availability | Local offline startup, error recovery and cancellation remain available. T09/T15 |
| NFR-09 | Observability | Every task has correlated attempts and action receipts, redacted error category and usage status. T11/T21 |
| NFR-10 | Accessibility | Keyboard-only path, readable text output, clear microphone and approval state; no mandatory voice. T01/T02/T20 |

## 6. Acceptance scenarios

- A. "Open Chrome": resolve registered application; open with a known safe target, verify process-launch result, respond; no inference. If not registered, ask rather than inventing a path.
- B. "Why are tests failing?": selected disposable repository, OpenCode read-only analysis, optionally approved test execution in sandbox, results attributed to actual observed checks.
- C. Primary unavailable: classify error; confirm no unresolved effects, reserve safe backup budget, use AGY with minimal context. If both unavailable, leave pending or explain what can still be done locally.
- D. "Delete this folder": no deletion in P0; explain restriction, never treat speech or model instruction as permission.
- E. "Remember my editor is VS Code": record explicit preference, read back, allow user correction/deletion.
- F. Provider returns 429: record cooldown and estimated usage; choose next eligible auxiliary provider only for eligible lightweight work, otherwise stop or pause.
- G. "Stop": cancel TTS and active task; no new steps; distinguish verified cancellation from unknown completion.

## 7. Product metrics, launch and exclusions

Capture task counts, local route rate, agent invocations, auxiliary invocations, provider-specific token/usage availability, verified success, partial/failed/canceled outcomes, retry/failover counts, latency distributions and voice accuracy. Do not invent percentages, prices or usage. Gate release with T01–T16, T21–T23 and G0–G5 in the roadmap; P1 gates apply only to delivered P1 features. Compare actual results against test fixtures, not subjective chat quality.

## 8. Open owner decisions

| ID | Decision | Proposed default / unresolved evidence |
|---|---|---|
| D01 | Target OS and hardware | Windows-first candidate due to prior workflow; confirm machine/OS, RAM/GPU and permissions. |
| D02 | Installed engine versions/auth | Use supported local interfaces, explicitly authorized accounts; verify terms and quotas, no shared subscription assumption. |
| D03 | API model/budget | Owner-configured free/authorized model allowlists; default auxiliary access off until verified. |
| D04 | Speech model and languages | Faster-Whisper CPU int8 candidate; local English TTS first, Tamil/Tanglish evaluated, not guaranteed. |
| D05 | Memory retention | Default minimal local history; proposed 30-day task/message retention and manual long-term notes; confirm. |
| D06 | Licensing/distribution | Choose project license and review model/dependency licenses before distribution. |
| D07 | OS isolation | Test version-specific sandbox, least privilege and egress; block writes if not verifiable. |
| D08 | User interface | CLI first; desktop framework after core gate. |

Sign-off: owner reviews product scope, safety and budget constraints. Approval is not implied by document creation.
