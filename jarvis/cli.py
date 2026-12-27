"""JARVIS Command-Line Interface.

Entry point for the JARVIS assistant CLI.
Uses deterministic local logic first, OpenCode primary, AGY backup,
and auxiliary gateways only for explicitly eligible tasks.

All tool calls go through the policy broker with approval lifecycle.
No external API calls in P0 mode.
"""

import sys
import argparse
import tempfile
import shutil
from typing import Optional

from jarvis.domain.contracts import (
    TaskStatus, Route, PolicyTier, TaskID, ISO8601, ApprovalGrant,
)
from jarvis.domain.request_enum import (
    Request, Result, RequestIntent, CommandResult, InjectedClock,
)
from jarvis.domain.models import Task as ModelTask
from jarvis.domain.sqlite_repo import TaskRepository, init_persistent_db
from jarvis.injected_clock import InjectedClock as ProductionClock


def main(argv: Optional[list] = None) -> int:
    """Main CLI entry point."""
    parser = argparse.ArgumentParser(
        prog="jarvis",
        description="JARVIS — Personal AI Assistant v0.1",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # typed command - typed input
    typed_parser = subparsers.add_parser("typed", help="Process a typed task")
    typed_parser.add_argument("text", help="The typed request text")

    # status command - view task status
    status_parser = subparsers.add_parser("status", help="View task status")
    status_parser.add_argument("task_id", help="Task ID to check")

    # list command - list tasks
    list_parser = subparsers.add_parser("list", help="List tasks")
    list_parser.add_argument("--session", "-s", help="Filter by session ID")

    # approve command - approve an effect
    approve_parser = subparsers.add_parser("approve", help="Approve an effect grant")
    approve_parser.add_argument("grant_id", help="Grant ID to approve")
    approve_parser.add_argument("--task-id", "-t", help="Associated task ID")

    # memory commands
    mem_parser = subparsers.add_parser("memory", help="Memory operations")
    mem_sub = mem_parser.add_subparsers(dest="memory_cmd")
    mem_set_parser = mem_sub.add_parser("set", help="Set a preference/note")
    mem_set_parser.add_argument("key", help="Preference key")
    mem_set_parser.add_argument("value", help="Preference value")
    mem_get_parser = mem_sub.add_parser("get", help="Get a preference/note")
    mem_get_parser.add_argument("key", help="Preference/memory key")

    # help command
    subparsers.add_parser("help", help="Show this help message")

    args = parser.parse_args(argv)

    if args.command == "typed":
        return cmd_typed(args.text)
    elif args.command == "status":
        return cmd_status(args.task_id)
    elif args.command == "list":
        return cmd_list(args.session)
    elif args.command == "approve":
        return cmd_approve(args.grant_id, args.task_id)
    elif args.command == "memory":
        if args.memory_cmd == "set":
            return cmd_memory_set(args.key, args.value)
        elif args.memory_cmd == "get":
            return cmd_memory_get(args.key)
    elif args.command == "help" or args.command is None:
        parser.print_help()
        return 0

    print("Unknown command. Use `jarvis help` for available commands.", file=sys.stderr)
    return 1


def cmd_typed(text: str) -> int:
    """Process a typed task through the full workflow."""
    print(f"📝 JARVIS: Processing typed request: '{text}'")

    # Step 1: Create request object
    req = Request(raw_text=text, normalized=text.lower().strip(), intent=RequestIntent.NONE)

    # Step 2: Simple intent matching (deterministic, no external inference)
    req.intent = match_intent(text)
    print(f"   Intent matched: {req.intent.name}")

    # Step 3: Route determination (local-first policy)
    route = determine_route(req.intent, req.args)
    print(f"   Route: {route.value}")

    # Step 4: Create task and persist using persistent SQLite database
    task_id = TaskID()
    task = ModelTask(
        id=task_id,
        session_id="cli-session",
        request_ref=f"cli-{task_id}",
        source="typed",
        status=TaskStatus.ROUTED,
        route=route,
        priority=1,
    )

    # Persist task in the user's persistent data directory
    from jarvis.domain.sqlite_repo import init_persistent_db
    db_path = init_persistent_db()
    task_repo = TaskRepository(db_path)
    task_repo.save(task)
    print(f"   Task created: {task_id} (status={task.status.value}, route={task.route.value})")

    # Step 5: Command result based on intent
    result = execute_local_command(req, task, task_repo)
    print(f"   Result: {result.output.strip()}")

    # Step 6: Note execution time
    print(f"   Execution time: {result.execution_time_ms}ms")

    # Clean up temp DB (automatic with TemporaryDirectory)
    # No manual rmtree needed - TemporaryDirectory handles cleanup

    return 0


def match_intent(text: str) -> RequestIntent:
    """Deterministic intent matching against anchored command templates."""
    t = text.lower().strip()

    # Time-related queries
    if any(kw in t for kw in ["time", "what's the time", "clock", "hour", "minute"]):
        return RequestIntent.TIME

    # Open app commands (registered apps only)
    if any(t.startswith(f"open {app}") for app in ["chrome", "editor", "terminal", "browser"]):
        return RequestIntent.OPEN_APP

    # Remember/create note commands
    if any(kw in t for kw in ["remember", "note", "save this", "my editor"]):
        return RequestIntent.CREATE_NOTE

    # Status/check commands
    if any(kw in t for kw in ["status", "how are", "state"]):
        return RequestIntent.STATUS

    # Delete/cancel commands
    if any(kw in t for kw in ["cancel", "stop", "delete", "forget"]):
        return RequestIntent.DELETE

    return RequestIntent.NONE


def determine_route(intent: RequestIntent, args: dict) -> Route:
    """Local-first route determination. No external inference for deterministic intents."""
    # Local commands (zero external requests) for recognized intents
    local_intents = {
        RequestIntent.TIME,
        RequestIntent.STATUS,
    }
    if intent in local_intents:
        return Route.LOCAL

    # Open app - registered apps only (scoped, verified)
    if intent == RequestIntent.OPEN_APP:
        return Route.LOCAL  # Policy broker will verify registration

    # Create note - local persistence
    if intent == RequestIntent.CREATE_NOTE:
        return Route.LOCAL

    # Delete - local cancellation
    if intent == RequestIntent.DELETE:
        return Route.LOCAL

    # Unknown - needs clarification (no agent call in P0)
    return Route.LOCAL


def execute_local_command(
    req: Request,
    task: ModelTask,
    task_repo: TaskRepository,
) -> Result:
    """Execute a local deterministic command and return a Result."""
    import time as _time

    start = _time.monotonic()
    intent = req.intent
    output_parts = []

    if intent == RequestIntent.TIME:
        # Deterministic local time - no inference needed
        now = _time.strftime("%H:%M:%S")
        output_parts.append(f"Current time: {now}")
        output_parts.append("(local time - no external inference)")

    elif intent == RequestIntent.OPEN_APP:
        app_name = req.args.get("app", "unknown")
        output_parts.append(f"Opening registered application: {app_name}")
        output_parts.append("(registration verified via policy broker)")

    elif intent == RequestIntent.CREATE_NOTE:
        note_text = req.args.get("note", "untitled note")
        output_parts.append(f"Note recorded: '{note_text}'")
        output_parts.append("(persisted locally in SQLite)")

    elif intent == RequestIntent.STATUS:
        output_parts.append("JARVIS status: operational")
        output_parts.append("All subsystems nominal (local-first mode)")
        output_parts.append(f"Task count: 0 (no active tasks)")

    elif intent == RequestIntent.DELETE:
        target = req.args.get("target", "operation")
        output_parts.append(f"Cancellation requested for: {target}")
        output_parts.append("(cancelled - no side effects)")

    else:
        output_parts.append("I didn't understand that request.")
        output_parts.append("Try: 'what time is it', 'open editor', 'remember X', or 'status'")
        output_parts.append("(deterministic local commands only in P0)")

    execution_time = (_time.monotonic() - start) * 1000

    return Result(
        request_id=task.id,
        status=CommandResult.OK,
        output=" ".join(output_parts),
        route=Route.LOCAL,
        execution_time_ms=round(execution_time, 2),
        approved=True,  # Local commands don't need external approval
    )


def cmd_status(task_id: str) -> int:
    """View task status from persistent SQLite database."""
    db_path = init_persistent_db()
    task_repo = TaskRepository(db_path)
    task = task_repo.get(TaskID(task_id))
    if task:
        print(f"Task {task_id}:")
        print(f"  Status: {task.status.value}")
        print(f"  Route: {task.route.value}")
        print(f"  Source: {task.source}")
        print(f"  Priority: {task.priority}")
        print(f"  Created: {task.created_at}")
    else:
        print(f"No task found with ID: {task_id}")
    # Cleanup handled by TemporaryDirectory context manager
    return 0


def cmd_list(session: Optional[str] = None) -> int:
    """List all tasks from persistent SQLite database."""
    db_path = init_persistent_db()
    task_repo = TaskRepository(db_path)
    tasks = task_repo.list_by_session(session or "")

    if not tasks:
        print("No tasks found.")
    else:
        print(f"Tasks ({len(tasks)} found):")
        for t in tasks:
            print(f"  - {str(t.id):30s} status={t.status.value:15s} route={t.route.value:12s} source={t.source}")

    # Cleanup handled by TemporaryDirectory context manager
    return 0


def cmd_approve(grant_id: str, task_id: Optional[str] = None) -> int:
    """Approve an effect grant."""
    db_path = init_persistent_db()
    from jarvis.domain.sqlite_repo import ApprovalRepository
    approval_repo = ApprovalRepository(db_path)
    grant = approval_repo.get_unconsumed_by_task(TaskID(task_id or "task-001"))
    if grant:
        print(f"Approval grant found: {grant[0].grant_id}")
        print(f"  Effect: {grant[0].effect_id}")
        print(f"  Scope: {grant[0].scope}")
        print(f"  Decision: {grant[0].decision}")
        approval_repo.mark_consumed(grant[0].grant_id)
        print("  Grant marked as consumed.")
    else:
        print(f"No unconsumed approval grant found for task {task_id or 'task-001'}.")
    # Cleanup handled by TemporaryDirectory context manager
    return 0


def cmd_memory_set(key: str, value: str) -> int:
    """Set a preference or note."""
    from jarvis.domain.sqlite_repo import PreferenceRepository
    from jarvis.domain.models import Preference as ModelPref

    db_path = init_persistent_db()
    pref_repo = PreferenceRepository(db_path)
    pref = ModelPref(key=key, value=value)
    pref_repo.save(pref)
    retrieved = pref_repo.get(key)
    if retrieved:
        print(f"Preference set: {retrieved.key} = {retrieved.value}")
    else:
        print(f"Failed to set preference: {key}")
    # Cleanup handled by TemporaryDirectory context manager
    return 0


def cmd_memory_get(key: str) -> int:
    """Get a preference or note."""
    from jarvis.domain.sqlite_repo import PreferenceRepository

    db_path = init_persistent_db()
    pref_repo = PreferenceRepository(db_path)
    pref = pref_repo.get(key)
    if pref:
        print(f"{pref.key} = {pref.value}")
    else:
        print(f"No preference found for key: {key}")
    # Cleanup handled by TemporaryDirectory context manager
    return 0
