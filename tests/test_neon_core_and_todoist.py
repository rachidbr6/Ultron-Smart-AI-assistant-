import datetime as dt
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import numpy as np

from ultron.audio.spectrum_monitor import AdaptiveSpectrumNormalizer, compute_band_energies
from ultron.integrations import todoist
from ultron.ui.plasma_orb import PlasmaOrbRenderer, rim_profile, synthetic_speech_frame

TODAY = dt.date(2026, 10, 31)


def _tone(freq: float, seconds: float = 0.032, rate: int = 16000, amplitude: float = 0.4) -> np.ndarray:
    t = np.arange(int(rate * seconds)) / rate
    return (np.sin(2 * np.pi * freq * t) * amplitude * 32767).astype(np.int16)


class SpectrumAnalysisTests(unittest.TestCase):
    def test_low_and_high_voices_peak_in_different_bands(self):
        low_db, _, low_centroid = compute_band_energies(_tone(180))
        high_db, _, high_centroid = compute_band_energies(_tone(3200))

        self.assertLess(int(np.argmax(low_db)), 6)
        self.assertGreater(int(np.argmax(high_db)), 10)
        self.assertLess(low_centroid, high_centroid)

    def test_normalizer_gates_silence_and_reacts_to_speech(self):
        normalizer = AdaptiveSpectrumNormalizer()
        rng = np.random.default_rng(0)
        for _ in range(60):
            hiss = (rng.normal(0, 30, 512)).astype(np.int16)
            frame = normalizer.update(*compute_band_energies(hiss))
        self.assertLess(frame.level, 0.1)
        self.assertLess(max(frame.bands), 0.1)

        voiced = normalizer.update(*compute_band_energies(_tone(220, amplitude=0.3)))
        self.assertGreater(voiced.level, 0.5)
        self.assertGreater(max(voiced.bands), 0.3)

    def test_empty_block_is_silent(self):
        band_db, rms, centroid = compute_band_energies(np.array([], dtype=np.int16))
        self.assertEqual(rms, 0.0)
        self.assertEqual(centroid, 0.0)
        self.assertEqual(len(band_db), 16)


class PlasmaOrbTests(unittest.TestCase):
    def test_render_returns_square_image_of_requested_size(self):
        renderer = PlasmaOrbRenderer(150)
        image = renderer.render(0.033, "STANDBY")
        self.assertEqual(image.size, (150, 150))
        self.assertEqual(image.mode, "RGB")

    def test_rim_shape_depends_on_voice_frequency(self):
        theta = np.linspace(-np.pi, np.pi, 360, dtype=np.float32)
        silent = rim_profile(theta, np.zeros(16), 0.0, 1.0, 0.0)
        low = rim_profile(theta, np.r_[np.ones(5), np.zeros(11)], 0.0, 1.0, 0.8)
        high = rim_profile(theta, np.r_[np.zeros(11), np.ones(5)], 0.0, 1.0, 0.8)

        self.assertLess(float(np.ptp(silent)), 0.05)
        self.assertGreater(float(np.mean(low)), float(np.mean(silent)))
        self.assertFalse(np.allclose(low, high, atol=0.02))

    def test_loud_audio_brightens_the_orb(self):
        quiet = PlasmaOrbRenderer(120)
        loud = PlasmaOrbRenderer(120)
        for _ in range(10):
            loud.update_audio(1.0, np.ones(16) * 0.8, 0.5)
        quiet_img = np.asarray(quiet.render(0.03, "LISTENING"), dtype=np.float32)
        loud_img = np.asarray(loud.render(0.03, "LISTENING"), dtype=np.float32)
        self.assertGreater(loud_img.mean(), quiet_img.mean())

    def test_synthetic_speech_frame_is_bounded(self):
        level, bands, centroid = synthetic_speech_frame(3.7)
        self.assertTrue(0.0 <= level <= 1.0)
        self.assertEqual(len(bands), 16)
        self.assertTrue(np.all((bands >= 0) & (bands <= 1)))
        self.assertTrue(0.0 <= centroid <= 1.0)


def _item(**overrides):
    item = {"id": "1", "content": "Write report", "priority": 1, "project_id": "p1", "checked": False, "is_deleted": False, "due": None}
    item.update(overrides)
    return item


class TodoistParsingTests(unittest.TestCase):
    def test_parse_task_reads_due_time_priority_and_project(self):
        task = todoist.parse_task(
            _item(priority=4, due={"date": "2026-10-31T17:30:00", "string": "today at 5:30pm", "is_recurring": False}),
            {"p1": "Work"},
        )
        self.assertEqual(task.due_date, "2026-10-31")
        self.assertEqual(task.due_time, "17:30")
        self.assertEqual(task.display_priority, 1)
        self.assertEqual(task.project, "Work")

    def test_parse_task_skips_finished_and_deleted_items(self):
        self.assertIsNone(todoist.parse_task(_item(checked=True)))
        self.assertIsNone(todoist.parse_task(_item(is_deleted=True)))
        self.assertIsNone(todoist.parse_task(_item(content="  ")))

    def test_markdown_links_are_spoken_as_plain_text(self):
        task = todoist.parse_task(_item(content="Read **[the spec](https://x.y)**"))
        self.assertEqual(task.content, "Read the spec")

    def test_agenda_puts_overdue_first_then_urgent(self):
        tasks = [
            todoist.TodoistTask("a", "later", due_date="2026-11-05"),
            todoist.TodoistTask("b", "today low", priority=1, due_date="2026-10-31"),
            todoist.TodoistTask("c", "today urgent", priority=4, due_date="2026-10-31"),
            todoist.TodoistTask("d", "overdue", due_date="2026-10-29"),
            todoist.TodoistTask("e", "someday"),
        ]
        agenda = todoist.tasks_for_today(tasks, TODAY)
        self.assertEqual([task.id for task in agenda], ["d", "c", "b"])

    def test_split_due_phrase(self):
        cases = {
            "call mom tomorrow at 5pm": ("call mom", "tomorrow at 5pm"),
            "pay rent on friday": ("pay rent", "friday"),
            "water plants every monday": ("water plants", "every monday"),
            "buy milk": ("buy milk", None),
            "tomorrow": ("tomorrow", None),
            "submit form by next week": ("submit form", "next week"),
        }
        for text, expected in cases.items():
            self.assertEqual(todoist.split_due_phrase(text), expected, text)

    def test_find_task_matches_spoken_names(self):
        tasks = [todoist.TodoistTask("1", "Go to the gym"), todoist.TodoistTask("2", "Send invoice to Acme")]
        self.assertEqual(todoist.find_task(tasks, "gym").id, "1")
        self.assertEqual(todoist.find_task(tasks, "send invoice").id, "2")
        self.assertEqual(todoist.find_task(tasks, "send invoize to acme").id, "2")
        self.assertIsNone(todoist.find_task(tasks, "walk the dog"))

    def test_spoken_summary_mentions_counts_and_tasks(self):
        tasks = [
            todoist.TodoistTask("1", "Gym", due_date="2026-10-31", due_time="18:00"),
            todoist.TodoistTask("2", "Taxes", due_date="2026-10-20", priority=4),
        ]
        summary = todoist.build_spoken_summary(tasks, TODAY)
        self.assertIn("1 task due today", summary)
        self.assertIn("1 overdue", summary)
        self.assertIn("Gym at 6 p.m.", summary)
        self.assertIn("Taxes, overdue, marked urgent", summary)
        self.assertIn("clear", todoist.build_spoken_summary([], TODAY))


class _FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload


class _FakeSession:
    def __init__(self, responder):
        self.responder = responder
        self.calls = []

    def post(self, url, headers=None, data=None, timeout=None):
        self.calls.append({"url": url, "headers": headers, "data": data})
        return self.responder(data)


class TodoistClientTests(unittest.TestCase):
    def test_fetch_active_tasks_uses_sync_endpoint_with_bearer_token(self):
        session = _FakeSession(
            lambda data: _FakeResponse(
                payload={"items": [_item(), _item(id="2", checked=True)], "projects": [{"id": "p1", "name": "Inbox"}]}
            )
        )
        tasks = todoist.TodoistClient("t" * 40, session=session).fetch_active_tasks()

        self.assertEqual([task.id for task in tasks], ["1"])
        call = session.calls[0]
        self.assertEqual(call["url"], "https://api.todoist.com/api/v1/sync")
        self.assertEqual(call["headers"]["Authorization"], "Bearer " + "t" * 40)
        self.assertEqual(call["data"]["sync_token"], "*")
        self.assertEqual(json.loads(call["data"]["resource_types"]), ["items", "projects"])

    def test_add_task_sends_item_add_with_due_string(self):
        def responder(data):
            command = json.loads(data["commands"])[0]
            return _FakeResponse(payload={"sync_status": {command["uuid"]: "ok"}, "temp_id_mapping": {command["temp_id"]: "999"}})

        session = _FakeSession(responder)
        task_id = todoist.TodoistClient("t" * 40, session=session).add_task("Call mom", due_string="tomorrow 5pm")

        command = json.loads(session.calls[0]["data"]["commands"])[0]
        self.assertEqual(task_id, "999")
        self.assertEqual(command["type"], "item_add")
        self.assertEqual(command["args"], {"content": "Call mom", "due": {"string": "tomorrow 5pm", "lang": "en"}})

    def test_close_task_reports_refusals(self):
        def responder(data):
            command = json.loads(data["commands"])[0]
            return _FakeResponse(payload={"sync_status": {command["uuid"]: {"error": "Item not found"}}})

        client = todoist.TodoistClient("t" * 40, session=_FakeSession(responder))
        with self.assertRaisesRegex(todoist.TodoistError, "Item not found"):
            client.close_task("42")

    def test_rejected_token_raises_friendly_error(self):
        client = todoist.TodoistClient("t" * 40, session=_FakeSession(lambda data: _FakeResponse(status_code=401)))
        with self.assertRaisesRegex(todoist.TodoistError, "rejected the API token"):
            client.fetch_active_tasks()

    def test_missing_token_is_reported(self):
        with self.assertRaises(todoist.TodoistError):
            todoist.TodoistClient("")

    def test_save_token_writes_env_file_and_validates_format(self):
        with TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {}, clear=False):
            env_file = Path(tmp) / ".env"
            env_file.write_text("GROQ_API_KEY=keep-me\n", encoding="utf-8")
            todoist.save_todoist_token("a1" * 20, env_file=env_file)
            content = env_file.read_text(encoding="utf-8")
            self.assertIn("GROQ_API_KEY=keep-me", content)
            self.assertIn("TODOIST_API_TOKEN=" + "a1" * 20, content)
            self.assertEqual(os.environ["TODOIST_API_TOKEN"], "a1" * 20)
            with self.assertRaises(todoist.TodoistError):
                todoist.save_todoist_token("not a token", env_file=env_file)


class TodoistVoiceTests(unittest.TestCase):
    def test_router_understands_todoist_phrasing(self):
        from ultron.commands.local_intent_router import route_local_intent

        self.assertEqual(
            route_local_intent("add task call mom tomorrow at 5pm"),
            {"action": "todoist_add_task", "params": {"content": "call mom", "due": "tomorrow at 5pm"}, "response": ""},
        )
        self.assertEqual(route_local_intent("add buy milk to my todoist")["params"], {"content": "buy milk"})
        self.assertEqual(route_local_intent("What's on my agenda?")["action"], "todoist_list_tasks")
        self.assertEqual(route_local_intent("what are my tasks for today")["action"], "todoist_list_tasks")
        self.assertEqual(route_local_intent("mark send invoice as done")["params"], {"query": "send invoice"})
        self.assertEqual(route_local_intent("check off laundry")["action"], "todoist_complete_task")
        self.assertEqual(route_local_intent("remember buy milk")["action"], "add_note")
        self.assertIsNone(route_local_intent("open todoist"))

    def test_handler_explains_how_to_connect_when_no_token(self):
        from ultron.commands.domains.todoist_actions import handle_todoist_action

        spoken = []
        with mock.patch.object(todoist, "todoist_configured", return_value=False):
            result = handle_todoist_action("todoist_list_tasks", {}, {"speak": spoken.append})
        self.assertFalse(result)
        self.assertIn("Connect Todoist", spoken[0])

    def test_handler_completes_best_matching_task(self):
        from ultron.commands.domains.todoist_actions import handle_todoist_action

        spoken = []
        tasks = [todoist.TodoistTask("7", "Go to the gym")]
        with mock.patch.object(todoist, "todoist_configured", return_value=True), mock.patch.object(
            todoist, "get_tasks", return_value=tasks
        ), mock.patch.object(todoist, "complete_task") as complete:
            result = handle_todoist_action("todoist_complete_task", {"query": "gym"}, {"speak": spoken.append})
        self.assertTrue(result)
        complete.assert_called_once_with("7")
        self.assertIn("Go to the gym", spoken[0])

    def test_handler_ignores_other_actions(self):
        from ultron.commands.domains.todoist_actions import handle_todoist_action

        self.assertIsNone(handle_todoist_action("get_time", {}, {"speak": print}))


class TextCommandTests(unittest.TestCase):
    def test_text_command_runs_through_runtime_orchestrator(self):
        from ultron.runtime import jarvis_runtime

        with mock.patch.object(jarvis_runtime.runtime_orchestrator, "handle_runtime_command", return_value=True) as handle, mock.patch.object(
            jarvis_runtime, "send_log"
        ) as send_log:
            self.assertTrue(jarvis_runtime.run_text_command("  What's   the WEATHER "))
        self.assertEqual(handle.call_args.args[0], "what's the weather")
        send_log.assert_any_call("You: what's the weather")
        self.assertFalse(jarvis_runtime.run_text_command("   "))


if __name__ == "__main__":
    unittest.main()
