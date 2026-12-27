# Architecture overview — starter draft

```mermaid
flowchart TD
 T[Text input] --> C[Core orchestrator]
 V[Voice input] --> S[Local speech to text] --> C
 C --> R{Local-first router}
 R --> L[Deterministic tools]
 R --> A[Agent gateway]
 A --> O[OpenCode primary]
 A --> B[AGY backup]
 R --> G[Auxiliary gateway]
 G --> Q[Groq]
 G --> U[OpenRouter fallback]
 G --> M[Gemini final fallback]
 L --> P[Policy and tool broker]
 O --> P
 B --> P
 P --> X[Scoped local execution]
 C <--> D[(SQLite task and memory)]
 G <--> D
 X --> C
 G --> C
 C --> Z[Text response]
 Z --> W[Local text to speech]
```

The diagram is a logical design, not proof that native engine calls are intercepted. Engine configurations and OS isolation must independently deny unmediated host tools. Use a scoped sandbox/workspace for native coding operations and a controlled broker for host actions.

## Components
- Core: intent rules, task state, context, route, verification, response.
- Agent gateway: adapters, normalized events, health, session mapping and cancellation.
- Auxiliary gateway: budgets, provider eligibility, structured error mapping, cooldown and minimal context.
- Policy/tool broker: allowlisted typed tools, approvals bound to arguments, scoped execution, audit and result verification.
- State store: SQLite task, event, effect receipt, memory and usage records.
- Voice: push-to-talk initially; local STT/TTS with keyboard fallback.

## Required proof before enabling real actions
Verify installed engine interfaces, auth, supported terms, machine-readable output, cancellation, native tool isolation and quota behavior. A failed safety experiment blocks write-capable delegation. No model or performance claim is measured yet.
