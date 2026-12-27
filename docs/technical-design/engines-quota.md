# Engine Integration and Quota Conservation

Version 0.1 | 27 December 2026 | Design and feasibility contract

## 1. Two independent paths

Main agent path: OpenCode first, AGY only after eligible primary failure (or primary unavailable before dispatch), safe reconciliation and backup budget check. Direct lightweight API path: Groq first, OpenRouter backup, Gemini API final backup. Local deterministic path bypasses both. Never promise unlimited free inference; agent-internal model turns can consume quota even when zero JARVIS auxiliary calls occur.

## 2. Documented capabilities and verification

| Integration | Documented evidence | Required local verification |
|---|---|---|
| OpenCode | [CLI commands](https://opencode.ai/docs/cli/commands) supports JSON run output. [API reference](https://opencode.ai/docs/build/api) exposes versioned server surfaces; some are experimental. | Installed version, JSON event fixtures, supported session/cancel method, private process/server and auth, allowed provider terms, native tool restrictions |
| OpenCode permissions | [Permissions](https://opencode.ai/docs/permissions) distinguishes V1 permission/bash/task from V2 permissions/shell/subagent. | Generate config for installed version; confirm deny overrides and subagent/native-tool containment |
| AGY | [Headless CLI](https://antigravity.google/docs/cli/headless/) documents JSON, NDJSON, conversation IDs, timeout flag and sandbox option. | Authenticated CLI, JSON failures/status, process-tree cancel, sandbox enforcement, actual entitlement |
| AGY quota | [Plans and AI credits](https://antigravity.google/docs/plans/) describes plan-based usage. | Owner plan, allowed automation and overage settings; subscription not automatically API allowance |
| Groq | [Rate-limit headers](https://console.groq.com/docs/rate-limits) identifies request/day and token/minute headers with 429 retry hint. | Account/model RPM, TPM, RPD and any other limits; parse actual headers |
| OpenRouter | [Rate-limit docs](https://openrouter.ai/docs/api_reference/limits) describe free-model request counters, key info and conditional headers; streamed errors may occur after HTTP 200. | Authorized free models and upstream restrictions, credit/limit info, no paid fallback |
| Gemini API | [Rate limits](https://ai.google.dev/gemini-api/docs/rate-limits) documents project-level RPM/TPM/RPD and model-specific constraints; RPD reset at Pacific midnight. | AI Studio project actual quotas, terms, pricing, enabled tools/models |

No account-specific limit verified. Product and provider terms must authorize the intended use, including any unattended or subscription workflows. Do not automate consumer surface scraping or rotate identities to bypass limits. Provider-side retries, fallback and tool calls may create hidden usage; configure defensively or disable if cost/permission cannot be bounded.

## 3. Engine adapter design

Start with CLI JSON in isolated disposable directory; later prefer stable authenticated local API if installed version supports required session/cancel/events. Never parse decorative terminal text as authoritative. Version detection uses local binary help/version; each adapter keeps parser fixtures and capability flags.

Candidate read-only health probes, run only after authenticating legitimately, enabling native deny policies and OS isolation:

```text
opencode --version
opencode run --help
opencode run --format json "Reply exactly JARVIS_OK"
agy --version
agy --help
agy -p "Reply exactly JARVIS_OK" --output-format json --sandbox --print-timeout 60s
```

These are documented candidate commands, not tested here. Use no permission-skipping or auto-approval flags. Pin absolute executable path, shell=False, explicit working directory, minimal env, capped stdout/stderr, deadline and process-group/Job Object teardown. Sanitize stderr. JSON parsing must check terminal result and semantic status, not exit code alone. Unknown or truncated streams are failures/reconciliation, not success. Do not inherit the owner's unrestricted shared native session. Capture session ID and attempt ID separately; never reuse a session across engines.

## 4. Budget model and settings

For each provider/model/quota group persist limits for request windows, input and output tokens where known, cost ceiling, eligibility, cooldown_until, configured reserve, outstanding reservations, measured usage and evidence timestamp. Quota groups can share upstream account limits even across adapters; group them explicitly when known.

Conservative defaults: auxiliary disabled until owner sets authorized limits and explicitly allows model IDs; paid budget zero; max active inference 1; configured reserve margin (proposed 20% of each verified limit, round conservatively); token estimation conservative, enforce max_output where supported. Set JARVIS ceiling below provider limit. Track agent invocation budget and observed usage without pretending exact internal token/turn balance is known; configure operator caps and stop on unknown entitlement. No numeric account quotas invented.

```text
reserve(provider, group, est_input, max_output, deadline):
  begin transaction (single writer)
  check enabled, verified model/price, cooldown and shared group
  compute committed + active reservations in all relevant windows
  reject if new reservation exceeds any conservative ceiling
  insert reservation, commit
  dispatch with explicit deadline and output bound
  record reported usage; otherwise keep conservative charge
  settle reservation exactly once; update health and cooldown
```

A cancelled or timed-out request counts conservatively until reconciled; release only proven undispatched reservations. Observe provider reset times, not local midnight by default. Use monotonic elapsed time for same-process deadlines, UTC for persisted reset/restart. Limit status queries (not inference) and cache results. Never store API key as quota-group identity.

## 5. Failure and fallback matrix

| Condition | Action |
|---|---|
| 429 / capacity error | Parse provider reset/retry hint; record cooldown; skip for eligible same-chain alternative with available budget |
| Timeout, 503, transport failure | Classify unknown until effect or usage reconciled; eligible backup only for safe continuation |
| Auth or model unavailable | Disable invalid configuration until owner corrects; no hammering or identity rotation |
| Invalid arguments, policy denied, unsafe output | Stop, clarify or report; no fallback to bypass restriction |
| Malformed/partial structured output | Mark failed/unknown; no automatic repeated agent action; verify receipts |
| All providers unavailable | Local-only mode; queue if requested or return actionable failure |
| Paid model/route discovered | Deny unless owner explicitly configured budget and provider consent |
| User cancellation | No fallback; cancel active attempt, reconcile if needed |

Default max agent attempts: two distinct engines; no same-provider retry by default. Auxiliary at most one attempt per eligible provider (three total) but never mandatory; a per-task budget can reduce it to one or zero. No parallel racing. Use jittered cooldown on retryable errors with absent hint; no automatic loop. When a request might be oversized, shrink or ask instead of retries. Usage status always labels actual vs estimated vs unknown.

## 6. Privacy and practical quota savings

Minimize system prompt/history, use local FTS and explicit user preferences, prefer templates for common commands and response formatting, avoid repeated summaries, cache safe read-only derivations with scope/TTL, and convert speech locally. Text sent to engines is limited to task-required authorized context. Local routes never call remote status/model discovery by default. Do not use free models for sensitive content unless sender has approved the data destination and terms.

## 7. Evidence gates

E01/E02 version/auth/parse, E03 quota/terms, E04 session, E05 cancellation/process tree, E06 permissions/isolation, E07 provider error fixtures and capped real smoke, E08 owner budget verification. Record dates, model, account label, policy, observed events and failures without credentials. Approval to test is not approval for paid usage. Until these gates pass, use fake adapters and keep real write-capable paths disabled.
