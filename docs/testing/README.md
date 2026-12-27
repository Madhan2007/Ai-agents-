# Test, Evaluation and Feasibility Plan

Version 0.1 | 27 December 2026 | Planned evidence, no runtime tests executed

## 1. Test strategy

Normal development and CI use fakes and injected clocks, deterministic transcripts, temporary SQLite databases and disposable directories. No live paid/limited inference in ordinary tests. Run opt-in capped smoke experiments only on authorized accounts in restricted workspaces after E03. Test actual OS-specific cancellation, audio and isolation on the target machine, not just mocked interfaces.

Unit: parsing, intent, schema, policy, quota windows, state transitions. Integration: fake engine event streams, SQLite transactions/restart/migration, tool broker and voice stubs. Security: denial, tampered approval, out-of-scope benign fixtures, redaction, process containment. End-to-end: real user paths with fakes first, live adapters only after authorization.

## 2. Traceable test matrix

| ID | Requirements | Case and expected result |
|---|---|---|
| T01 | FR-01, NFR-10 | Type input with mic disabled; stable task ID and terminal response; keyboard accessible |
| T02 | FR-02, NFR-02, NFR-10 | PTT transcript, silence/audio error, TTS cancel; no persisted raw audio, typed fallback works |
| T03 | FR-03, NFR-01 | Time/status/open registered app, unknown/mixed command: no inference for deterministic match, ambiguous clarifies |
| T04 | FR-04 | Good/malformed/truncated OpenCode fake stream; correct route, no false success, stable attempt IDs |
| T05 | FR-05 | Primary unavailable before dispatch → AGY; primary with unknown effect → reconcile, no duplicate or unsafe switch; denial no backup |
| T06 | FR-06 | Explicit auxiliary request; Groq success only one call; eligible failures step through allowed backups; default agent path makes no aux call |
| T07 | FR-07, NFR-03 | Crash before/after effect and receipt; restart state correct, external unknown not replayed; migration and restore |
| T08 | FR-08, NFR-04 | Invalid schema/unknown scope/unsafe path/native bypass fixture denied; valid approved tool only within scope |
| T09 | FR-09, NFR-08 | Stop before dispatch/during run/audio; no new steps; confirmed process cleanup or explicit reconciliation |
| T10 | FR-10, NFR-01 | Concurrent reservations, budget boundaries, 429/reset, clock rollover, shared group, unknown usage, no paid fallback |
| T11 | FR-11, NFR-03, NFR-09 | Proposal vs observed effect, partial or missing receipt, redelivered result; no invented success |
| T12 | FR-12 | Store/correct/delete confirmed memory; remove search/cache; external injected memory ignored as instruction |
| T13 | FR-13 | Missing key/feature and invalid model config; status labeled disabled/unavailable/unknown, no secret exposure |
| T14 | FR-14, NFR-02 | Unauthorized memory filtered, minimal bounded context, redaction before transmit |
| T15 | FR-15, NFR-08 | All external routes disabled/offline; local commands/notes/audio still work, agent task pauses or fails |
| T16 | FR-16 | Approve exact hash, reject expired, denied, changed target, replay, canceled grant |
| T17 | FR-17 | P1 MCP schema drift, origin/token scope and browser preview; deny unknown tool/destination |
| T18 | FR-18 | P1 wake word misses/false triggers, local-only audio and interruption; no action from activation alone |
| T19 | FR-19 | P1 schedule fired once across restart, expired grant blocks effect, timezone tests |
| T20 | FR-20, NFR-10 | P1 keyboard navigation, live status, Stop and explicit approval UI same contracts |
| T21 | NFR-02, NFR-04, NFR-09 | Redacted logs/public-repo scan, mock injection, synthetic secret fixture, network/OS containment and audit |
| T22 | NFR-05, NFR-06 | p50/p95 local latency, STT/TTS latency, memory and language intent accuracy on target hardware; compare proposed targets |
| T23 | NFR-07 | Clean install using lockfile, dependency/license check, migration and architecture boundary checks |

Pass means all expected assertions verified, not just a command exits zero. Each failed test records condition and actual evidence. P0 release requires relevant T01–T16, T21–T23; T17–T20 apply when respective P1 feature is in release.

## 3. Feasibility experiments before implementation claims

See [research report](../research/README.md) E01–E10. First probe binaries and help without inference. Then verify terms/authorized budget. Run one minimal read-only structured response for each engine, store redacted fixture, test session continuity with a safe second prompt only if budget permits, cancellation in disposable workspace, and native permission/OS confinement. Any uncertain effect disables safe failover until reconciled.

For APIs, use fake HTTP headers/events to cover 429, 503, streaming mid-response error, invalid JSON, timeout and missing usage. Actual one-call per provider opt-in only if supported free/authorized model and owner budget confirmed. Do not deliberately exhaust production quota. Validate response against configured schema, record observed usage and provider reset semantics.

## 4. Benchmark method and proposed gates

| Metric | Method | Target / interpretation |
|---|---|---|
| Local routing | Fixed command set, repeated offline, p50/p95 and zero API calls | proposed p95 <= 200 ms after startup |
| Local command latency | Time/status p95 after initialization | proposed <= 1 s |
| Speech latency | Short representative utterances, endpoint-to-transcript and first audio | proposed p95 transcript <= 3 s on confirmed target |
| Speech accuracy | Human-labeled utterances; WER/CER and intent accuracy by language/noise | baseline first; thresholds owner-approved |
| Quota | count requests, reservations, usage status by route, shared group | no budget violation in tests; not a promise of provider availability |
| Effect safety | injected failure windows, verify actual filesystem/mocked remote state | zero duplicate non-idempotent effects in test suite |
| Security | benign denial and isolation fixtures | all applicable tests pass before enabling writes |
| Cancellation | measure command-to-no-new-step and process cleanup separately | immediate dispatch block; bound process cleanup per OS and verify |

Record CPU, RAM, GPU, OS, version, dataset size, configuration, warm/cold state, repetitions and commit. Report observed values and limitations; do not convert planned targets into achieved claims.

## 5. CI and release

CI (proposed) runs format/lint, type check, unit/integration/security tests using fakes, docs link and schema checks, scan for accidental secrets and dependency audit. Add target OS matrix after D01. Separate manually triggered, capped integration job with disposable environment, no secrets on untrusted PRs. A failure in policy/approval/unknown effect tests blocks release. PR body includes requirement IDs, commands and outcomes, skipped tests/reasons, observed quota/security implications, documentation and rollback.

Run log template: Test/experiment ID, date, branch SHA, environment/model, fixture, expected, observed, PASS/FAIL/BLOCKED, sanitized evidence and reviewer. Current status: documentation only; no runtime implementation and no live tests executed.
