# JARVIS High-Level Architecture (HLD)

Version 0.1 | 27 December 2026 | Proposed implementation baseline

## 1. Architecture goals

JARVIS owns routing, state, authorization and user interaction. OpenCode and Antigravity are replaceable agent engines, not the central database or permission authority. Groq, OpenRouter and Gemini are a separate, limited auxiliary text inference path. A modular monolith gives the single user a small deployment footprint without coupling policy or persistence to one provider.

The architecture implements [PRD](../requirements/PRD.md) FR-01–FR-20 and NFR-01–10. The design preserves local use during internet and quota outages. Every external provider is optional until its feasibility tests pass.

## 2. System context and primary flow

```mermaid
flowchart TD
  U[User: text / push-to-talk] --> I[CLI / local interface]
  I --> P[Local STT / input normalization]
  P --> C[Core orchestrator and task manager]
  C <--> S[(SQLite state, memory, usage, approvals)]
  C --> R{Local-first policy router}
  R -->|Recognized command| L[Typed local tools]
  R -->|Agent work| A[Agent gateway]
  R -->|Eligible small text task| X[Auxiliary gateway]
  A --> O[OpenCode primary]
  A -->|Eligible safe backup| G[AGY]
  X --> Q[Groq]
  X -->|Eligible fallback| OR[OpenRouter]
  X -->|Eligible final fallback| GM[Gemini API]
  L --> B[Policy and tool broker]
  A -->|Validated action proposals| B
  B --> W[Scoped host tools / isolated workspace]
  W --> V[Verify and journal effects]
  A --> V
  X --> V
  V --> C
  C --> F[Text reply and local TTS]
  F --> U
```

Reading order: interface → core → route → selected handler → verification → durable state → reply. The three routes are alternatives, not a mandatory sequence. Safety and budget checks apply before external dispatch and at each side effect. Provider engines may perform internal tool actions; the diagram does not assert that the broker intercepts them. Isolation and native permissions must independently prevent bypass.

## 3. Layers and responsibility boundaries

| Layer | Owns | Must not own |
|---|---|---|
| Interface | Input, transcript, display, speech state, confirmation UX | Provider decisions or policy bypass |
| Core | Task lifecycle, intent rules, context selection, route, verification | SDK internals or raw shell commands |
| Agent gateway | Normalized engine events, session mapping, health/cancel, bounded execution | Approval or host permissions |
| Auxiliary gateway | Model allowlists, budgets, reservations, cooldown, error mapping | Agent execution or host tools |
| Policy / tools | Typed tool registry, risk/scopes, grants, effect receipts, broker | Inference routing or unbounded commands |
| Persistence | SQLite transactions, migrations, task/event/state/memory, retention | Agent hidden state as authority |
| Platform | Audio device, process isolation, OS application adapters, credentials | Autonomous decisions |
| Observability | Correlation IDs, metrics, redacted audit | Secret or raw transcript collection |

Cross-cutting scheduler is P1 and creates the same task request as the interface. A desktop UI is P1 and must call the same core service. No direct UI-to-provider or UI-to-tool path.

## 4. Component and dependency model

```mermaid
flowchart LR
  CLI[CLI / future desktop] --> APP[Application services]
  APP --> DOMAIN[Domain contracts and policies]
  ADAPTERS[Engine / provider adapters] --> DOMAIN
  VOICE[Speech adapters] --> DOMAIN
  TOOLS[OS / MCP adapters] --> DOMAIN
  DB[SQLite repositories] --> DOMAIN
  ROOT[Composition root] --> APP
  ROOT --> ADAPTERS
  ROOT --> VOICE
  ROOT --> TOOLS
  ROOT --> DB
```

The composition root wires ports to implementations; core depends on contracts. Use Python and typed models provisionally, asyncio for bounded I/O; avoid dependency cycles and framework imports in domain. SQLite is the only mandatory database. No separate network services, message broker or vector database for P0.

## 5. Deployment and trust boundaries

| Zone | Contents | Access restrictions |
|---|---|---|
| Trusted user session | CLI, core, approval UI and broker | Normal OS user, never administrator by default; local-only IPC if introduced |
| Private local data | SQLite, credentials reference, audio cache | User-owned directory; no automatic cloud sync; secret store separate |
| Isolated agent workspace | Disposable copy/worktree, restricted CLI child process | Only explicitly scoped files; deny access to host credentials and other directories; deny arbitrary egress except authorized provider path |
| External providers | OpenCode-selected provider, AGY upstream and auxiliary APIs | Explicit account auth/terms, minimal text, no local files sent by default |
| External MCP tools (P1) | Approved servers and narrow credentials | Tool and origin allowlists, scopes, independent policy checks |

```mermaid
flowchart LR
  subgraph Host[Trusted local user boundary]
    UI[User interface] --> C[Core]
    C --> P[Policy broker]
    C <--> DB[(Local SQLite)]
    P --> H[Approved host adapters]
  end
  subgraph Box[Restricted worker boundary]
    E[Agent process]
    W[Scoped workspace]
    E --> W
  end
  subgraph Remote[External]
    L[Authorized provider endpoints]
  end
  C -->|limited request| E
  E -->|approved network only| L
  E -->|proposal, not authority| P
  C -->|aux gateway policy| L
```

Sandbox implementation OS-specific. A private working directory alone is not isolation; an OS-level restriction and adversarial fixture tests are mandatory. If installed engine cannot safely run, disable write-capable execution. Authentication may need a minimal credential path in worker, never broad home access.

## 6. Runtime quality attributes

- Availability: fuse/cooldown independent providers; deterministic offline paths do not depend on external health checks. Pause on exhaustion without polling rapidly.
- Security: no model authorizes its own actions; external text treated as data; version-specific engine restrictions plus process/filesystem/network controls.
- Consistency: durable intents/receipts and optimistic state transition; at-least-once events, idempotent processing; external exactly-once effect not guaranteed.
- Performance: local rules before external inference, bounded context and audio worker memory; measure on owner hardware rather than claim fixed speed.
- Extensibility: replace adapters without changing task contracts. Add P1 browser and MCP as typed tools, not unrestricted host extensions.
- Observability: structured state and counters rather than raw messages; distinguish engine invocations from provider requests (internal engine turns may not be visible).

## 7. Storage and integration contracts

See [LLD](../technical-design/README.md), [memory/data design](../technical-design/memory-data.md), [engine integration](../technical-design/engines-quota.md), [security](../security/README.md) and [voice UX](../technical-design/voice-ux.md). The master task ID remains stable across all engine attempts; engine session IDs are internal mapping keys. An immutable event sequence and effect receipt are persisted transactionally with state.

## 8. Technology decisions

| Concern | Candidate | Alternative / selection gate |
|---|---|---|
| Backend/core | Python modular monolith, typed models | Confirm runtime and lock dependencies |
| Engine interface | OpenCode CLI JSON first; API later | AGY headless; pin and test exact version |
| Database | SQLite + migrations + optional FTS5 | No vector DB until retrieval benchmark requires it |
| Speech | Faster-Whisper, local TTS candidate | Whisper.cpp / Sherpa-ONNX, voice license review |
| Tools | Native allowlisted OS adapters | MCP + Playwright in P1, no visual screen input |
| Interface | CLI first, local desktop later | Avoid UI framework choice before OS confirmation |
| Tests | Pytest, fake adapters and injected clocks | OS-specific live tests opt-in with quota caps |

Decisions are linked to [ADRs](../decisions/README.md). Current evidence supports trying documented interfaces, not a claim of working local integration.
