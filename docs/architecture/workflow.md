# JARVIS Runtime and Development Workflows

Version 0.1 | 27 December 2026 | Proposed control flow

## 1. Request and local path

1. Accept typed request or local transcript. Stop is handled immediately by the controller rather than classified by AI. Confirm unclear voice text or sensitive intent.
2. Create a task ID, session link, deadline and cancellation flag; persist RECEIVED before processing.
3. Run deterministic intent matcher against anchored command templates and registered aliases. Reject mixed/ambiguous partial matches; do not execute a guessed subset.
4. For local commands, validate arguments and policy, create effect intent if needed, execute in scoped adapter, verify result and persist status. Reply without AI.
5. For remaining requests, choose agent by default; choose auxiliary only for a small explicit eligibility list and budget. Context selection uses local metadata, not a compulsory classifier.

## 2. Agent and auxiliary dispatch

```mermaid
flowchart TD
  A[Request] --> B{Known safe local intent?}
  B -->|Yes| C[Policy + local tool]
  B -->|Ambiguous / sensitive| D[Clarify or deny]
  B -->|No| E{Explicit auxiliary eligibility?}
  E -->|Yes| F[Groq: budget + health]
  F -->|eligible error| G[OpenRouter]
  G -->|eligible error| H[Gemini]
  E -->|No| I[OpenCode: policy + health + budget]
  I -->|eligible failure| J{Previous effects reconciled?}
  J -->|Yes| K[AGY: own budget and policy]
  J -->|No| L[Pause for reconciliation]
  C --> M[Verify result]
  F -->|success| M
  G -->|success| M
  H -->|success| M
  I -->|success| M
  K -->|success| M
  M --> N[Persist and reply]
```

If an engine is disabled, unhealthy or exhausted, skip without a speculative inference call. Backup attempts are bounded; if no eligible provider remains, pause/return failure with offline alternatives. No cross-chain automatic fallback. Denial, user cancellation, invalid request, unsafe output or data-sharing refusal are not fallback triggers.

## 3. Task state machine

```mermaid
stateDiagram-v2
  [*] --> RECEIVED
  RECEIVED --> ROUTED
  RECEIVED --> WAITING_INPUT
  WAITING_INPUT --> ROUTED
  WAITING_INPUT --> CANCELLED
  ROUTED --> WAITING_APPROVAL
  ROUTED --> WAITING_INPUT
  ROUTED --> RUNNING
  ROUTED --> PAUSED_QUOTA
  ROUTED --> FAILED
  WAITING_APPROVAL --> RUNNING
  WAITING_APPROVAL --> CANCELLED
  RUNNING --> WAITING_APPROVAL
  RUNNING --> VERIFYING
  RUNNING --> RECONCILING
  RUNNING --> PAUSED_QUOTA
  RUNNING --> CANCELLING
  RUNNING --> FAILED
  CANCELLING --> CANCELLED
  CANCELLING --> RECONCILING
  RECONCILING --> VERIFYING
  RECONCILING --> ROUTED
  RECONCILING --> FAILED
  PAUSED_QUOTA --> ROUTED
  PAUSED_QUOTA --> CANCELLED
  VERIFYING --> COMPLETED
  VERIFYING --> FAILED
  VERIFYING --> RECONCILING
```

State rules: COMPLETED, FAILED and CANCELLED are terminal; partial results are a terminal outcome field, not a silent success. ROUTED may go WAITING_INPUT for ambiguity. Cancellation from any nonterminal pre-dispatch state may be immediate; from a running/verifying state it must first halt new work, cancel active operations and check receipts. Terminal notifications can be delivered again, but effects cannot be repeated. Deadline expiry cancels or reconciles; approvals may expire while paused. A resumed task rechecks scope, budget and authorization.

## 4. Example controlled action sequence

```mermaid
sequenceDiagram
  participant U as User
  participant C as Core
  participant A as Agent
  participant P as Policy broker
  participant D as SQLite
  participant T as Tool
  U->>C: Change the selected workspace file
  C->>D: Create task + route
  C->>A: Minimal authorized context
  A-->>C: Proposed typed patch
  C->>P: Validate scope + risk
  P-->>U: Preview exact target + diff
  U->>P: Approve operation
  P->>D: Consume grant + record intent
  P->>T: Execute within scope
  T-->>P: Outcome and observed diff
  P->>D: Journal receipt
  C->>D: Verify + complete task
  C-->>U: Result and limitations
```

If the tool result is missing after dispatch, journal UNKNOWN and reconcile actual target state. If already applied, do not repeat. If proven not applied and retry is allowed, obtain a new grant if required. If ambiguous, pause and ask. A sandboxed coding agent's workspace changes are inspected and only applied to the chosen host workspace through an authorized diff application.

## 5. Voice, cancellation and restart

Push-to-talk → local speech capture → STT → transcript → normal request workflow → final text → local TTS. Mute interrupts speech, Stop cancels task and speaker. No conversation loop automatically restarts microphone. Audio pipeline errors never invoke inference automatically.

Restart procedure: load nonterminal tasks and interrupted attempts; mark lost running attempts as RECONCILING; check process identity and receipts before retry. Do not kill a PID solely from a stale database value. Expose user choices: continue safely, inspect effects or cancel. Recover usage reservations conservatively; never assume an unobserved provider request was free.

## 6. Development workflow

Requirement/issue → ADR or design update if needed → test cases → feature branch from main → implementation → local lint, unit/integration/security tests → PR with requirement IDs and checked evidence → owner review and merge. No forced updates or direct development on main. No live credentials or provider calls in normal CI; manual integration tests use opt-in capped accounts and disposable workspaces.

Definition of done: relevant tests pass, no new uncontrolled tool path, redaction verified, failure and cancellation tested, dependencies pinned/licensed, documentation updated, remaining limitations visible and reviewable. A docs-only PR does not constitute a product release.
