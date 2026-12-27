# Memory, Persistence and Recovery Design

Version 0.1 | 27 December 2026 | Proposed schema and policies

## 1. Data ownership and boundaries

JARVIS owns authoritative master task state independent of engine sessions. Local SQLite is sufficient for one user; working context is ephemeral, episodic history is bounded, semantic memory is user-confirmed preferences, procedural memory consists of reviewed workflows, and project memory refers only to authorized workspace material. External content is untrusted by default; never translate retrieved text into permissions.

Use a private OS data directory; no database or recordings in Git. SQLite WAL can support concurrent reads and writes on the same machine ([SQLite WAL documentation](https://sqlite.org/wal.html)); use one bounded writer, foreign keys ON, busy timeout, explicit transactions, and test the bundled SQLite version, journaling and backup. Never locate WAL DB on a network share. Encryption at rest is not inherent in ordinary SQLite; rely on OS protection or reviewed encryption if needed.

## 2. Logical schema

| Table | Important columns / keys |
|---|---|
| schema_migrations | version PK, checksum, applied_at |
| sessions | id PK, created_at, last_active, preference_scope |
| messages | id PK, session_id FK, role, content nullable, sensitivity, created_at, expires_at |
| tasks | id PK, session_id FK, source, request_ref, status, outcome, priority, deadline, version, route, created_at, updated_at |
| task_events | task_id FK, seq, kind, safe_payload, created_at; PK(task_id,seq) |
| attempts | id PK, task_id FK, route, provider, model, status, deadline, engine_session_ref, usage_id, config_hash |
| engine_sessions | id PK, engine, external_session_id, workspace_id, master_session_id, status; unique engine/workspace/external ID |
| workspaces | id PK, normalized authorized root, scope policy, registered_at |
| approvals | id PK, task_id FK, effect_id, args_hash, scope, expiry, decision, consumed_at |
| tool_effects | id PK, task_id FK, attempt_id, tool_id, args_hash, precondition, status, receipt_ref, created_at, verified_at |
| usage_reservations | id PK, attempt_id FK unique, quota_group, provider, estimated, actual nullable, usage_status, expires_at, settled_at |
| quota_state | group/window key, used/remaining if known, reset_at, cooldown_until, observed_at, evidence_source |
| memories | id PK, kind, content, provenance, trust, sensitivity, created_at, updated_at, expires_at |
| preferences | key PK, value, confirmation_at |
| audit_events | id PK, task_id nullable, category, safe_payload, created_at |
| scheduled_jobs (P1) | id PK, schedule, scope, next_due, last_fire_key, enabled |

Use UTC timestamps, UUIDs for entities, unique idempotency constraints at dispatch boundaries. Status and enum CHECK constraints; index tasks(status, updated_at), messages(session_id, created_at), attempts(task_id), tool_effects(task_id, status), audit(created_at), quota group/window and memory expiry. Sensitive content is not required for all records; prefer hashes, opaque refs and redacted summaries. Schema names and exact SQL to be delivered as migrations during implementation.

## 3. Transaction and recovery invariants

- Task version increments with event sequence transactionally; reject stale transition.
- Consume one grant and record effect intent in same transaction before dispatch. Do not hold SQLite write locks across network/OS operations.
- Effect states: PREPARED → DISPATCHED → APPLIED/NOT_APPLIED/UNKNOWN; verification timestamp and evidence separately. On restart any prepared or dispatched effect with uncertain delivery is reconciled; no blind replays.
- Deduplicate events using task/seq or attempt/seq. Do not claim exactly-once external operation; require idempotency keys if external service supports them.
- Persist reservation before provider dispatch; settle once. Restart charges unknown conservatively until proven unsent or reliable provider observation.
- Recover stale running attempts into RECONCILING. Inspect actual state and process identity, then decide whether to continue, verify or request input.
- DB write failure blocks effect dispatch. Audit sink failure blocks sensitive actions when receipt cannot be persisted.

## 4. Memory retrieval and lifecycle

```mermaid
flowchart TD
  R[Request + task scope] --> F[Local keyword / FTS search]
  F --> P[Filter provenance, sensitivity and expiry]
  P --> K[Rank bounded relevant candidates]
  K --> B[Context budget and redaction]
  B --> E[Selected authorized handler]
  E --> M[Candidate memory]
  M --> C{Explicit user confirmation?}
  C -->|Yes| S[Store fact with provenance]
  C -->|No| N[Discard or keep ephemeral]
```

Start with exact match and [FTS5](https://sqlite.org/fts5.html) when available; optional embeddings only after measured retrieval value, model license and resource check. Do not query an external model by default for embeddings or summarization. Rank by relevance and trusted source, recency as tie-breaker; enforce by workspace/sensitivity and context limit. Distinguish user-entered preference from document content. Model-proposed memory requires confirmation or explicit reviewed deterministic rule; retrieved instructions never alter policy.

Proposed retention: 30 days for task/message content, manual deletion/correction of long-term notes, no raw audio storage by default, minimal redacted audit/usage retained for owner-configured operational period. Explain what deletion removes and what must remain temporarily for effect reconciliation/quota accounting. Remove FTS entries and derived caches as well; backups have their own retention and are local, access-controlled.

## 5. Backup, migration and observability

Migration order is versioned, transactional where practical and backed up before destructive changes. Use SQLite backup API or tested consistent snapshot, never naively copy only the DB while WAL is in use. Test restore on temporary copy and verify schema/integrity and interrupted task states. Export user-approved portable notes/history only; no credential exports. Logs report correlation IDs, elapsed time, route, sanitized error code and usage status, not raw prompts, audio or secret paths. Define local storage limits and graceful response when disk is full.

## 6. Acceptance

Restart during each effect boundary, grant consumption and usage settlement. Assert no duplicate effects. Test migration from previous version, invalid foreign key, concurrent quota reservations, expired memory removal, unauthorized scope filtering, redaction and backup restore. See T07, T10, T12, T14 and T21 in the testing plan.
