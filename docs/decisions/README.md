# Architecture Decision Records (ADR) and Developer Handover

Version 0.1 | 27 December 2026 | Decisions for owner review

## 1. Decision register

Accepted requirement = explicitly agreed product direction. Proposed = recommended implementation pending review/feasibility. Supersede by new ADR with reason, do not silently change behavior.

| ADR | Status | Context, decision and rationale | Consequence / evidence |
|---|---|---|---|
| ADR-001 Engine hierarchy | Accepted requirement | OpenCode primary, AGY safe backup; avoid relying on direct APIs as main brain. | Keep engine port; E01–E06 validate; no blind fallback. |
| ADR-002 Auxiliary quotas | Accepted requirement | Separate Groq → OpenRouter → Gemini chain for sparse explicit purposes; deterministic first; budget reserve. | No mandatory classifier/post-summary; conservative ledger; E03/E07/E08. |
| ADR-003 Input scope | Accepted requirement | Text and voice only; no images/video/camera/visual screen perception. | Local PTT first, text fallback; P1 wake word; E09. |
| ADR-004 Deployment | Proposed | Single-user Python modular monolith with isolated workers, rather than distributed services or swarm. | Lower ops complexity; isolate native agents; confirm OS/toolchain. |
| ADR-005 Storage | Proposed | SQLite, local search, user-owned memory and master task state. | No separate vector DB initially; migrations/backup/recovery; E10. |
| ADR-006 Safety boundary | Proposed implementation of agreed safety | Typed broker for host effects, native tool deny rules and OS isolation; no arbitrary shell. | Security gate blocks unsupported writes; E06. |
| ADR-007 Failure policy | Proposed | Journal effects and reconcile unknown before retries, bounded backup, no paid auto fallback. | Cannot guarantee exactly-once external effects; T05/T07/T10. |
| ADR-008 UI progression | Proposed | CLI first; local desktop after reliable core, not UI-first. | Same contracts across interfaces; no image pipeline. |
| ADR-009 Documentation | Proposed | Markdown authoritative, editable DOCX review exports hashed from sources. | Update source with ADR, not Word-only edit; keep private data out of public repo. |

Evidence for actual engine and quota behavior in [research](../research/README.md); owner decisions D01–D08 in [PRD](../requirements/PRD.md). The exact OS isolation mechanism, provider versions/models, license and retention are unresolved; no ADR assumes a specific paid account or hardware.

## 2. Developer handover and workflow

Read root AGENTS.md, docs index, requirement IDs and related ADR before code. For task-specific guidance load canonical .agents/skills: architecture-design, engine-integration, quota-management, safe-tool-execution, voice-pipeline, memory-and-state, quality-and-delivery. OpenCode-specific entries reference canonical skills. Verify skill discovery on installed versions; repository presence does not establish compatibility.

Do not confuse development skills with runtime tools. No skill authorizes host actions, credential access, paid inference or merging main. Start implementation with fakes, add opt-in live experiments later. Tests should exercise state transitions, effect uncertainty, quotas, denial and recovery with no provider calls.

PR template: summary; requirement IDs; design/ADR changes; tests run and observed results; skipped tests and blockers; security/quota impact; rollback; reviewer action. Record evidence separately from design targets. If a new requirement conflicts with accepted scope, request owner decision and update PRD/ADR before expanding.

## 3. Open decision log

- D01 Confirm OS/CPU/RAM/GPU and supported Python toolchain.
- D02 Confirm installed OpenCode/AGY versions, auth, permission/sandbox behavior, terms and quotas.
- D03 Confirm auxiliary eligible model list, account/project quotas, free/authorized budget and data-sharing.
- D04 Confirm language support and local voice/model licenses with benchmarks.
- D05 Confirm retention and local backup.
- D06 Select project license; review dependencies/SDK/voice model license and distribution constraints.
- D07 Select and prove OS confinement before enabling real writes.
- D08 Desktop UI technology and P1 features after P0.

Owner review records accepted, changed or blocked decision with date, reason and linked evidence.
