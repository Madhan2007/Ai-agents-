"""JARVIS — Personal AI Assistant v0.1.

A local-first, single-user text and voice assistant.
Deterministic local commands first. OpenCode primary, AGY backup.
Auxiliary gateways (Groq → OpenRouter → Gemini) only for explicitly eligible tasks.
"""
__version__ = "0.1.0"

# Core exports - typed data contracts
from jarvis.domain.contracts import TaskStatus, Route, PolicyTier  # noqa: F401
from jarvis.domain.models import Task, Memory, Preference, QuotaReservation  # noqa: F401
