---
name: quota-management
description: "Implement or review Groq, OpenRouter, Gemini auxiliary API routing, usage budgets, rate limiting and retries."
---

# quota management

Read the root AGENTS.md before starting.

Use one auxiliary gateway with provider-specific adapters. Skip calls for deterministic local commands. Check budget, cooldown, model eligibility and shared provider constraints before reserving capacity atomically. Handle 429/reset information, bounded retries and unknown usage without aggressive probes. Disable paid fallback unless explicitly approved. Test concurrency, exhaustion, restart and all-providers-unavailable behavior using fakes.
