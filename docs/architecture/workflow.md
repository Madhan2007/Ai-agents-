# Runtime and development workflow — starter draft

```mermaid
stateDiagram-v2
 [*] --> RECEIVED
 RECEIVED --> ROUTED
 ROUTED --> WAITING_APPROVAL
 ROUTED --> RUNNING
 WAITING_APPROVAL --> RUNNING: approved
 WAITING_APPROVAL --> CANCELLED: denied
 RUNNING --> VERIFYING
 RUNNING --> PAUSED_QUOTA
 RUNNING --> RECONCILING: outcome unknown
 RECONCILING --> VERIFYING: effect confirmed
 RECONCILING --> RUNNING: safe to continue
 RECONCILING --> FAILED: cannot establish safe state
 PAUSED_QUOTA --> ROUTED: eligible later
 VERIFYING --> COMPLETED
 VERIFYING --> FAILED
 RUNNING --> FAILED
 RUNNING --> CANCELLED: cancellation confirmed
 COMPLETED --> [*]
 FAILED --> [*]
 CANCELLED --> [*]
```

1. Normalize text or a local speech transcript; create a task and deadline.
2. Resolve explicit local commands without inference. If ambiguous or sensitive, clarify.
3. Route complex/general agent work to OpenCode. AGY only for eligible safe continuation after primary failure. Route selected small language tasks to the separate auxiliary gateway.
4. Reserve available budget before provider calls. Unknown allowances are not unlimited. Bounded backoff and cooldown on 429; don't retry authentication, denial or invalid arguments automatically.
5. Validate typed actions and authorization, persist intent, execute under enforced scope, then record outcome. Approvals expire and bind to exact arguments. Reconcile unknown effects before switching engines.
6. Verify output/effects, persist final status and reply in text; speak locally if enabled.

## Developer workflow
Issue / requirement → design and acceptance tests → feature branch → implementation → mocked unit/integration/security tests → review PR → owner-approved merge. Live provider tests are opt-in. Changes to architecture or scope require a documented decision. Do not report verification without evidence.
