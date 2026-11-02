"""Todoist integration - lets ULTRON read, add and complete your tasks.

Uses Todoist's unified API v1 Sync endpoint with a personal API token
(Todoist -> Settings -> Integrations -> Developer -> API token), stored in
``.env`` as ``TODOIST_API_TOKEN``. The token never leaves this machine except
in the Authorization header sent to api.todoist.com.
"""

from __future__ import annotations

import datetime as dt
import difflib
import json
import os
import re
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import requests

try:
    from dotenv import load_dotenv, set_key
except ImportError:  # pragma: no cover - python-dotenv is a hard dependency
    load_dotenv = None
    set_key = None

SYNC_URL = "https://api.todoist.com/api/v1/sync"
TOKEN_ENV = "TODOIST_API_TOKEN"
CACHE_TTL_SECONDS = 90.0
REQUEST_TIMEOUT = 10.0
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class TodoistError(Exception):
    """A user-presentable Todoist failure."""


@dataclass(frozen=True)
class TodoistTask:
    id: str
    content: str
    priority: int = 1  # API scale: 4 = most urgent (shown as "P1" in the app)
    due_date: str | None = None  # YYYY-MM-DD
    due_time: str | None = None  # HH:MM when the task has a time
    due_string: str = ""
    is_recurring: bool = False
    project: str = ""
    description: str = ""

    def is_overdue(self, today: dt.date) -> bool:
        return bool(self.due_date) and self.due_date < today.isoformat()

    def is_due_today(self, today: dt.date) -> bool:
        return self.due_date == today.isoformat()

    @property
    def display_priority(self) -> int:
        """Priority as the Todoist app shows it: 1 (urgent) .. 4 (none)."""

        return 5 - max(1, min(4, int(self.priority or 1)))


# ---------------------------------------------------------------- config ---


def _env_file() -> Path:
    return PROJECT_ROOT / ".env"


def todoist_token(env=None) -> str:
    if env is None:
        if load_dotenv is not None:
            load_dotenv(_env_file(), override=False)
        env = os.environ
    return str(env.get(TOKEN_ENV, "") or "").strip()


def todoist_configured(env=None) -> bool:
    return bool(todoist_token(env))


def save_todoist_token(token: str, env_file: Path | None = None) -> None:
    """Persist the token to .env (gitignored) and activate it for this run."""

    token = token.strip()
    if not re.fullmatch(r"[A-Za-z0-9]{20,64}", token):
        raise TodoistError("That doesn't look like a Todoist API token (expected 40 letters and digits).")
    target = env_file or _env_file()
    target.touch(exist_ok=True)
    if set_key is not None:
        set_key(str(target), TOKEN_ENV, token, quote_mode="never")
    else:  # pragma: no cover
        with target.open("a", encoding="utf-8") as handle:
            handle.write(f"\n{TOKEN_ENV}={token}\n")
    os.environ[TOKEN_ENV] = token
    invalidate_cache()


# ---------------------------------------------------------------- parsing ---


def parse_task(item: dict, project_names: dict[str, str] | None = None) -> TodoistTask | None:
    """Convert a Sync API item into a TodoistTask, skipping finished/deleted ones."""

    if not isinstance(item, dict) or item.get("checked") or item.get("is_deleted") or item.get("completed_at"):
        return None
    content = str(item.get("content") or "").strip()
    if not content:
        return None
    due = item.get("due") or {}
    raw_date = str(due.get("date") or due.get("datetime") or "")
    due_date = raw_date[:10] if re.match(r"\d{4}-\d{2}-\d{2}", raw_date) else None
    due_time = raw_date[11:16] if len(raw_date) >= 16 and raw_date[10] == "T" else None
    project_id = str(item.get("project_id") or "")
    try:
        priority = int(item.get("priority") or 1)
    except (TypeError, ValueError):
        priority = 1
    return TodoistTask(
        id=str(item.get("id") or item.get("v2_id") or ""),
        content=_strip_markdown(content),
        priority=priority,
        due_date=due_date,
        due_time=due_time,
        due_string=str(due.get("string") or ""),
        is_recurring=bool(due.get("is_recurring")),
        project=(project_names or {}).get(project_id, ""),
        description=str(item.get("description") or ""),
    )


def _strip_markdown(text: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)  # [label](url) -> label
    return re.sub(r"[*_`]{1,3}", "", text).strip()


def sort_tasks(tasks: list[TodoistTask], today: dt.date) -> list[TodoistTask]:
    """Overdue first, then today, then upcoming, then undated; urgent first within each."""

    def key(task: TodoistTask):
        if task.is_overdue(today):
            bucket = 0
        elif task.is_due_today(today):
            bucket = 1
        elif task.due_date:
            bucket = 2
        else:
            bucket = 3
        return (bucket, task.due_date or "9999", -task.priority, task.due_time or "99:99", task.content.lower())

    return sorted(tasks, key=key)


def tasks_for_today(tasks: list[TodoistTask], today: dt.date) -> list[TodoistTask]:
    return [task for task in sort_tasks(tasks, today) if task.is_overdue(today) or task.is_due_today(today)]


_DUE_PATTERN = re.compile(
    r"\s+(?P<due>(?:(?:due|by|on|for)\s+)?"
    r"(?:today|tonight|tomorrow|this weekend|next week|next month|this evening|this afternoon|this morning|"
    r"(?:next\s+)?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)|every\s+\w+(?:\s+\w+)?|in\s+\d+\s+(?:days?|weeks?|hours?))"
    r"(?:\s+at\s+\d{1,2}(?::\d{2})?\s*(?:am|pm)?)?"
    r"|at\s+\d{1,2}(?::\d{2})?\s*(?:am|pm)?)$",
    re.IGNORECASE,
)


def split_due_phrase(text: str) -> tuple[str, str | None]:
    """Split "call mom tomorrow at 5pm" into ("call mom", "tomorrow at 5pm")."""

    text = text.strip().rstrip(".")
    match = _DUE_PATTERN.search(text)
    if not match:
        return text, None
    due = re.sub(r"^(?:due|by|on|for)\s+", "", match.group("due").strip(), flags=re.IGNORECASE)
    content = text[: match.start()].strip()
    if not content:
        return text, None
    return content, due


def find_task(tasks: list[TodoistTask], query: str) -> TodoistTask | None:
    """Best fuzzy match for a spoken task name."""

    query = re.sub(r"\s+", " ", query.lower()).strip()
    if not query or not tasks:
        return None
    for task in tasks:
        if task.content.lower() == query:
            return task
    contains = [task for task in tasks if query in task.content.lower() or task.content.lower() in query]
    if contains:
        return min(contains, key=lambda task: abs(len(task.content) - len(query)))
    scored = [(difflib.SequenceMatcher(None, query, task.content.lower()).ratio(), task) for task in tasks]
    score, task = max(scored, key=lambda pair: pair[0])
    return task if score >= 0.55 else None


def _spoken_time(value: str | None) -> str:
    if not value:
        return ""
    hour, minute = (int(part) for part in value.split(":"))
    suffix = "a.m." if hour < 12 else "p.m."
    hour12 = hour % 12 or 12
    return f" at {hour12}" + (f":{minute:02d}" if minute else "") + f" {suffix}"


def build_spoken_summary(tasks: list[TodoistTask], today: dt.date, limit: int = 5) -> str:
    """Natural-language agenda for text-to-speech."""

    agenda = tasks_for_today(tasks, today)
    if not agenda:
        upcoming = [task for task in sort_tasks(tasks, today) if task.due_date]
        if upcoming:
            nxt = upcoming[0]
            return f"Your schedule is clear today, sir. Next up is {nxt.content}, due {nxt.due_string or nxt.due_date}."
        return "You have nothing due today, sir. Your Todoist is clear."
    overdue = sum(1 for task in agenda if task.is_overdue(today))
    due_today = len(agenda) - overdue
    parts = []
    if due_today:
        parts.append(f"{due_today} task{'s' if due_today != 1 else ''} due today")
    if overdue:
        parts.append(f"{overdue} overdue")
    headline = f"You have {' and '.join(parts)}, sir."
    items = []
    for task in agenda[:limit]:
        label = task.content
        if task.is_overdue(today):
            label += ", overdue"
        elif task.due_time:
            label += _spoken_time(task.due_time)
        if task.priority == 4:
            label += ", marked urgent"
        items.append(label)
    listing = "; ".join(items)
    more = len(agenda) - limit
    tail = f". Plus {more} more." if more > 0 else "."
    return f"{headline} {listing}{tail}"


# ----------------------------------------------------------------- client ---


class TodoistClient:
    def __init__(self, token: str, *, session: requests.Session | None = None, timeout: float = REQUEST_TIMEOUT):
        if not token:
            raise TodoistError("Todoist is not connected. Add TODOIST_API_TOKEN to your .env file.")
        self._token = token
        self._session = session or requests.Session()
        self._timeout = timeout

    def _post(self, data: dict) -> dict:
        try:
            response = self._session.post(
                SYNC_URL,
                headers={"Authorization": f"Bearer {self._token}"},
                data=data,
                timeout=self._timeout,
            )
        except requests.RequestException as exc:
            raise TodoistError("I couldn't reach Todoist. Check your internet connection.") from exc
        if response.status_code in (401, 403):
            raise TodoistError("Todoist rejected the API token. Please reconnect Todoist with a fresh token.")
        if response.status_code >= 400:
            raise TodoistError(f"Todoist returned an error (HTTP {response.status_code}).")
        try:
            return response.json()
        except ValueError as exc:
            raise TodoistError("Todoist sent an unreadable response.") from exc

    def fetch_active_tasks(self) -> list[TodoistTask]:
        payload = self._post({"sync_token": "*", "resource_types": json.dumps(["items", "projects"])})
        projects = {str(p.get("id")): str(p.get("name") or "") for p in payload.get("projects", []) if isinstance(p, dict)}
        tasks = [parse_task(item, projects) for item in payload.get("items", [])]
        return [task for task in tasks if task is not None]

    def _command(self, command_type: str, args: dict) -> dict:
        command_uuid = str(uuid.uuid4())
        temp_id = str(uuid.uuid4())
        command = {"type": command_type, "uuid": command_uuid, "args": args}
        if command_type == "item_add":
            command["temp_id"] = temp_id
        payload = self._post({"commands": json.dumps([command])})
        status = (payload.get("sync_status") or {}).get(command_uuid)
        if status != "ok":
            detail = status.get("error") if isinstance(status, dict) else status
            raise TodoistError(f"Todoist refused the change: {detail or 'unknown error'}.")
        invalidate_cache()
        return {"temp_id": temp_id, "id": (payload.get("temp_id_mapping") or {}).get(temp_id)}

    def add_task(self, content: str, *, due_string: str | None = None, priority: int | None = None) -> str | None:
        args: dict = {"content": content.strip()}
        if due_string:
            args["due"] = {"string": due_string, "lang": "en"}
        if priority:
            args["priority"] = max(1, min(4, int(priority)))
        return self._command("item_add", args)["id"]

    def close_task(self, task_id: str) -> None:
        self._command("item_close", {"id": task_id})


# ------------------------------------------------------------ shared cache ---

_cache_lock = threading.Lock()
_cache: dict = {"tasks": None, "at": 0.0}
_listeners: list[Callable[[], None]] = []


def invalidate_cache() -> None:
    with _cache_lock:
        _cache["tasks"] = None
        _cache["at"] = 0.0


def add_change_listener(callback: Callable[[], None]) -> None:
    """Register a callback fired after ULTRON changes Todoist (add/complete)."""

    _listeners.append(callback)


def _notify_listeners() -> None:
    for callback in list(_listeners):
        try:
            callback()
        except Exception:  # noqa: BLE001 - a broken listener must not break the command
            pass


def get_client() -> TodoistClient:
    return TodoistClient(todoist_token())


def get_tasks(*, force: bool = False) -> list[TodoistTask]:
    with _cache_lock:
        if not force and _cache["tasks"] is not None and time.time() - _cache["at"] < CACHE_TTL_SECONDS:
            return list(_cache["tasks"])
    tasks = get_client().fetch_active_tasks()
    with _cache_lock:
        _cache["tasks"] = tasks
        _cache["at"] = time.time()
    return list(tasks)


def add_task(content: str, *, due_string: str | None = None, priority: int | None = None) -> str | None:
    task_id = get_client().add_task(content, due_string=due_string, priority=priority)
    _notify_listeners()
    return task_id


def complete_task(task_id: str) -> None:
    get_client().close_task(task_id)
    _notify_listeners()


__all__ = [
    "TOKEN_ENV",
    "TodoistClient",
    "TodoistError",
    "TodoistTask",
    "add_change_listener",
    "add_task",
    "build_spoken_summary",
    "complete_task",
    "find_task",
    "get_tasks",
    "invalidate_cache",
    "parse_task",
    "save_todoist_token",
    "sort_tasks",
    "split_due_phrase",
    "tasks_for_today",
    "todoist_configured",
    "todoist_token",
]
