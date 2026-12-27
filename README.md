# JARVIS — Personal AI Assistant

A local-first personal assistant for text and voice, designed to conserve external inference quotas.

## Agreed scope

- OpenCode is the primary agent; Antigravity (AGY) is the backup agent.
- Groq → OpenRouter → Gemini API is a separate, limited-use auxiliary LLM chain.
- Prefer deterministic local commands and local speech processing.
- Preserve tasks, conversation history and memory locally; enforce permissions before actions.
- Images, video, camera and visual screen perception are outside the initial release.

## Development status

Foundation and architecture planning. No runtime features are implemented yet.

Start with [AGENTS.md](AGENTS.md) and the [documentation index](docs/README.md) once the foundation commit is present.
