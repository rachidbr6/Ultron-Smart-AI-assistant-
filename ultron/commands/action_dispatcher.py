"""Route parsed actions into domain-specific handlers."""

from __future__ import annotations

import os
import threading
import time
from typing import Any

from ultron.commands.action_schema import validate_action_payload
from ultron.commands.domains.media_actions import handle_media_action
from ultron.commands.domains.memory_actions import handle_memory_action
from ultron.commands.domains.missions_actions import handle_missions_action
from ultron.commands.domains.news_actions import handle_news_action
from ultron.commands.domains.runtime_actions import handle_runtime_action
from ultron.commands.domains.tip_actions import handle_tip_action
from ultron.commands.domains.todoist_actions import handle_todoist_action

DomainContext = dict[str, Any]

DOMAIN_HANDLERS = (
    handle_runtime_action,
    handle_media_action,
    handle_memory_action,
    handle_missions_action,
    handle_todoist_action,
    handle_news_action,
    handle_tip_action,
)


# Actions that *do* something visible: start them at once and let ULTRON
# talk at the same time, instead of waiting for the spoken reply to be
# generated and read first (that wait was 5-11 s per command).
IMMEDIATE_ACTIONS = frozenset(
    {
        "open_app", "open_web", "search_google", "minimize_all", "maximize_window",
        "spotify_play", "spotify_pause", "spotify_next", "spotify_prev", "spotify_volume",
        "spotify_search", "spotify_play_playlist", "spotify_play_track",
    }
)


def _speak_in_background(speak, text: str) -> threading.Thread:
    worker = threading.Thread(target=speak, args=(text,), name="ultron-reply", daemon=True)
    worker.start()
    return worker


def action_sequence_delay() -> float:
    """Return the delay between multi-action steps."""

    try:
        return max(0.0, float(os.getenv("JARVIS_ACTION_SEQUENCE_DELAY", "0.1")))
    except ValueError:
        return 0.1


def execute_single_action(action: str, params: dict, context: DomainContext) -> bool:
    """Execute one action by delegating to the domain handlers."""

    for handler in DOMAIN_HANDLERS:
        result = handler(action, params, context)
        if result is not None:
            return bool(result)

    logger = context.get("logger")
    if logger is not None:
        logger.warning("Unhandled action: %s", action)
    return True


def execute_action(action: dict, context: DomainContext) -> bool:
    """Execute a single or multi-action payload."""

    speak = context["speak"]
    validation = validate_action_payload(action)
    if not validation.valid:
        logger = context.get("logger")
        if logger is not None:
            logger.warning("Invalid action payload: %s", validation.reason)
        speak(f"Invalid action payload, sir. Reason: {validation.reason}.")
        return False

    if "actions" in action:
        response = action.get("response", "")
        talking = None
        if response:
            if all(isinstance(a, dict) and a.get("action") in IMMEDIATE_ACTIONS for a in action["actions"]):
                talking = _speak_in_background(speak, response)
            else:
                speak(response)
        try:
            return _run_sequence(action, speak, context)
        finally:
            if talking is not None:
                talking.join(timeout=90)

    response = action.get("response", "")
    name = action.get("action", "talk")
    if response and name in IMMEDIATE_ACTIONS:
        talking = _speak_in_background(speak, response)
        try:
            return execute_single_action(name, action.get("params", {}), context)
        finally:
            talking.join(timeout=90)
    if response:
        speak(response)
    return execute_single_action(name, action.get("params", {}), context)


def _run_sequence(action: dict, speak, context: DomainContext) -> bool:
    for sub_action in action["actions"]:
        if not isinstance(sub_action, dict) or not sub_action.get("action"):
            logger = context.get("logger")
            if logger is not None:
                logger.warning("Malformed sub-action payload: %s", sub_action)
            speak("I skipped a malformed action, sir. Reason: it did not include an action name.")
            return False
        result = execute_single_action(
            sub_action["action"],
            sub_action.get("params", {}),
            context,
        )
        if result is False:
            return False
        delay = action_sequence_delay()
        if delay:
            time.sleep(delay)
    return True
