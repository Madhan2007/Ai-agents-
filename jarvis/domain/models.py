"""Domain models for JARVIS.

Typed data contracts following the modular monolith architecture.
Core depends on these contracts, not on SDK internals or raw shell commands.
"""

from .contracts import Task, Memory, Preference, QuotaReservation, TaskStatus, Route, PolicyTier, TaskID, ISO8601, ApprovalGrant


# Alias for convenience
TaskStatusEnum = TaskStatus
RouteEnum = Route
PolicyTierEnum = PolicyTier
ApprovalGrantEnum = ApprovalGrant
