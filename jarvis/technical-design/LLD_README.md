# Low-Level Design (LLD) Reference

Version 0.1 | Proposed implementation baseline

## Package Structure
```
jarvis/
├── __init__.py          # Package init, version, core exports
├── pyproject.toml       # Build system and project config
├── domain/              # Domain contracts and typed models
│   ├── contracts.py     # Enums, value objects, entity contracts
│   ├── models.py        # Typed data models
│   └── ...              # Additional domain types
├── infrastructure/      # SQLite adapters, engine adapters, voice adapters
│   ├── sqlite_repo.py   # SQLite task/memory persistence
│   ├── opencode_adapter.py  # OpenCode CLI JSON integration
│   ├── agy_adapter.py     # Antigravity headless CLI integration
│   └── quota.py          # Quota reservation model
├── application/         # Use cases / request handlers
│   ├── router.py        # Policy-driven routing logic
│   ├── task_manager.py  # Task state machine orchestration
│   └── approval_broker.py  # Grant validation and effect tracking
└── cli.py               # Command-line interface entry point
```

## Key Contracts
- **Task entity**: UUID-based ID, versioned status, route tracking, outcome tracking
- **Memory entity**: Provenance-aware, sensitivity-filtered, expiry-supported
- **QuotaReservation**: Conservative ceiling enforcement, 20% reserve margin
- **PolicyTier**: R0 (read-only) → R1 (reversible scoped) → R2 (one-time grant) → R3 (denied P0)

## SQLite Schema (planned)
- `tasks` table: id PK, session_id FK, status, route, priority, deadline, version, timestamps
- `memories` table: id PK, kind, content, provenance, trust, sensitivity, timestamps, expires_at
- `preferences` table: key PK, value, confirmation_at
- `schema_migrations` version tracking
- `approvals` table: one-time grants bound to task/effect/args hash/scope/expiry

## No SDK imports in domain
Core domain layer must not import OpenCode, AGY, Groq, OpenRouter, or Gemini SDKs.
Adapters implement the contracts; core depends only on contract interfaces.
