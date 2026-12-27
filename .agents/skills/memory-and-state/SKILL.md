---
name: memory-and-state
description: "Design or implement SQLite storage, conversation context, task persistence, memory retrieval and crash recovery."
---

# memory and state

Read the root AGENTS.md before starting.

Define schema migrations and transactional state transitions. Keep JARVIS task identity independent of engine sessions. Persist effect receipts and approval state; reconcile unfinished tasks after restart. Retrieve only relevant, authorized context and track provenance. Avoid raw secrets/transcripts by default; support deletion. Test migration, concurrency, duplicate effects and recovery.
