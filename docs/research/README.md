# Comparative Research and Feasibility Report

Version 0.1 | Literature and documentation review, 27 December 2026

## 1. Executive finding

Proceed with a local-first modular monolith and engine adapters, but treat real engine integration as conditional, not a solved problem. Public documentation establishes programmatic routes for OpenCode and AGY. It does not establish the owner's exact subscriptions, quotas, safe automation terms, installed versions or native-tool containment. The first release must be a controlled text and local voice assistant rather than a broad autonomous desktop agent.

Scope: publicly documented implementations, their actual project repositories/docs and one historical bug report; no live execution, repository-code-wide audit or benchmarking of comparators. Prior external deep-research reports were not available as completed source artifacts in this project. The repository at review start contained foundation documentation and skills, not runtime code.

## 2. Comparable projects: lessons to adopt and improve

| Project & primary evidence | What works conceptually | JARVIS improvement / limit |
|---|---|---|
| [Open Interpreter repository](https://github.com/openinterpreter/openinterpreter) | Current upstream describes provider portability, native sandboxing and shared AGENTS/skills, with machine interfaces. | Reuse the architectural pattern, not code or unrestricted execution. Add task-owned effect journal, version-aware adapters, narrow host actions and independent quota groups. |
| [OpenHands runtime architecture](https://docs.openhands.dev/openhands/usage/architecture/runtime) | Separates agent from execution runtime and manages sandbox/runtime resources. | Start with one local user and worker; avoid full platform orchestration. Require explicit isolation gate, scoped worktree, cancellation and known-state handoff. |
| [OpenHands timeout issue #5601](https://github.com/OpenHands/OpenHands/issues/5601) | Historical reports describe interruption when underlying runtime dies; maintainer discusses memory exhaustion as a possible cause. | Treat lost worker as unknown outcome, not a simple retry. Inject crash/restart, track resources, reconcile before backup. This historical report does not establish a current defect. |
| [Home Assistant Assist local guide](https://www.home-assistant.io/voice_control/voice_remote_local_assistant/) | Local microphone → STT → intent → TTS, independent of cloud inference. | Start push-to-talk, generic local tools, typed fallback, cancellation, mixed-language testing; avoid full home automation stack. |
| [OpenCode CLI](https://opencode.ai/docs/cli) and [permissions](https://opencode.ai/docs/permissions) | Agent interface with local service and configurable tool policy; version-dependent permission schema. | Separate JARVIS task state and cost/usage, pin installed version, isolate worker, don't blindly attach to a user's broad session. |
| [Antigravity headless](https://antigravity.google/docs/cli/headless/) | Structured output, conversation continuation and configurable deadline/sandbox. | Backup only, parse semantic errors, verify cancellation and exact permissions, preserve context using JARVIS state rather than foreign session IDs. |

No benchmark scores or novelty claims based on these references. Open Interpreter's [license](https://github.com/openinterpreter/openinterpreter/blob/main/LICENSE) is Apache-2.0 at the reviewed location. Do not import code without reviewing the exact revision, license/notice and dependencies. Home Assistant, OpenHands, OpenCode, AGY and model licenses/terms must be checked for any material reuse or distribution; this report does not grant permission. The project owner must select JARVIS's license.

## 3. Engine feasibility evidence

OpenCode documents JSON CLI execution and server-backed commands ([CLI command reference](https://opencode.ai/docs/cli/commands)). Its [API reference](https://opencode.ai/docs/build/api) identifies experimental server routes; this supports testing, not assuming stable API compatibility. Select CLI JSON for the first experiment, use supported private server/API only after version validation. V1/V2 permission fields differ; reject unknown config rather than treating settings as universal.

AGY documents headless JSON and NDJSON, explicit conversation IDs and timeouts. The [terminal sandbox](https://antigravity.google/docs/sandbox/) and headless flags require deliberate configuration; process exit status alone is not task success. [Plans and AI credits](https://antigravity.google/docs/plans/) describe plan-dependent usage. Do not infer that Google AI Pro grants Gemini API allowance or that subscription inference is unmetered. No automated scraping or identity rotation. Verify account terms and budget settings with owner before any live call.

## 4. Inference economics: limits differ

| Provider | Verified documentation | Design response |
|---|---|---|
| Groq | [Rate limits](https://console.groq.com/docs/rate-limits): headers for remaining usage and reset; 429 retry hint. Request header refers to daily requests, token header to per-minute tokens. | Parse semantics per provider, configure account-specific RPM/RPD/TPM etc., conservative ceilings. |
| OpenRouter | [Credit/rate limits](https://openrouter.ai/docs/api_reference/limits): free-model ceilings and conditional headers, key status endpoint, midstream errors. | Explicit permitted free/authorized model slugs, no paid provider fallback, don't treat missing headers as infinite. |
| Gemini API | [Rate limits](https://ai.google.dev/gemini-api/docs/rate-limits): project-level dimensions, model/tier differences and RPD reset Pacific midnight. | Group usage by verified project/model, no additional-key quota evasion, display actual project settings rather than hardcoded free tier. |

No account-specific remaining counts observed. Direct API chain is for narrowly defined lightweight purposes, not every request and not agent replacement. Local deterministic commands and local STT/TTS are designed to avoid direct calls. Real costs also include existing plans, electricity, hardware and effort; zero additional API cost is a goal, not assurance. See [engine/quotas design](../technical-design/engines-quota.md).

## 5. Speech and storage research

[Faster-Whisper](https://github.com/SYSTRAN/faster-whisper) documents CTranslate2 inference, quantization and benchmark configurations. Its results are not directly transferable to the user's device. Choose push-to-talk to reduce constant resource use. Benchmark CPU int8 and selected alternative if GPU/OS constraints differ. [Piper licensing](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/LICENSING.md) distinguishes GPL engine and separately licensed voices. Review voice card, pronunciation and project license; Tamil/Tanglish need actual corpus tests. Model download is not equivalent to unlimited hosted inference.

[SQLite WAL](https://sqlite.org/wal.html) allows concurrent readers and a writer on the same host, with constraints. [FTS5](https://sqlite.org/fts5.html) provides a local text-search option. Prefer SQLite with migrations/backup and initial keyword search over a separate vector database. Validate bundled version and use one writer. Add optional embeddings only after retrieval misses justify resource and privacy cost.

## 6. Threat-model research

[MCP security guidance](https://modelcontextprotocol.io/specification/2025-11-25/basic/security_best_practices) identifies authorization and confused-deputy, token handling, SSRF, session and locally compromised server risks. [OWASP Agentic Applications](https://genai.owasp.org/agentic-applications-2026/) provides threat categories for agentic systems. Model permissions alone are not isolation. Assign each tool least privilege, validate arguments and scope, reject unauthorized native tool paths, journal side effects, and treat tool output/web content as untrusted. Use user-specific grants rather than model statements of permission.

## 7. Tradeoff decisions

| Question | Preferred choice | Why / when reconsider |
|---|---|---|
| Custom core vs framework swarm | Small custom core and typed ports | Existing external agents already plan; frameworks add coordination overhead. Reconsider only if workflows outgrow state machine. |
| Direct API-first vs agent-first | Agent-first for complex work | Owner wants preserve scarce direct quotas. Direct APIs remain opt-in for small tasks. |
| Cloud vs local speech | Local, typed fallback | Reduce quota and audio disclosure. Re-evaluate only on measured hardware need and owner consent. |
| General shell vs typed tools | Typed broker + restricted coding worker | Simpler authority and verifiable effects; sandbox must be proven. |
| Multiple services vs modular monolith | Monolith + isolated subprocess | Single-user deployment easier; separate workers when isolation or resources require. |
| Vector DB vs SQLite | SQLite keyword/FTS first | Fewer dependencies; measure before expanding. |

## 8. Required experiments and evidence record

| Gate | Test | Pass evidence |
|---|---|---|
| E01 | OpenCode installed version/auth, JSON response and documented permissions | Redacted version, parser fixture, terminal status |
| E02 | AGY installed version/auth, JSON/NDJSON response | Redacted version, terminal status, session ID mapping |
| E03 | Terms, account models, usage budgets | Owner-confirmed permitted use and ceiling; no paid overage by default |
| E04 | Session continuity and cross-engine recovery | Task ID stable, no foreign engine session reuse |
| E05 | Timeout and cancellation | Child processes stopped or uncertainty accurately reconciled |
| E06 | Isolation and scope | Temporary fixture outside workspace denied, writes cannot escape, no secret/network bypass |
| E07 | Fake 429/503/auth/stream corruption + capped optional real API probes | Correct categories, cooldown and no unintended fallback |
| E08 | Owner-approved budgets, shared group and price policies | Safe configuration, unknown allowances treated conservatively |
| E09 | Local speech/CPU/GPU and language | Actual p50/p95, RAM, error rate; recorded device/model settings |
| E10 | Storage and recovery | Migration, backup/restore, crash-mid-effect and reservation tests pass |

Record experiment ID, date, commit, version, platform, command/fixture identifier, expected/observed, status PASS/FAIL/BLOCKED, redacted evidence and decision. All experiments are currently pending; documentation evidence is not executed proof.
