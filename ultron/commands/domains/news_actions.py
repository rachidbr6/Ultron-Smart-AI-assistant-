"""Voice actions for live French and AI news headlines."""

from __future__ import annotations

import re

from ultron.integrations import news

NEWS_ACTIONS = {"news_france": "france", "news_ai": "ai"}
SPOKEN_HEADLINES = 5


def _translate_titles(titles: list[str], translate_text, logger) -> list[str] | None:
    """Translate headlines line by line; None if the count doesn't survive."""

    if translate_text is None:
        return None
    numbered = "\n".join(f"{index}. {title}" for index, title in enumerate(titles, start=1))
    try:
        translated = translate_text(numbered, target_language="English")
    except Exception:  # noqa: BLE001 - translation is best effort
        if logger is not None:
            logger.warning("Headline translation failed.", exc_info=True)
        return None
    if not translated:
        return None
    lines = [re.sub(r"^\s*\d+[.)]\s*", "", line).strip() for line in translated.splitlines() if line.strip()]
    return lines if len(lines) == len(titles) else None


def handle_news_action(action: str, params: dict, context: dict) -> bool | None:
    topic_key = NEWS_ACTIONS.get(action)
    if topic_key is None:
        return None

    speak = context["speak"]
    logger = context.get("logger")
    try:
        headlines, failed = news.fetch_topic(topic_key)
    except news.NewsError as exc:
        speak(f"{exc} Please check your internet connection, sir.")
        return False

    label = news.TOPICS[topic_key].label
    keyword = str(params.get("topic") or "").strip().lower() or None
    if keyword:
        matching = news.filter_by_keyword(headlines, keyword)
        if matching:
            headlines = matching
            label = f"{label} {keyword}"
        else:
            speak(f"Nothing specific about {keyword} in the latest coverage, sir. Here's the general {label} news instead.")

    picked = headlines[:SPOKEN_HEADLINES]
    titles = None
    if any(h.language != "en" for h in picked):
        titles = _translate_titles([h.title for h in picked], context.get("translate_text"), logger)
        if titles is None:
            speak("I'll read these in French, sir, translation isn't available right now.")
    speak(news.build_news_briefing(picked, titles, label=label, limit=SPOKEN_HEADLINES))
    if failed and logger is not None:
        logger.info("News sources unavailable this time: %s", ", ".join(failed))
    return True


__all__ = ["NEWS_ACTIONS", "handle_news_action"]
