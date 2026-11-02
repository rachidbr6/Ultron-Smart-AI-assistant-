import unittest
from unittest import mock

from ultron.runtime import command_listener, wake_listener
from ultron.runtime.command_listener import clean_direct_command, strip_wake_prefix


class DirectCommandCleaningTests(unittest.TestCase):
    def test_wake_word_prefix_is_stripped(self):
        self.assertEqual(strip_wake_prefix("Ultron, open Spotify"), "open Spotify")
        self.assertEqual(strip_wake_prefix("hey ultron what time is it"), "what time is it")
        self.assertEqual(strip_wake_prefix("ultra play music"), "play music")
        self.assertEqual(strip_wake_prefix("ultraviolet lamp"), "ultraviolet lamp")

    def test_filler_noise_is_ignored_in_direct_mode(self):
        for noise in ("uh", "The", "yeah", "ultron", "  ", "Hmm?"):
            self.assertEqual(clean_direct_command(noise), "", noise)
        self.assertEqual(clean_direct_command("open chrome"), "open chrome")


class DirectListeningFlagTests(unittest.TestCase):
    def tearDown(self):
        wake_listener.set_direct_listening(False)

    def test_flag_toggles(self):
        wake_listener.set_direct_listening(True)
        self.assertTrue(wake_listener.direct_listening_enabled())
        wake_listener.set_direct_listening(False)
        self.assertFalse(wake_listener.direct_listening_enabled())

    def test_setting_can_disable_direct_listening(self):
        self.assertTrue(wake_listener.direct_listen_allowed({}))
        self.assertFalse(wake_listener.direct_listen_allowed({"JARVIS_DIRECT_LISTEN_WHEN_VISIBLE": "false"}))


class _FakeMic:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class ConversationalListenTests(unittest.TestCase):
    def _listen(self, transcript, conversational):
        logs, states, spoken = [], [], []
        with mock.patch.object(command_listener.sr, "Microphone", _FakeMic), mock.patch.object(
            command_listener._cmd_recognizer, "listen", return_value=object()
        ), mock.patch.object(command_listener, "transcribe_audio", return_value=transcript), mock.patch.object(
            command_listener, "send_state", lambda *a, **k: states.append(a)
        ), mock.patch.object(command_listener, "recognition_mode", return_value="offline"):
            result = command_listener.listen_for_command(
                logger=mock.Mock(), send_log=logs.append, speak=spoken.append, conversational=conversational
            )
        return result, logs, states, spoken

    def test_direct_mode_listens_silently_and_cleans_command(self):
        result, logs, states, spoken = self._listen("Ultron, open Chrome", conversational=True)
        self.assertEqual(result, "open chrome")
        self.assertNotIn("[VOICE] Listening started", logs)
        self.assertEqual(states, [])
        self.assertEqual(spoken, [])

    def test_direct_mode_never_complains_about_noise(self):
        result, _logs, _states, spoken = self._listen(None, conversational=True)
        self.assertEqual(result, "")
        self.assertEqual(spoken, [])

    def test_wake_mode_still_announces_listening(self):
        result, logs, states, _spoken = self._listen("open chrome", conversational=False)
        self.assertEqual(result, "open chrome")
        self.assertIn("[VOICE] Listening started", logs)
        self.assertTrue(states)


class MainLoopDirectModeTests(unittest.TestCase):
    def tearDown(self):
        wake_listener.set_direct_listening(False)
        wake_listener.active = False

    def test_main_loop_listens_without_wake_word_when_window_is_open(self):
        from ultron.runtime import jarvis_runtime

        wake_listener.active = False
        wake_listener.set_direct_listening(True)
        calls = []

        def fake_listen(conversational=False):
            calls.append(conversational)
            return "" if len(calls) == 1 else "goodbye ultron"

        with mock.patch.object(jarvis_runtime, "listen_for_command", fake_listen), mock.patch.object(
            jarvis_runtime.threading, "Thread"
        ), mock.patch.object(jarvis_runtime.runtime_readiness, "emit_startup_readiness"), mock.patch.object(
            jarvis_runtime.runtime_orchestrator, "handle_runtime_command", return_value=False
        ) as handle:
            jarvis_runtime.start_jarvis()

        self.assertEqual(calls, [True, True])
        self.assertEqual(handle.call_args.args[0], "goodbye ultron")


if __name__ == "__main__":
    unittest.main()
