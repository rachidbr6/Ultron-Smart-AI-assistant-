import datetime as dt
import unittest
from unittest import mock

from ultron.commands.domains.news_actions import handle_news_action
from ultron.commands.local_intent_router import route_local_intent
from ultron.integrations import news

NOW = dt.datetime(2026, 10, 31, 14, 0, tzinfo=dt.UTC)
FR = news.NewsSource("franceinfo", "https://example.test/fr.rss", "fr")
AI = news.NewsSource("The Verge", "https://example.test/ai.xml", "en")

RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
<item><title><![CDATA[Mobilisation du 31 octobre : les cort\xc3\xa8ges se d\xc3\xa9roulent dans le calme]]></title>
<link>https://www.francetvinfo.fr/a.html</link><pubDate>Sat, 31 Oct 2026 14:19:00 +0100</pubDate>
<description>&lt;p&gt;Selon le &lt;b&gt;minist\xc3\xa8re&lt;/b&gt;&lt;/p&gt;</description></item>
<item><title>Bad link</title><link>javascript:alert(1)</link></item>
</channel></rss>"""

ATOM = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>Apple Intelligence is coming to China</title>
<link rel="alternate" type="text/html" href="https://www.theverge.com/ai/1"/>
<published>2026-10-30T18:32:53-04:00</published><summary>Agents and more</summary></entry>
</feed>"""


def _headline(title, hours_ago, source="franceinfo", language="fr"):
    return news.Headline(title, f"https://x.test/{abs(hash(title))}", source, NOW - dt.timedelta(hours=hours_ago), "", language)


class FeedParsingTests(unittest.TestCase):
    def test_rss_items_are_parsed_and_unsafe_links_dropped(self):
        items = news.parse_feed(RSS, FR)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].title, "Mobilisation du 31 octobre : les cortèges se déroulent dans le calme")
        self.assertEqual(items[0].summary, "Selon le ministère")
        self.assertEqual(items[0].published, dt.datetime(2026, 10, 31, 13, 19, tzinfo=dt.UTC))
        self.assertEqual(items[0].language, "fr")

    def test_atom_entries_are_parsed(self):
        items = news.parse_feed(ATOM, AI)
        self.assertEqual(items[0].link, "https://www.theverge.com/ai/1")
        self.assertEqual(items[0].published, dt.datetime(2026, 10, 30, 22, 32, 53, tzinfo=dt.UTC))

    def test_merge_sorts_newest_first_and_drops_stale_and_duplicates(self):
        merged = news.merge_headlines(
            [
                [_headline("Old story", 50), _headline("Grève nationale ce samedi", 3)],
                [_headline("Grève nationale ce samedi !", 2, source="Le Monde"), _headline("Fresh", 1, source="Le Monde")],
            ],
            max_age_hours=36,
            now=NOW,
        )
        self.assertEqual([h.title for h in merged], ["Fresh", "Grève nationale ce samedi !"])

    def test_keyword_filter_prefers_headline_matches(self):
        items = [_headline("Costumes for nerds", 1, language="en"), _headline("New AI agent books restaurants", 2, language="en")]
        items[0] = news.Headline(items[0].title, items[0].link, "TechCrunch", items[0].published, "an agent costume", "en")
        filtered = news.filter_by_keyword(items, "agents")
        self.assertEqual(filtered[0].title, "New AI agent books restaurants")

    def test_briefing_credits_sources_and_uses_translations(self):
        picked = [_headline("Grève nationale", 1), _headline("Budget voté", 2, source="Le Monde")]
        text = news.build_news_briefing(picked, ["National strike", "Budget passed"], label="France")
        self.assertIn("from franceinfo and Le Monde", text)
        self.assertIn("1. National strike.", text)
        self.assertIn("2. Budget passed.", text)

    def test_age_label(self):
        self.assertEqual(_headline("x", 3).age_label(NOW), "3 h ago")


class NewsVoiceTests(unittest.TestCase):
    def test_router_understands_news_questions(self):
        cases = {
            "what's going on in France?": ("news_france", {}),
            "give me the latest french news": ("news_france", {}),
            "les actualités": ("news_france", {}),
            "latest AI news": ("news_ai", {}),
            "what are the latest updates on AI agents": ("news_ai", {"topic": "agents"}),
            "what's new with openai": ("news_ai", {}),
        }
        for command, (action, params) in cases.items():
            payload = route_local_intent(command)
            self.assertEqual((payload["action"], payload["params"]), (action, params), command)
        self.assertEqual(route_local_intent("new task study")["action"], "todoist_add_task")
        self.assertEqual(route_local_intent("what's the weather")["action"], "get_weather")

    def test_french_headlines_are_translated_before_speaking(self):
        spoken = []
        headlines = [_headline("Grève nationale", 1), _headline("Budget voté", 2)]
        translate = mock.Mock(return_value="1. National strike\n2. Budget passed")
        with mock.patch.object(news, "fetch_topic", return_value=(headlines, [])):
            result = handle_news_action("news_france", {}, {"speak": spoken.append, "translate_text": translate})
        self.assertTrue(result)
        self.assertIn("1. National strike.", spoken[-1])
        translate.assert_called_once()

    def test_falls_back_to_french_when_translation_breaks(self):
        spoken = []
        headlines = [_headline("Grève nationale", 1), _headline("Budget voté", 2)]
        with mock.patch.object(news, "fetch_topic", return_value=(headlines, [])):
            handle_news_action("news_france", {}, {"speak": spoken.append, "translate_text": lambda *a, **k: "one merged line"})
        self.assertIn("read these in French", spoken[0])
        self.assertIn("1. Grève nationale.", spoken[-1])

    def test_offline_news_is_reported_honestly(self):
        spoken = []
        with mock.patch.object(news, "fetch_topic", side_effect=news.NewsError("I couldn't reach any AI news source right now.")):
            result = handle_news_action("news_ai", {}, {"speak": spoken.append})
        self.assertFalse(result)
        self.assertIn("couldn't reach", spoken[0])

    def test_unrelated_actions_are_ignored(self):
        self.assertIsNone(handle_news_action("get_time", {}, {"speak": print}))


if __name__ == "__main__":
    unittest.main()
