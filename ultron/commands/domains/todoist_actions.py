"""Voice actions for the Todoist integration."""

from __future__ import annotations

import datetime as dt

from ultron.integrations import todoist

TODOIST_ACTIONS = {"todoist_list_tasks", "todoist_add_task", "todoist_complete_task"}

NOT_CONNECTED_MESSAGE = (
    "Todoist isn't connected yet, sir. Click Connect Todoist on the dashboard, "
    "or add TODOIST_API_TOKEN to your .env file."
)


def handle_todoist_action(action: str, params: dict, context: dict) -> bool | None:
    if action not in TODOIST_ACTIONS:
        return None

    speak = context["speak"]
    logger = context.get("logger")
    if not todoist.todoist_configured():
        speak(NOT_CONNECTED_MESSAGE)
        return False

    try:
        if action == "todoist_list_tasks":
            tasks = todoist.get_tasks(force=True)
            speak(todoist.build_spoken_summary(tasks, dt.date.today()))
            return True

        if action == "todoist_add_task":
            content = str(params.get("content") or "").strip()
            due = str(params.get("due") or "").strip() or None
            if not content:
                speak("What should the task say, sir?")
                return False
            todoist.add_task(content, due_string=due)
            speak(f"Added {content} to your Todoist" + (f", due {due}." if due else "."))
            return True

        query = str(params.get("query") or "").strip()
        if not query:
            speak("Which task should I mark as done, sir?")
            return False
        task = todoist.find_task(todoist.get_tasks(force=True), query)
        if task is None:
            speak(f"I couldn't find a task matching {query}, sir.")
            return False
        todoist.complete_task(task.id)
        speak(f"Done. I've checked off {task.content}.")
        return True
    except todoist.TodoistError as exc:
        if logger is not None:
            logger.warning("Todoist action %s failed: %s", action, exc)
        speak(str(exc))
        return False


__all__ = ["TODOIST_ACTIONS", "handle_todoist_action"]
