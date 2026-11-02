import unittest
from unittest import mock

from ultron.runtime import ui_bridge, voice_personality
from ultron.ui.tip_popup import blend, clean_tip_text, ease_out


class TipTextTests(unittest.TestCase):
    def test_spoken_prefix_is_removed_for_display(self):
        self.assertEqual(
            clean_tip_text("An AI tip, sir - caching identical prompts is the cheapest speedup."),
            "Caching identical prompts is the cheapest speedup.",
        )
        self.assertEqual(clean_tip_text("Plain text stays"), "Plain text stays")
        self.assertEqual(clean_tip_text(""), "")

    def test_blend_and_easing(self):
        self.assertEqual(blend("#FF0000", "#000000", 0.0), "#FF0000")
        self.assertEqual(blend("#FF0000", "#000000", 1.0), "#000000")
        self.assertEqual(blend("#FF0000", "#000000", 0.5), "#800000")
        self.assertEqual(ease_out(0), 0)
        self.assertEqual(ease_out(1), 1)


class ShareTipTests(unittest.TestCase):
    def test_popup_opens_before_speaking_and_countdown_starts_after(self):
        events = []
        with mock.patch.object(ui_bridge, "_notify_ui", events.append):
            voice_personality.share_ai_tip(
                speak=lambda text: events.append("SPOKEN"), send_log=events.append, line="An AI tip, sir - test tip."
            )
        self.assertEqual(events[0], "[TIP] An AI tip, sir - test tip.")
        self.assertEqual(events[1], "SPOKEN")
        self.assertEqual(events[2], "[TIP_DONE]")
        self.assertEqual(events[3], "ULTRON: An AI tip, sir - test tip.")

    def test_countdown_still_starts_if_speech_fails(self):
        events = []

        def broken(_text):
            raise RuntimeError("audio device gone")

        with mock.patch.object(ui_bridge, "_notify_ui", events.append):
            voice_personality.share_ai_tip(speak=broken, send_log=lambda m: None, line="An AI tip, sir - x.")
        self.assertIn("[TIP_DONE]", events)

    def test_voice_command_routes_to_a_tip(self):
        from ultron.commands.local_intent_router import route_local_intent

        self.assertEqual(route_local_intent("give me an ai tip")["action"], "ai_tip")
        self.assertEqual(route_local_intent("une astuce")["action"], "ai_tip")


class PopupWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import customtkinter as ctk

        try:
            cls.root = ctk.CTk()
        except Exception as exc:  # pragma: no cover - no display
            raise unittest.SkipTest(f"no display: {exc}") from exc
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def _popup(self):
        from ultron.ui.tip_popup import TipPopup

        return TipPopup(self.root, background="#07040D")

    def _pump(self, ms):
        import time

        end = time.time() + ms / 1000
        while time.time() < end:
            self.root.update()
            time.sleep(0.01)

    def test_lifecycle_show_speak_countdown_fade_and_gone(self):
        popup = self._popup()
        with mock.patch.dict("os.environ", {"JARVIS_TIP_POPUP_SECONDS": "1"}):
            popup.show("An AI tip, sir - lifecycle.")
            self.assertEqual(popup.state, "in")
            self._pump(500)
            self.assertEqual(popup.state, "speaking")  # stays while ULTRON is still talking
            popup.speaking_done()
            self.assertEqual(popup.state, "countdown")
            self._pump(1300)
            self.assertEqual(popup.state, "out")
            self._pump(1700)
        self.assertFalse(popup.visible)
        self.assertIsNone(popup.card)

    def test_close_button_removes_it_immediately(self):
        popup = self._popup()
        popup.show("An AI tip, sir - close me.")
        self._pump(100)
        popup.close_now()
        self.assertFalse(popup.visible)

    def test_hover_pauses_the_countdown(self):
        popup = self._popup()
        with mock.patch.dict("os.environ", {"JARVIS_TIP_POPUP_SECONDS": "1"}):
            popup.show("An AI tip, sir - hover.")
            self._pump(450)
            popup.speaking_done()
            popup._set_hover(True)
            self._pump(1500)
            self.assertEqual(popup.state, "countdown")  # still waiting while hovered
            popup._set_hover(False)
            self._pump(1300)
            self.assertIn(popup.state, ("out", "hidden"))
        popup.close_now()

    def test_a_new_tip_replaces_the_previous_one(self):
        popup = self._popup()
        popup.show("An AI tip, sir - first.")
        first = popup.card
        popup.show("An AI tip, sir - second.")
        self.assertIsNot(popup.card, first)
        popup.close_now()


if __name__ == "__main__":
    unittest.main()
