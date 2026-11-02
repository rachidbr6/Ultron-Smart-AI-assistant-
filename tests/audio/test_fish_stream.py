import threading
import time
import unittest
from unittest import mock

import numpy as np

from ultron.audio import fish_stream


class FakePlayer:
    instances = []

    def __init__(self, rate):
        self.rate = rate
        self.written = []
        self.closed = None
        FakePlayer.instances.append(self)

    def write(self, pcm):
        self.written.append(pcm)

    def close(self, *, drain=True):
        self.closed = "drained" if drain else "cut"


def tone(seconds, amp=8000):
    t = np.arange(int(fish_stream.SAMPLE_RATE * seconds)) / fish_stream.SAMPLE_RATE
    return (np.sin(2 * np.pi * 180 * t) * amp).astype(np.int16).tobytes()


def chunks_of(pcm, size=4097):  # odd size: samples get split across chunks
    return [pcm[i : i + size] for i in range(0, len(pcm), size)]


class StreamAndPlayTests(unittest.TestCase):
    def setUp(self):
        FakePlayer.instances.clear()

    def test_plays_everything_in_order_without_splitting_samples(self):
        pcm = tone(1.5)
        out = fish_stream.stream_and_play(chunks_of(pcm), target_rms=0.0, player_factory=FakePlayer)
        player = FakePlayer.instances[0]
        self.assertTrue(all(len(piece) % 2 == 0 for piece in player.written))
        self.assertEqual(b"".join(player.written), out)
        self.assertEqual(len(out), len(pcm))
        self.assertEqual(player.closed, "drained")

    def test_playback_starts_after_the_prebuffer_not_after_the_whole_clip(self):
        started_after = []

        def slow_chunks():
            for piece in chunks_of(tone(3.0)):
                started_after.append(bool(FakePlayer.instances))
                yield piece

        fish_stream.stream_and_play(slow_chunks(), target_rms=0.0, player_factory=FakePlayer)
        first_play_index = started_after.index(True)
        self.assertLess(first_play_index, len(started_after) // 2)

    def test_loudness_is_brought_to_the_reference_level(self):
        out = fish_stream.stream_and_play(chunks_of(tone(1.0, amp=2000)), target_rms=0.12, player_factory=FakePlayer)
        samples = np.frombuffer(out, dtype=np.int16).astype(np.float32) / 32768
        voiced = samples[np.abs(samples) > 0.01]
        self.assertAlmostEqual(float(np.sqrt(np.mean(voiced**2))), 0.12, delta=0.03)

    def test_very_short_sentence_still_plays(self):
        out = fish_stream.stream_and_play([tone(0.2)], target_rms=0.0, player_factory=FakePlayer)
        self.assertTrue(out)
        self.assertEqual(len(FakePlayer.instances), 1)

    def test_no_audio_means_fall_back(self):
        self.assertIsNone(fish_stream.stream_and_play(iter([]), target_rms=0.1, player_factory=FakePlayer))
        self.assertEqual(FakePlayer.instances, [])

    def test_stop_button_cuts_playback(self):
        def endless():
            for piece in chunks_of(tone(5.0)):
                if len(FakePlayer.instances) and len(FakePlayer.instances[0].written) > 3:
                    fish_stream.stop_event.set()
                yield piece

        out = fish_stream.stream_and_play(endless(), target_rms=0.0, player_factory=FakePlayer)
        self.assertIsNone(out)
        self.assertEqual(FakePlayer.instances[0].closed, "cut")


class SpeakFallbackTests(unittest.TestCase):
    def test_normal_synthesis_is_used_when_streaming_gives_nothing(self):
        import asyncio

        from ultron.audio import ses_motoru

        with mock.patch.object(ses_motoru, "_try_streaming", return_value=False), mock.patch.object(
            ses_motoru, "_get_audio", mock.AsyncMock(return_value=b"")
        ) as normal:
            asyncio.run(ses_motoru._speak_async("hello there"))
        normal.assert_awaited_once()

    def test_streamed_sentence_skips_normal_synthesis(self):
        import asyncio

        from ultron.audio import ses_motoru

        with mock.patch.object(ses_motoru, "_try_streaming", return_value=True), mock.patch.object(
            ses_motoru, "_get_audio", mock.AsyncMock()
        ) as normal:
            asyncio.run(ses_motoru._speak_async("hello there"))
        normal.assert_not_awaited()


class ActionFirstTests(unittest.TestCase):
    def test_visible_actions_start_while_ultron_is_still_talking(self):
        from ultron.commands import action_dispatcher

        timeline = []
        speaking = threading.Event()

        def slow_speak(text):
            timeline.append("speech start")
            speaking.set()
            time.sleep(0.4)
            timeline.append("speech end")

        def fake_execute(name, params, context):
            speaking.wait(1)
            timeline.append(f"action {name}")
            return True

        with mock.patch.object(action_dispatcher, "execute_single_action", side_effect=fake_execute):
            ok = action_dispatcher.execute_action(
                {"action": "open_app", "params": {"app": "notepad"}, "response": "Opening Notepad, sir."},
                {"speak": slow_speak, "logger": mock.Mock()},
            )
        self.assertTrue(ok)
        self.assertLess(timeline.index("action open_app"), timeline.index("speech end"))

    def test_information_actions_still_speak_first(self):
        from ultron.commands import action_dispatcher

        timeline = []
        with mock.patch.object(
            action_dispatcher, "execute_single_action", side_effect=lambda n, p, c: timeline.append("action") or True
        ):
            action_dispatcher.execute_action(
                {"action": "get_time", "params": {}, "response": "One moment, sir."},
                {"speak": lambda t: timeline.append("speech"), "logger": mock.Mock()},
            )
        self.assertEqual(timeline, ["speech", "action"])


if __name__ == "__main__":
    unittest.main()
