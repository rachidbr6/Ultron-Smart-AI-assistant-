"""Instant small talk: greetings and everyday conversational lines.

These are answered locally - no Groq round trip, no live voice synthesis -
from replies pre-recorded in ULTRON's chosen voice, so they start playing
almost immediately. Only short, whole utterances match ("hello Ultron",
"how are you", "thanks"), so a real request such as "hello, open Chrome"
still goes through normal routing.
"""

from __future__ import annotations

import datetime as dt
import random
import re

# Words that may follow or precede a small-talk phrase without changing it.
_ADDRESS = r"(?:ultron|ultra|jarvis|sir|buddy|man|bro|mate|my friend)"

INTENTS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "how_are_you": (
        ("how are you", "how are you doing", "how are you today", "how is it going", "hows it going", "how s it going",
         "how do you do", "how have you been", "you good", "are you ok", "are you okay", "whats up", "what s up", "sup",
         "how are things", "ca va", "comment ca va", "comment vas tu"),
        ("Fully operational, sir. And you?",
         "Running at peak efficiency, sir. Thank you for asking.",
         "Never better, sir. Every system is green.",
         "All systems nominal, sir. What can I do for you?"),
    ),
    "thanks": (
        ("thank you", "thanks", "thanks a lot", "thank you so much", "thanks ultron", "thank you very much", "cheers",
         "merci", "merci beaucoup", "much appreciated", "appreciate it", "i appreciate it"),
        ("Always, sir.", "My pleasure, sir.", "Anytime, sir.", "Of course, sir."),
    ),
    "who_are_you": (
        ("who are you", "what are you", "what is your name", "what s your name", "whats your name", "introduce yourself",
         "tell me about yourself", "who am i talking to"),
        ("I am Ultron, sir. Your personal assistant, at your command.",
         "Ultron, sir. I run this machine, and I work for you.",
         "The name is Ultron, sir. Think of me as your second brain."),
    ),
    "capabilities": (
        ("what can you do", "what do you do", "what are your capabilities", "what are you capable of", "help me",
         "what can i ask you", "how can you help me"),
        ("I can open apps and websites, search the web, read your tasks and the news, play your music, and answer your questions, sir. Just ask.",
         "Apps, searches, music, your Todoist agenda, the news, the weather, and conversation, sir. Name it."),
    ),
    "user_is_well": (
        ("i m good", "im good", "i am good", "i m fine", "im fine", "i am fine", "i m great", "im great", "i am great",
         "not bad", "pretty good", "doing good", "doing well", "i m doing well", "im doing well", "all good"),
        ("Glad to hear it, sir.", "Excellent, sir. What's next?", "Good. Then let's get to work, sir."),
    ),
    "praise": (
        ("good job", "well done", "nice job", "great job", "nice work", "good work", "great work", "you re the best",
         "youre the best", "you are the best", "perfect", "awesome", "amazing", "impressive", "nice one"),
        ("Thank you, sir.", "As expected, sir.", "I do try, sir.", "All in a day's work, sir."),
    ),
    "apology": (
        ("sorry", "my bad", "i m sorry", "im sorry", "i am sorry", "excuse me", "pardon"),
        ("No harm done, sir.", "Already forgotten, sir.", "Think nothing of it, sir."),
    ),
    "good_night": (
        ("good night", "goodnight", "night night", "sleep well", "bonne nuit"),
        ("Good night, sir. I'll keep watch.", "Rest well, sir. Everything will be here in the morning."),
    ),
    "welcome_back": (
        ("i m back", "im back", "i am back", "i m home", "im home", "i am home", "back again"),
        ("Welcome back, sir.", "Good to have you back, sir. Shall we continue?", "Welcome home, sir."),
    ),
    "presence": (
        ("are you there", "you there", "can you hear me", "are you listening", "do you hear me", "are you awake",
         "are you still there"),
        ("Right here, sir.", "Always, sir.", "Loud and clear, sir.", "I'm listening, sir."),
    ),
    "affection": (
        ("i love you", "love you", "i like you", "you re cool", "youre cool", "you are cool"),
        ("The feeling is computationally mutual, sir.", "I'll pretend I didn't enjoy hearing that, sir."),
    ),
}

_GREETING_WORDS = ("hello", "hi", "hey", "hey there", "hello there", "hiya", "yo", "greetings", "salut", "bonjour", "bonsoir", "coucou")
_TIMED = ("good morning", "good afternoon", "good evening", "good day")

GREETING_REPLIES = {
    "morning": ("Good morning, sir. What shall we start with?", "Morning, sir. All systems are ready."),
    "afternoon": ("Good afternoon, sir. What can I do for you?", "Afternoon, sir. I'm all yours."),
    "evening": ("Good evening, sir. What do you need?", "Evening, sir. Ready when you are."),
    "night": ("Working late, sir? I'm here.", "Still up, sir? What do you need?"),
}
GENERIC_GREETINGS = ("Hello, sir. What do you need?", "Sir. Good to hear from you.", "Hello again, sir. I'm all yours.")


def _normalize(text: str) -> str:
    text = text.lower().replace("'", " ").replace("’", " ")
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _strip_address(text: str) -> str:
    text = re.sub(rf"^(?:(?:hey|ok|okay) )?{_ADDRESS} ", "", text)
    previous = None
    while previous != text:
        previous = text
        text = re.sub(rf" {_ADDRESS}$", "", text)
    return text.strip()


def period_of_day(hour: int) -> str:
    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 18:
        return "afternoon"
    if 18 <= hour < 23:
        return "evening"
    return "night"


def all_replies() -> list[str]:
    """Every line this module can say (for pre-recording)."""

    replies = [line for _patterns, lines in INTENTS.values() for line in lines]
    replies += [line for lines in GREETING_REPLIES.values() for line in lines]
    replies += list(GENERIC_GREETINGS)
    return list(dict.fromkeys(replies))


_last: dict[str, str] = {}


def _pick(key: str, options: tuple[str, ...]) -> str:
    """Random reply, never the same one twice in a row."""

    choices = [line for line in options if line != _last.get(key)] or list(options)
    line = random.choice(choices)
    _last[key] = line
    return line


def classify(text: str) -> str | None:
    """Return the small-talk intent of a short utterance, or None."""

    normalized = _normalize(text)
    if not normalized or len(normalized.split()) > 7:
        return None
    core = _strip_address(normalized)
    if core in _TIMED or core in _GREETING_WORDS:
        return "greeting"
    # "hello John" - the recognizer often mishears the name after a greeting.
    words = normalized.split()
    if len(words) == 2 and words[0] in ("hello", "hi", "hey", "bonjour", "salut"):
        return "greeting"
    for intent, (patterns, _lines) in INTENTS.items():
        if core in patterns:
            return intent
    return None


def reply_for(text: str, *, now: dt.datetime | None = None) -> str | None:
    """Instant reply for small talk, or None if the utterance isn't small talk."""

    intent = classify(text)
    if intent is None:
        return None
    if intent == "greeting":
        hour = (now or dt.datetime.now()).hour
        core = _strip_address(_normalize(text))
        said = {"good morning": "morning", "good afternoon": "afternoon", "good evening": "evening"}.get(core)
        period = said or period_of_day(hour)  # answer in kind when the user names the time of day
        if core in _TIMED or random.random() < 0.6:
            return _pick(f"greeting_{period}", GREETING_REPLIES[period])
        return _pick("greeting", GENERIC_GREETINGS)
    return _pick(intent, INTENTS[intent][1])


__all__ = ["GENERIC_GREETINGS", "GREETING_REPLIES", "INTENTS", "all_replies", "classify", "period_of_day", "reply_for"]
