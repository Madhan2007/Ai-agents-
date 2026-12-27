# JARVIS — Personal AI Assistant

A local-first personal assistant for text and voice, designed to conserve external inference quotas.

## Agreed scope

- OpenCode is the primary agent; Antigravity (AGY) is the backup agent.
- Groq → OpenRouter → Gemini API is a separate, limited-use auxiliary LLM chain.
- Prefer deterministic local commands and local speech processing.
- Preserve tasks, conversation history and memory locally; enforce permissions before actions.
- Images, video, camera and visual screen perception are outside the initial release.

## Development status

Engineering documentation baseline v0.1 is ready for owner review. Runtime code, installed-engine integration and feasibility experiments have not been implemented or verified. Follow the roadmap gates; never enable write-capable engine control until isolation is proven.

Start with [AGENTS.md](AGENTS.md) and the [documentation index](docs/README.md). Editable [Word exports](docs/docx/README.md) accompany the Markdown documents. Read [research and feasibility](docs/research/README.md), [PRD](docs/requirements/PRD.md), [high-level architecture](docs/architecture/overview.md), and [roadmap](docs/roadmap/README.md) before implementation.
