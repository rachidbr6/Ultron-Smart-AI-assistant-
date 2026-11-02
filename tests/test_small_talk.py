import datetime as dt
import unittest

from ultron.commands import small_talk
from ultron.commands.local_intent_router import route_local_intent


class SmallTalkTests(unittest.TestCase):
    def test_everyday_phrases_get_instant_local_replies(self):
        for text, intent in [
            ("hello ultron", "greeting"),
            ("hi there", "greeting"),
            ("hello john", "greeting"),  # misheard name after a greeting
            ("good morning", "greeting"),
            ("how are you doing ultron", "how_are_you"),
            ("what's up", "how_are_you"),
            ("thanks ultron", "thanks"),
            ("merci", "thanks"),
            ("who are you", "who_are_you"),
            ("what can you do", "capabilities"),
            ("i'm good", "user_is_well"),
            ("well done", "praise"),
            ("sorry", "apology"),
            ("good night", "good_night"),
            ("i'm back", "welcome_back"),
            ("are you there", "presence"),
        ]:
            self.assertEqual(small_talk.classify(text), intent, text)

    def test_real_requests_are_not_captured(self):
        for text in [
            "hello open chrome",
            "thank you can you open spotify",
            "how are you going to fix this bug",
            "help me write an email",
            "good morning what's on my agenda",
            "who are you going to call",
        ]:
            self.assertIsNone(small_talk.classify(text), text)

    def test_router_answers_small_talk_without_groq(self):
        action = route_local_intent("how are you")
        self.assertEqual(action["action"], "talk")
        self.assertIn(action["response"], small_talk.INTENTS["how_are_you"][1])

    def test_greeting_answers_in_kind_and_by_time_of_day(self):
        late = dt.datetime(2026, 10, 31, 23, 30)
        self.assertIn(small_talk.reply_for("good evening ultron", now=late), small_talk.GREETING_REPLIES["evening"])
        morning = dt.datetime(2026, 10, 31, 8, 0)
        reply = small_talk.reply_for("good day", now=morning)
        self.assertIn(reply, small_talk.GREETING_REPLIES["morning"])

    def test_never_repeats_the_same_reply_twice_in_a_row(self):
        replies = [small_talk.reply_for("thank you") for _ in range(30)]
        self.assertTrue(all(a != b for a, b in zip(replies, replies[1:], strict=False)))

    def test_every_reply_is_listed_for_pre_recording(self):
        everything = set(small_talk.all_replies())
        for _patterns, lines in small_talk.INTENTS.values():
            self.assertTrue(set(lines) <= everything)
        self.assertTrue(set(small_talk.GENERIC_GREETINGS) <= everything)


if __name__ == "__main__":
    unittest.main()
