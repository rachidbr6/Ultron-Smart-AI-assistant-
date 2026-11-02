"""Live headlines from established newsrooms via their official RSS feeds.

Only the publishers' own feeds are used - no aggregators, no AI-written
summaries - so what ULTRON reads out is exactly what the newsroom published:

* France: franceinfo (France Televisions / Radio France public service) and
  Le Monde (newspaper of record).
* AI: MIT Technology Review, The Verge and TechCrunch AI coverage.

Feeds are fetched in parallel, merged, de-duplicated, sorted newest first and
cached for a few minutes. If one outlet is down the others still answer.
"""

from __future__ import annotations

import datetime as dt
import difflib
import email.utils
import html
import re
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import requests

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) OpenJarvis-Ultron/1.0 (+RSS reader)"
REQUEST_TIMEOUT = 10.0
MAX_FEED_BYTES = 5_000_000
CACHE_TTL_SECONDS = 10 * 60
ATOM = "{http://www.w3.org/2005/Atom}"


@dataclass(frozen=True)
class NewsSource:
    name: str
    url: str
    language: str


@dataclass(frozen=True)
class NewsTopic:
    key: str
    label: str
    sources: tuple[NewsSource, ...]
    max_age_hours: int


TOPICS: dict[str, NewsTopic] = {
    "france": NewsTopic(
        key="france",
        label="France",
        sources=(
            NewsSource("franceinfo", "https://www.francetvinfo.fr/titres.rss", "fr"),
            NewsSource("Le Monde", "https://www.lemonde.fr/rss/une.xml", "fr"),
        ),
        max_age_hours=36,
    ),
    "ai": NewsTopic(
        key="ai",
        label="AI",
        sources=(
            NewsSource("MIT Technology Review", "https://www.technologyreview.com/topic/artificial-intelligence/feed", "en"),
            NewsSource("The Verge", "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml", "en"),
            NewsSource("TechCrunch", "https://techcrunch.com/category/artificial-intelligence/feed/", "en"),
        ),
        max_age_hours=24 * 7,
    ),
}


class NewsError(Exception):
    """No headline could be fetched from any source of a topic."""


@dataclass(frozen=True)
class Headline:
    title: str
    link: str
    source: str
    published: dt.datetime | None
    summary: str = ""
    language: str = "en"

    def age_label(self, now: dt.datetime | None = None) -> str:
        if self.published is None:
            return ""
        now = now or dt.datetime.now(dt.UTC)
        minutes = max(0, int((now - self.published).total_seconds() // 60))
        if minutes < 60:
            return f"{minutes} min ago"
        if minutes < 24 * 60:
            return f"{minutes // 60} h ago"
        return f"{minutes // (24 * 60)} d ago"


# ---------------------------------------------------------------- parsing ---

_TAG_RE = re.compile(r"<[^>]+>")


def _clean(text: str | None) -> str:
    text = html.unescape(html.unescape(text or ""))
    text = _TAG_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def _parse_date(value: str | None) -> dt.datetime | None:
    value = (value or "").strip()
    if not value:
        return None
    try:
        parsed = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError):
        try:
            parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.UTC)
    return parsed.astimezone(dt.UTC)


def _child_text(element, *names: str) -> str:
    for name in names:
        for candidate in (name, ATOM + name):
            child = element.find(candidate)
            if child is not None and (child.text or "").strip():
                return child.text
    return ""


def _atom_link(entry) -> str:
    for link in entry.findall(ATOM + "link"):
        if link.get("rel", "alternate") == "alternate" and link.get("href"):
            return link.get("href")
    return ""


def parse_feed(content: bytes, source: NewsSource) -> list[Headline]:
    """Parse RSS 2.0 or Atom bytes into headlines (http(s) links only)."""

    root = ET.fromstring(content)
    entries = root.findall(".//item") or root.findall(f".//{ATOM}entry")
    headlines = []
    for entry in entries:
        title = _clean(_child_text(entry, "title"))
        link = (_child_text(entry, "link") or _atom_link(entry)).strip()
        if not title or not link.startswith(("https://", "http://")):
            continue
        headlines.append(
            Headline(
                title=title,
                link=link,
                source=source.name,
                published=_parse_date(_child_text(entry, "pubDate", "published", "updated")),
                summary=_clean(_child_text(entry, "description", "summary", "content"))[:400],
                language=source.language,
            )
        )
    return headlines


def merge_headlines(groups: list[list[Headline]], *, max_age_hours: int, now: dt.datetime | None = None) -> list[Headline]:
    """Newest first, stale and duplicate stories removed."""

    now = now or dt.datetime.now(dt.UTC)
    cutoff = now - dt.timedelta(hours=max_age_hours)
    pool = [h for group in groups for h in group if h.published is None or h.published >= cutoff]
    pool.sort(key=lambda h: h.published or dt.datetime.min.replace(tzinfo=dt.UTC), reverse=True)
    merged: list[Headline] = []
    for headline in pool:
        key = headline.title.lower()
        if any(difflib.SequenceMatcher(None, key, kept.title.lower()).ratio() > 0.82 for kept in merged):
            continue
        merged.append(headline)
    return merged


def filter_by_keyword(headlines: list[Headline], keyword: str | None) -> list[Headline]:
    if not keyword:
        return headlines
    pattern = re.compile(rf"\b{re.escape(keyword.rstrip('s'))}", re.IGNORECASE)
    in_title = [h for h in headlines if pattern.search(h.title)]
    # Stories that only mention the keyword in passing go last, and only
    # when there aren't enough headline-level matches.
    if len(in_title) >= 3:
        return in_title
    return in_title + [h for h in headlines if h not in in_title and pattern.search(h.summary)]


# ---------------------------------------------------------------- fetching ---


def _fetch_source(source: NewsSource, session: requests.Session) -> list[Headline]:
    response = session.get(source.url, headers={"User-Agent": USER_AGENT}, timeout=REQUEST_TIMEOUT, stream=True)
    response.raise_for_status()
    content = response.raw.read(MAX_FEED_BYTES + 1, decode_content=True)
    if len(content) > MAX_FEED_BYTES:
        raise NewsError(f"{source.name} feed is unexpectedly large")
    return parse_feed(content, source)


_cache_lock = threading.Lock()
_cache: dict[str, tuple[float, list[Headline], list[str]]] = {}


def fetch_topic(topic_key: str, *, force: bool = False, session: requests.Session | None = None) -> tuple[list[Headline], list[str]]:
    """Return ``(headlines, failed_source_names)`` for a topic."""

    topic = TOPICS[topic_key]
    with _cache_lock:
        cached = _cache.get(topic_key)
        if cached and not force and time.time() - cached[0] < CACHE_TTL_SECONDS:
            return list(cached[1]), list(cached[2])

    session = session or requests.Session()
    groups: list[list[Headline]] = []
    failed: list[str] = []
    with ThreadPoolExecutor(max_workers=len(topic.sources)) as pool:
        futures = {source.name: pool.submit(_fetch_source, source, session) for source in topic.sources}
        for name, future in futures.items():
            try:
                groups.append(future.result())
            except Exception:  # noqa: BLE001 - one broken outlet must not hide the others
                failed.append(name)
    headlines = merge_headlines(groups, max_age_hours=topic.max_age_hours)
    if not headlines:
        raise NewsError(f"I couldn't reach any {topic.label} news source right now.")
    with _cache_lock:
        _cache[topic_key] = (time.time(), headlines, failed)
    return list(headlines), failed


# ---------------------------------------------------------------- speaking ---


def _source_list(headlines: list[Headline]) -> str:
    names = list(dict.fromkeys(h.source for h in headlines))
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def build_news_briefing(headlines: list[Headline], titles: list[str] | None = None, *, label: str, limit: int = 5) -> str:
    """Spoken briefing that quotes the outlets' own headlines and credits them."""

    picked = headlines[:limit]
    spoken_titles = titles if titles and len(titles) == len(picked) else [h.title for h in picked]
    intro = f"Here are the latest {label} headlines from {_source_list(picked)}, sir."
    lines = [f"{index}. {title.rstrip('.')}." for index, title in enumerate(spoken_titles, start=1)]
    return " ".join([intro, *lines])


__all__ = [
    "Headline",
    "NewsError",
    "NewsSource",
    "TOPICS",
    "build_news_briefing",
    "fetch_topic",
    "filter_by_keyword",
    "merge_headlines",
    "parse_feed",
]
