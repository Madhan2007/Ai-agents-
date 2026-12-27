# JARVIS Low-Level Software Design (LLD)

Version 0.1 | 27 December 2026 | Proposed contracts, not implemented code

## 1. Package structure and dependency rules

```text
src/jarvis/
  domain/           contracts, enums, errors, policy types
  core/             orchestrator, router, task service, context
  ports/            AgentEngine, LLMProvider, Tool, Store, Speech
  engines/          opencode, antigravity, process supervisor
  llm/              groq, openrouter, gemini, gateway, quota
  security/         authorization, approvals, redact, isolation
  tools/            registry, system, apps, workspace, mcp (P1)
  memory/           SQLite repositories, migrations, retrieval
  voice/            capture, stt, tts, controller
  interfaces/       CLI, local desktop (P1)
  config/           settings, validators, credential references
  bootstrap.py      composition root
tests/{unit,integration,security,e2e}/
scripts/            diagnostics, opt-in feasibility checks
```

Prefer a src layout and pyproject.toml with pinned/locked dependencies once OS and toolchain confirmed. No imports of provider SDKs from domain/core, no circular imports, no public networking by default. Async ports use cancellation context and dependency-injected clock, repositories and process runner. Blocking audio/local inference runs on a bounded worker, not the main event loop.

## 2. Canonical data contracts

Use validated immutable request and event structures; mutable task state only through repository transitions. Example field names are the expected API contract; specific Pydantic/dataclass implementation is pending.

| Type | Required fields / constraints |
|---|---|
| TaskRequest | schema_version, task_id UUID, session_id UUID, input_text, source text/voice, created_at UTC, deadline_at UTC, workspace_id nullable, priority normal/urgent, locale optional |
| RouteDecision | task_id, route LOCAL/AGENT/AUXILIARY/CLARIFY/DENY, reason_code, tool_name nullable, eligibility_key nullable; local rule version |
| TaskResult | task_id, status, outcome success/partial/failure/cancelled/unknown, response_text, verified_effect_ids, error_code nullable, usage_records, final_at |
| EngineRequest | attempt_id, task_id, engine_session_id optional, safe_context, workspace_scope, tool_policy_id, deadline, max_steps if supported; no arbitrary shell string |
| EngineEvent | attempt_id, seq, timestamp, kind, optional text_delta, payload validated and size-bounded; duplicate sequence ignored |
| ProviderRequest | attempt_id, task_id, purpose enum, redacted messages, model policy, max_output_tokens, deadline, estimated_input_tokens |
| ProviderResult | status, output_text or schema-valid payload, usage known/estimated/unknown, provider/model IDs, normalized error, reset hints |
| ToolRequest | task_id, effect_id, tool_id/version, typed arguments, scope_id, expected precondition, approval_id optional |
| ToolResult | effect_id, status APPLIED/NOT_APPLIED/UNKNOWN, evidence ref, result summary, redacted error, verified_at optional |
| ApprovalGrant | approval_id, task_id, effect_id, canonical argument hash, target scope, expiry, decision, consumed_at |
| MemoryRecord | id, kind, text or reference, provenance, sensitivity, trust status, created/updated/expiry; owner-controlled |

Enums: task statuses as defined in workflow; provider error categories AUTH, RATE_LIMIT, UNAVAILABLE, TIMEOUT, INVALID_REQUEST, MALFORMED, DENIED, CANCELLED, UNSAFE, UNKNOWN. Normalize once in gateway. Never map unknown response to success. Timestamps UTC; application displays local timezone. User text and external output lengths bounded; unknown fields rejected for security-sensitive contracts.

## 3. Port contracts

```python
class AgentEngine(Protocol):
    async def health(self) -> EngineHealth: ...
    def run(self, req: EngineRequest, *, cancel: CancelToken
            ) -> AsyncIterator[EngineEvent]: ...
    async def cancel(self, attempt_id: UUID) -> CancelResult: ...

class LLMProvider(Protocol):
    async def generate(self, req: ProviderRequest, *,
                       cancel: CancelToken) -> ProviderResult: ...
    async def health(self) -> ProviderHealth: ...

class Tool(Protocol):
    async def execute(self, req: ToolRequest, ctx: AuthorizedContext
                      ) -> ToolResult: ...
    async def reconcile(self, effect_id: UUID) -> ToolResult: ...

class TaskStore(Protocol):
    async def create(self, req: TaskRequest) -> None: ...
    async def transition(self, task_id, expected_version,
                         next_status, event) -> int: ...
    async def load(self, task_id) -> TaskSnapshot: ...

class SpeechPort(Protocol):
    async def transcribe(self, audio, cancel) -> Transcript: ...
    async def speak(self, text, cancel) -> None: ...
```

Engine resume is expressed as run with a validated engine_session_id; capability flags indicate support, session IDs scoped to engine owner/workspace. Core creates a new attempt on backup, not a foreign-session resume. CancelResult records requested, confirmed, partial or unknown. Provider health must prefer local configuration and cached signals; no periodic model inference probes.

## 4. Routing algorithm

```python
async def route(req):
    match = rules.full_match(req.input_text)
    if match.ambiguous or match.needs_clarification:
        return clarify(match)
    if match.valid:
        return local(match)  # policy still enforced by broker
    if is_explicit_auxiliary_purpose(req) and aux_enabled():
        return auxiliary(req)
    return agent(req)       # OpenCode, eligible AGY backup
```

Auxiliary eligibility: explicitly selected lightweight paraphrase, extraction or short classification within configured size and known schema. No automatic classifier, post-processing LLM, parallel consensus, or general task escalation into auxiliary APIs. Cached results only when scope, source hash, model/version, TTL and privacy policy match; never replay actions or return stale live information.

## 5. Orchestrator and event handling

1. Deduplicate intake by caller idempotency key if present (distinct intentional user requests get distinct IDs).
2. Persist task + event; optimistic version guards transitions. Queue single active execution in P0. Text/Stop can interleave without spawning new host actions.
3. Resolve route and return clarification if needed. Build minimal context with local budget before any external request.
4. Reserve provider usage or acquire local tool scope; execute only selected route. Enforce a monotonic deadline and bounded event stream. Record each attempt start/end.
5. For tool proposals, validate typed schema, authority and preconditions; record intent atomically with grant consumption. Execute outside DB transaction and persist receipt.
6. Verify with actual tool evidence or explicit response validation. For read-only model answers describe them as model output, not observed effects.
7. Commit terminal snapshot and event, render response, optionally TTS. Text delivery failure does not re-run completed work.

Events: task.received, task.routed, task.waiting_input, approval.requested, approval.decided, attempt.started, attempt.completed, tool.intent, tool.receipt, task.reconcile, quota.changed, task.cancel_requested, task.terminal. Persist before broadcasting; in-process async subscribers may miss a notification but can replay by sequence. Logs separate from state and redact.

## 6. Execution and shared failure semantics

Task state and event committed together. Effect intent and one-time grant consumed together. Host effect occurs outside transaction; a crash between action and receipt creates UNKNOWN (not NOT_APPLIED). Reconciler checks deterministic postcondition against precondition and observed state. Non-idempotent and unresolved effects require user inspection. Stop invalidates pending grants and prevents new dispatch; process cleanup verified separately. Never rerun completed tasks on response redelivery.

## 7. Proposed configuration

Use typed TOML config with secrets loaded from OS credential store or untracked environment. Local startup should work without any keys. Config validation rejects unknown provider, invalid scope, missing model allowlist, disabled route or positive paid budget unless owner explicitly authorizes. Record version/config hash on each attempt.

| Setting | Proposed initial policy |
|---|---|
| core.max_active_tasks | 1 |
| core.local_deadline_seconds | 10; adjustable by specific tool |
| core.agent_deadline_seconds | 180; owner can extend explicitly |
| core.aux_deadline_seconds | 20 |
| core.max_agent_attempts | 2 total (primary + at most one backup) |
| core.max_aux_attempts | Up to 3 eligible distinct providers; no same-provider retry by default |
| quota.enabled | false until authorized limits and models configured |
| quota.paid_budget | 0 by default |
| security.default_policy | deny |
| voice.activation | push_to_talk; no raw persistence |
| memory.message_retention_days | proposed 30; owner review |

No fixed external rate limit or model slug in source. Provider-specific settings include ceilings, quota group, reserve margin, max input/output, permitted destinations and account label. Never persist actual key in config or logs.

## 8. Interface and diagnostics

Initial CLI commands: chat, status, tasks, cancel, approve, deny, memory list/get/delete, health, doctor. These are proposed JARVIS commands, not third-party CLI commands. Exit codes: invalid config / permission denied / incomplete task distinct from success. Human-readable and optional machine-readable result derived from same contract. Local CLI first; if FastAPI is added later bind loopback only, authenticate IPC and protect state-changing endpoints.

Developer diagnostics: report Python/OS, binary versions, available audio device, SQLite schema and provider eligibility without secrets. Live provider smoke tests must require explicit flag and capped eligible budget. See [engine design](engines-quota.md), [data model](memory-data.md) and [verification](../testing/README.md).
