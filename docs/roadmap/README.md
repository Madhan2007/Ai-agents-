# Implementation Roadmap and Engineering Backlog

Version 0.1 | 27 December 2026 | Proposed dependency-driven plan, no date commitment

## 1. Release approach

Build small working slices, not parallel speculative subsystems. The current task completes the documentation baseline; it does not ship JARVIS. Every gate requires recorded evidence. A failed provider or sandbox gate keeps that feature disabled rather than forcing unsafe completion.

| Gate / phase | Backlog deliverables | Dependencies / exit evidence |
|---|---|---|
| G0 Documentation | RQ-01 review PRD/HLD/LLD/security/ADRs; resolve or accept open decisions | Owner review; approved scope, target OS, budgets, license direction |
| G1 Feasibility | EXP-01 engine version/help; EXP-02 read-only JSON probes; EXP-03 authorized terms and quotas; EXP-04 process isolation/cancel; EXP-05 audio/storage baseline | E01–E10 evidence, safe route enabled only where validated |
| G2 Core | CORE-01 src/pyproject; CORE-02 request/result enums and clock; CORE-03 SQLite migrations/state; CORE-04 CLI; CORE-05 local command registry and fake route | T01/T03/T07/T13/T15/T23 pass; zero external requests |
| G3 Intelligence | AI-01 agent interface and fake streams; AI-02 OpenCode adapter; AI-03 AGY backup; AI-04 aux adapters; AI-05 quota reservations, health/cooldowns; AI-06 context policy | E01–E08 applicable; T04–T06/T10/T14 pass; live smoke opt-in |
| G4 Controlled execution | SEC-01 policy and scope; SEC-02 one-time approval; SEC-03 effect receipts; SEC-04 worker isolation; SEC-05 cancellation and recovery; SEC-06 memory controls | E05/E06/E10 pass; T07–T09/T11/T12/T16/T21 pass; no unsafe native tool access |
| G5 P0 voice and stabilization | VOICE-01 PTT and audio worker; VOICE-02 local STT/TTS; VOICE-03 transcript/review; QA-01 E2E and benchmark; REL-01 package/runbook | E09, P0 acceptance matrix and owner review; actual measurements documented |
| G6 P1 expansion | MCP-01 allowed connectors; AUTO-01 browser DOM/desktop native adapters; VOICE-04 optional wake word/languages; SCHED-01 scheduler; UI-01 desktop | T17–T20 as applicable; renewed threat review; separate PRs |

## 2. Dependency order and first sprint

```mermaid
flowchart LR
  G0[Docs review] --> G1[Feasibility]
  G1 --> G2[Core and local tool]
  G2 --> G3[Controlled intelligence]
  G3 --> G4[Policy / effects / recovery]
  G4 --> G5[Local voice and MVP]
  G5 --> G6[Optional P1 expansions]
```

G1 may run safe offline experiments while docs review resolves final defaults, but no live inference before terms/budget and no write-capable delegation before G4 security gate. G3 can implement fake adapters and read-only scopes, not unsafe actions. Voice adapters can be prototyped with fake core interfaces independently after contracts fixed.

First implementation PR after G0: CORE-01 through CORE-05. Create package, typed IDs/status/errors/ports, composition root, SQLite migration, local time/status tool, CLI with fake engines, and unit tests. No external API calls. Acceptance demo: create task → deterministic time response → persistent event → reopen and view task → all providers disabled and same local command still succeeds.

Second PR: bounded fake engine lifecycle, route tests and error mapping. Real adapter PRs are separate with E01/E02 and E06 evidence. Third party API integration defaults disabled until budgets/model allowlists configured.

## 3. Backlog conventions

Each issue should specify ID and PRD requirement, user story, scope/out-of-scope, dependencies, acceptance test IDs, security/quota implications and owner review. Use branch naming feat/core-task-state, feat/engine-opencode, fix/quota-cooldown, docs/architecture. No direct main edits after initial bootstrap. No merge without owner approval.

## 4. Release checklist

- Owner confirms D01–D08 or records explicit bounded alternatives.
- All implemented P0 test gates pass; blocked feature clearly disabled and release scope updated if needed.
- Version/auth/terms and quota settings verified; paid default blocked.
- Sandbox and policy gates verified for native/host actions; stop and restart recovery tested.
- Local speech benchmarks reported with hardware and limitations.
- Dependency and voice model licenses reviewed, reproducible setup, private storage and no keys in Git.
- User runbook covers config, offline mode, pause, cancel, logs, delete memory, update and rollback.
- PR review and owner-approved merge; tag release only after acceptance.

No unsupported time estimates or completion percentages. Estimate effort after experiments and split tasks by evidence and dependency.
