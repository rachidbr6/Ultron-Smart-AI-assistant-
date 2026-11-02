"""Fast local command routing for common free-first assistant actions."""

from __future__ import annotations

import random
import re
import unicodedata
from typing import Any

from ultron.runtime.voice_personality import MAIL_INTROS, STARK_REACTIONS, WORLD_OPINION_LINES

ActionPayload = dict[str, Any]

# A few natural phrasing variants per action so fast, locally-routed commands
# (the common case, with no LLM in the loop) don't repeat the exact same
# sentence every single time.
_OPEN_APP_PHRASES = (
    "Opening {name}, sir.",
    "Launching {name} now, sir.",
    "Right away, sir — {name} is opening.",
    "{name}, coming up, sir.",
)
_OPEN_WEB_PHRASES = (
    "Opening {name}, sir.",
    "Taking you to {name}, sir.",
    "Pulling up {name} now, sir.",
)
_SEARCH_PHRASES = (
    "Searching Google for {name}, sir.",
    "Looking that up now, sir — {name}.",
    "On it, sir — searching for {name}.",
)
_SPOTIFY_PLAYLIST_PHRASES = (
    "Playing your playlist {name}, sir.",
    "Cueing up {name}, sir.",
    "Starting your {name} playlist now, sir.",
)
_SPOTIFY_SEARCH_PHRASES = (
    "Playing {name} on Spotify, sir.",
    "Queuing up {name} on Spotify, sir.",
    "{name} — playing now, sir.",
)


def _phrase(templates: tuple[str, ...], name: str) -> str:
    return random.choice(templates).format(name=name)

APP_ALIASES = {
    "chrome": "chrome",
    "google chrome": "chrome",
    "steam": "steam",
    "epic": "epic",
    "epic games": "epic",
    "spotify": "spotify",
    "vscode": "vscode",
    "visual studio code": "vscode",
    "vs code": "vscode",
    "notepad": "notepad",
    "calculator": "calculator",
    "explorer": "explorer",
    "task manager": "taskmgr",
    "discord": "discord",
    "whatsapp": "whatsapp",
    "word": "word",
    "excel": "excel",
    "powerpoint": "powerpoint",
    "paint": "paint",
    "cmd": "cmd",
}
SORTED_APP_ALIASES = tuple(sorted(APP_ALIASES, key=len, reverse=True))
APP_DISPLAY_NAMES = {
    "chrome": "Chrome",
    "steam": "Steam",
    "epic": "Epic Games",
    "spotify": "Spotify",
    "vscode": "VS Code",
    "notepad": "Notepad",
    "calculator": "Calculator",
    "explorer": "File Explorer",
    "taskmgr": "Task Manager",
    "discord": "Discord",
    "whatsapp": "WhatsApp",
    "word": "Word",
    "excel": "Excel",
    "powerpoint": "PowerPoint",
    "paint": "Paint",
    "cmd": "Command Prompt",
}

DIRECT_ACTION_PATTERNS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("ai tip", "a i tip", "give me a tip", "tip of the day", "astuce ia", "une astuce"), "ai_tip"),
    (("current time", "what time", "time now"), "get_time"),
    (("current date", "what date", "what day", "today date"), "get_date"),
    (("battery", "battery status"), "get_battery"),
    (
        ("weather", "what's the weather", "whats the weather", "weather today", "weather forecast", "how's the weather", "hows the weather"),
        "get_weather",
    ),
    (("ram", "memory usage", "memory status"), "get_ram"),
    (("cpu", "processor usage", "cpu usage"), "get_cpu"),
    (("screenshot", "screen shot", "take screenshot"), "screenshot"),
    (
        ("describe my screen", "what's on my screen", "whats on my screen", "look at my screen", "describe screen"),
        "describe_screen",
    ),
    (("read clipboard", "clipboard read"), "read_clipboard"),
    (("summarize clipboard", "clipboard summary"), "summarize_clipboard"),
    (("read notes", "list notes"), "read_notes"),
    (("memory stats", "memory status"), "memory_stats"),
    (("memory summary",), "memory_summary"),
    (("memory health",), "memory_health"),
    (("memory habits", "my habits", "command habits"), "memory_habits"),
    (("daily summary", "daily briefing"), "daily_summary"),
    (
        (
            "remaining tasks",
            "tasks left",
            "tasks remaining",
            "what tasks are left",
            "what's left to do",
            "what is left to do",
            "my missions",
            "missions left",
            "read my missions",
        ),
        "list_remaining_tasks",
    ),
    (("clean memory", "prune memory", "cleanup memory"), "prune_memory"),
    (
        ("lock my laptop", "lock my pc", "lock my computer", "lock the screen", "lock screen", "lock windows"),
        "lock_screen",
    ),
    (
        (
            "shutdown",
            "shut down",
            "turn off my laptop",
            "turn off my pc",
            "turn off my computer",
            "power off my laptop",
            "power off my pc",
        ),
        "shutdown",
    ),
    (
        ("restart my laptop", "restart my pc", "restart my computer", "restart windows", "reboot"),
        "restart",
    ),
    (
        ("sleep mode", "go to sleep", "put my laptop to sleep", "put the computer to sleep", "put my pc to sleep"),
        "sleep",
    ),
)

TRAILING_SEARCH_WORDS = (" search",)
WEBSITE_ALIASES = {
    "youtube": "https://www.youtube.com",
    "github": "https://github.com",
    "google": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "mail": "https://mail.google.com",
    "email": "https://mail.google.com",
    "my mail": "https://mail.google.com",
    "my email": "https://mail.google.com",
    "openai": "https://openai.com",
    "groq": "https://console.groq.com",
}
MAIL_TARGETS = {"gmail", "mail", "email", "my mail", "my email"}
WINDOW_ACTIONS = {
    "minimize all windows": "minimize_all",
    "minimize all": "minimize_all",
    "show desktop": "minimize_all",
    "maximize window": "maximize_window",
    "maximize current window": "maximize_window",
    "close window": "close_window",
    "close current window": "close_window",
}
KEY_ACTIONS = {
    "mute volume": "volumemute",
    "unmute volume": "volumemute",
    "volume up": "volumeup",
    "turn volume up": "volumeup",
    "increase volume": "volumeup",
    "volume down": "volumedown",
    "turn volume down": "volumedown",
    "decrease volume": "volumedown",
}
SPOTIFY_ACTIONS = {
    "play music": "spotify_play",
    "resume music": "spotify_play",
    "pause music": "spotify_pause",
    "stop music": "spotify_pause",
    "next track": "spotify_next",
    "next song": "spotify_next",
    "previous track": "spotify_prev",
    "previous song": "spotify_prev",
    "what is playing on spotify": "spotify_current",
    "current spotify song": "spotify_current",
}


def normalize_command(command: str) -> str:
    """Return a lowercase ASCII command string suitable for matching."""

    lowered = (command or "").strip().lower()
    decomposed = unicodedata.normalize("NFKD", lowered)
    ascii_text = "".join(char for char in decomposed if not unicodedata.combining(char))
    ascii_text = re.sub(r"['`]", " ", ascii_text)
    ascii_text = re.sub(r"[^a-z0-9:/?&.=+\- ]+", " ", ascii_text)
    return re.sub(r"\s+", " ", ascii_text).strip()


def _payload(action: str, params: dict[str, Any] | None = None, response: str = "") -> ActionPayload:
    return {"action": action, "params": params or {}, "response": response}


def _match_direct_action(normalized: str) -> ActionPayload | None:
    for patterns, action in DIRECT_ACTION_PATTERNS:
        if any(pattern in normalized for pattern in patterns):
            return _payload(action)
    return None


def _match_open_app(normalized: str) -> ActionPayload | None:
    for alias in SORTED_APP_ALIASES:
        app = APP_ALIASES[alias]
        if normalized in {f"{alias} open", f"open {alias}", f"launch {alias}"}:
            display_name = APP_DISPLAY_NAMES.get(app, app.capitalize())
            return _payload("open_app", {"app": app}, _phrase(_OPEN_APP_PHRASES, display_name))
    return None


def _normalize_url(value: str) -> str:
    value = value.strip()
    if value.startswith(("http://", "https://")):
        return value
    return f"https://{value}"


def _match_open_web(normalized: str) -> ActionPayload | None:
    prefixes = ("open ", "go to ", "check ")
    for prefix in prefixes:
        if not normalized.startswith(prefix):
            continue
        target = normalized[len(prefix) :].strip()
        if target in WEBSITE_ALIASES:
            response = random.choice(MAIL_INTROS) if target in MAIL_TARGETS else _phrase(_OPEN_WEB_PHRASES, target)
            return _payload("open_web", {"url": WEBSITE_ALIASES[target]}, response)
        if "." in target and " " not in target:
            return _payload("open_web", {"url": _normalize_url(target)}, _phrase(_OPEN_WEB_PHRASES, target))
    return None


def _strip_trailing_search_word(query: str) -> str:
    for suffix in TRAILING_SEARCH_WORDS:
        if query.endswith(suffix):
            return query[: -len(suffix)].strip()
    return query.strip()


def _match_google_search(normalized: str) -> ActionPayload | None:
    prefixes = ("google ", "search google for ", "google search ", "search for ", "look up ", "find ")
    for prefix in prefixes:
        if normalized.startswith(prefix):
            query = _strip_trailing_search_word(normalized[len(prefix) :])
            if query:
                return _payload("search_google", {"query": query}, _phrase(_SEARCH_PHRASES, query))
    return None


def _match_control_action(normalized: str) -> ActionPayload | None:
    if normalized in WINDOW_ACTIONS:
        return _payload(WINDOW_ACTIONS[normalized])
    if normalized in KEY_ACTIONS:
        return _payload("press_key", {"key": KEY_ACTIONS[normalized]})
    return None


PLAYLIST_PREFIXES = ("play the playlist ", "play my playlist ", "play playlist ")
_PLAY_VERB = r"(?:play|put on|start|shuffle|lance|joue|mets)(?: me)?"
_PLAYLIST_PATTERNS = (
    # "play my playlist gym", "play playlist lana del rey on spotify"
    re.compile(rf"^{_PLAY_VERB} (?:my |the |ma |la )?playlist (?P<query>.+?)(?: on spotify| sur spotify)?$"),
    # "play my gym playlist", "put on the wild playlist on spotify"
    re.compile(rf"^{_PLAY_VERB} (?:my |the |ma |la )?(?P<query>.+?) playlist(?: on spotify| sur spotify)?$"),
)
_LIKED_PATTERN = re.compile(
    rf"^{_PLAY_VERB} (?:my )?(?:liked songs|liked music|likes|favorite songs|favourite songs|saved songs)(?: on spotify)?$"
)


def _match_spotify_action(normalized: str) -> ActionPayload | None:
    if normalized in SPOTIFY_ACTIONS:
        return _payload(SPOTIFY_ACTIONS[normalized])
    if _LIKED_PATTERN.match(normalized):
        return _payload("spotify_play_playlist", {"query": "liked songs"})
    for pattern in _PLAYLIST_PATTERNS:
        match = pattern.match(normalized)
        if match and match.group("query").strip() not in {"", "the", "my", "a", "this", "that", "some", "any"}:
            # The confirmation is spoken after the playlist is found, with its real name.
            return _payload("spotify_play_playlist", {"query": match.group("query").strip()})
    if normalized.startswith("play ") and normalized.endswith(" on spotify"):
        query = normalized.removeprefix("play ").removesuffix(" on spotify").strip()
        if query:
            return _payload("spotify_search", {"query": query}, _phrase(_SPOTIFY_SEARCH_PHRASES, query))
    return None


STARK_TRIGGERS = ("tony stark", "stark", "iron man")
WORLD_TRIGGERS = (
    "the world",
    "about the world",
    "think of the world",
    "think about the world",
    "feel about the world",
    "opinion on the world",
    "opinion of the world",
)


def _match_stark_reaction(normalized: str) -> ActionPayload | None:
    if any(trigger in normalized for trigger in STARK_TRIGGERS):
        return _payload("talk", {}, random.choice(STARK_REACTIONS))
    return None


def _match_world_opinion(normalized: str) -> ActionPayload | None:
    if any(trigger in normalized for trigger in WORLD_TRIGGERS):
        return _payload("talk", {}, random.choice(WORLD_OPINION_LINES))
    return None


def _match_small_talk(normalized: str) -> ActionPayload | None:
    from ultron.commands.small_talk import reply_for

    reply = reply_for(normalized)
    return _payload("talk", {}, reply) if reply else None


def _match_note_write(normalized: str) -> ActionPayload | None:
    prefixes = ("remember ", "add note ", "note ")
    for prefix in prefixes:
        if normalized.startswith(prefix):
            text = normalized[len(prefix) :].strip()
            if text:
                return _payload("add_note", {"text": text})
    return None


TODOIST_LIST_PHRASES = (
    "todoist",
    "to do list",
    "todo list",
    "my tasks",
    "tasks for today",
    "tasks today",
    "todays tasks",
    "today s tasks",
    "what do i have to do",
    "what s on my agenda",
    "whats on my agenda",
    "my agenda",
    "overdue tasks",
    "what s due today",
    "whats due today",
)
TODOIST_ADD_PREFIXES = ("add a task ", "add task ", "new task ", "create a task ", "create task ")
TODOIST_ADD_SUFFIX = re.compile(r"^add (?P<body>.+?) to (?:my )?(?:todoist|to do list|todo list|task list|tasks)$")
TODOIST_COMPLETE_PREFIXES = ("complete task ", "complete the task ", "finish task ", "check off ", "tick off ")
TODOIST_COMPLETE_PATTERN = re.compile(r"^mark (?:the task )?(?P<body>.+?) (?:as )?(?:done|complete|completed|finished)$")
MISSIONS_PHRASES = next(patterns for patterns, action in DIRECT_ACTION_PATTERNS if action == "list_remaining_tasks")


def _todoist_add_payload(body: str) -> ActionPayload | None:
    from ultron.integrations.todoist import split_due_phrase

    body = body.strip()
    if body.startswith("to "):
        body = body[3:]
    if not body:
        return None
    content, due = split_due_phrase(body)
    params = {"content": content}
    if due:
        params["due"] = due
    return _payload("todoist_add_task", params)


def _match_todoist(normalized: str) -> ActionPayload | None:
    if normalized.startswith(("open ", "go to ")):
        return None
    for prefix in TODOIST_ADD_PREFIXES:
        if normalized.startswith(prefix):
            return _todoist_add_payload(normalized[len(prefix) :])
    match = TODOIST_ADD_SUFFIX.match(normalized)
    if match:
        return _todoist_add_payload(match.group("body"))
    for prefix in TODOIST_COMPLETE_PREFIXES:
        if normalized.startswith(prefix):
            query = normalized[len(prefix) :].strip()
            return _payload("todoist_complete_task", {"query": query}) if query else None
    match = TODOIST_COMPLETE_PATTERN.match(normalized)
    if match:
        return _payload("todoist_complete_task", {"query": match.group("body").strip()})
    if any(phrase in normalized for phrase in TODOIST_LIST_PHRASES):
        return _payload("todoist_list_tasks")
    if any(phrase in normalized for phrase in MISSIONS_PHRASES) and _prefer_todoist_for_missions():
        return _payload("todoist_list_tasks")
    return None


def _prefer_todoist_for_missions() -> bool:
    """Route "what tasks are left" to Todoist when it's connected and no Missions.docx exists."""

    from ultron.commands.domains.missions_actions import missions_file_path
    from ultron.integrations.todoist import todoist_configured

    try:
        return todoist_configured() and not missions_file_path().exists()
    except OSError:
        return False


_AI_WORDS = re.compile(r"\b(ai|a i|artificial intelligence|llms?|chatgpt|openai|anthropic|claude|gemini|ai agents?)\b")
_NEWS_WORDS = re.compile(r"\b(news|new|headlines?|updates?|latest|happening|going on|actualites?|infos?|nouvelles|nouveautes)\b")
_FRANCE_WORDS = re.compile(r"\b(france|french|francais|francaise|paris)\b")
_FRENCH_NEWS_PHRASES = (
    "the news",
    "latest news",
    "news today",
    "today s news",
    "todays news",
    "any news",
    "what s the news",
    "whats the news",
    "les actualites",
    "les infos",
    "quoi de neuf",
)


def _match_news(normalized: str) -> ActionPayload | None:
    if normalized.startswith(("open ", "go to ", "search ", "google ")):
        return None
    if not _NEWS_WORDS.search(normalized):
        return None
    if _AI_WORDS.search(normalized):
        params = {"topic": "agents"} if re.search(r"\bagents?\b", normalized) else {}
        return _payload("news_ai", params)
    if _FRANCE_WORDS.search(normalized) or any(phrase in normalized for phrase in _FRENCH_NEWS_PHRASES):
        return _payload("news_france")
    return None


def route_local_intent(command: str) -> ActionPayload | None:
    """Return an action payload for common commands that do not need an LLM."""

    normalized = normalize_command(command)
    if not normalized:
        return None

    for matcher in (
        _match_small_talk,
        _match_note_write,
        _match_todoist,
        _match_news,
        _match_open_app,
        _match_open_web,
        _match_google_search,
        _match_control_action,
        _match_spotify_action,
        _match_stark_reaction,
        _match_world_opinion,
        _match_direct_action,
    ):
        action = matcher(normalized)
        if action is not None:
            return action
    return None


__all__ = ["normalize_command", "route_local_intent"]
