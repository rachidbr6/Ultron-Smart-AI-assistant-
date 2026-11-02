import threading
import unittest
from unittest import mock

import numpy as np

from ultron.audio.spectrum_monitor import SpectrumMonitor
from ultron.commands.domains import media_actions
from ultron.runtime import clap_trigger


class ClapSongTests(unittest.TestCase):
    def test_double_clap_plays_iron_man_quietly_through_the_dispatcher(self):
        calls = []
        with mock.patch.object(clap_trigger, "send_log"):
            ok = clap_trigger._play_clap_song(is_already_playing=lambda: False, execute=lambda action: calls.append(action) or True)
        self.assertTrue(ok)
        self.assertEqual(calls[0]["action"], "spotify_play_track")
        self.assertEqual(calls[0]["params"], {"query": clap_trigger.DEFAULT_CLAP_TRACK, "quiet": True})

    def test_clap_does_not_restart_the_song_when_it_is_already_playing(self):
        execute = mock.Mock()
        logs = []
        with mock.patch.object(clap_trigger, "send_log", logs.append):
            self.assertFalse(clap_trigger._play_clap_song(execute=execute, is_already_playing=lambda: True))
        execute.assert_not_called()
        self.assertIn("already playing", logs[0])

    def test_already_playing_check_matches_the_exact_track(self):
        client = mock.Mock()
        client.current_playback.return_value = {"is_playing": True, "item": {"uri": clap_trigger.DEFAULT_CLAP_TRACK}}
        with mock.patch("ultron.commands.domains.media_actions.get_spotify_client", return_value=client):
            self.assertTrue(clap_trigger._clap_song_playing())
            client.current_playback.return_value = {"is_playing": True, "item": {"uri": "spotify:track:other"}}
            self.assertFalse(clap_trigger._clap_song_playing())

    def test_song_can_be_changed_in_env(self):
        with mock.patch.dict("os.environ", {"JARVIS_CLAP_SPOTIFY_TRACK": "track:Back in Black artist:AC/DC"}):
            self.assertEqual(clap_trigger.clap_track(), "track:Back in Black artist:AC/DC")

    def test_never_starts_twice_at_once(self):
        release = threading.Event()
        started = threading.Event()
        calls = []

        def slow(action):
            calls.append(action)
            started.set()
            release.wait(2)
            return True

        with mock.patch.object(clap_trigger, "send_log"):
            worker = threading.Thread(target=clap_trigger._play_clap_song, kwargs={"execute": slow, "is_already_playing": lambda: False})
            worker.start()
            started.wait(2)
            self.assertFalse(clap_trigger._play_clap_song(is_already_playing=lambda: False, execute=slow))
            release.set()
            worker.join(2)
        self.assertEqual(len(calls), 1)

    def test_failures_are_reported_not_raised(self):
        logs = []
        with mock.patch.object(clap_trigger, "send_log", logs.append):
            self.assertFalse(clap_trigger._play_clap_song(is_already_playing=lambda: False, execute=mock.Mock(side_effect=RuntimeError("no network"))))
        self.assertTrue(any("no network" in line for line in logs))

    def test_disabled_feature_attaches_nothing(self):
        with mock.patch.dict("os.environ", {"JARVIS_CLAP_ENABLED": "false"}):
            self.assertIsNone(clap_trigger.start_clap_trigger())


class MonitorListenerTests(unittest.TestCase):
    def test_listeners_receive_blocks_and_broken_ones_are_isolated(self):
        monitor = SpectrumMonitor()
        received = []
        monitor.add_block_listener(lambda block: (_ for _ in ()).throw(ValueError("boom")))
        monitor.add_block_listener(received.append)
        monitor.add_block_listener(received.append)  # duplicate is ignored
        block = np.zeros(512, dtype=np.int16)
        for listener in list(monitor._block_listeners):
            try:
                listener(block)
            except ValueError:
                pass
        self.assertEqual(len(monitor._block_listeners), 2)
        self.assertEqual(len(received), 1)


class SpotifyPlayTrackTests(unittest.TestCase):
    def _client(self, devices_sequence):
        client = mock.Mock()
        client.devices.side_effect = [{"devices": d} for d in devices_sequence]
        client.track.return_value = {"name": "Iron Man (2012 Remaster)", "artists": [{"name": "Black Sabbath"}]}
        return client

    def test_opens_spotify_and_waits_for_a_device_before_playing(self):
        client = self._client([[], [], [{"id": "pc", "is_active": False}]])
        launched = []
        device = media_actions.wait_for_device(client, launch=lambda: launched.append(1), sleep=lambda s: None)
        self.assertEqual(device, "pc")
        self.assertEqual(launched, [1])

    def test_gives_up_when_spotify_never_appears(self):
        client = self._client([[]] * 40)
        self.assertIsNone(media_actions.wait_for_device(client, timeout=3, launch=lambda: None, sleep=lambda s: None))

    def _run(self, client, spoken, *, in_app):
        with mock.patch.object(media_actions, "get_spotify_client", return_value=client), mock.patch.object(
            media_actions, "play_track_in_app", return_value=in_app
        ) as in_app_mock:
            ok = media_actions.handle_media_action(
                "spotify_play_track",
                {"query": "spotify:track:0vJYFKg9z1IvZiQUyX19cD", "quiet": True},
                {"speak": spoken.append, "logger": mock.Mock()},
            )
        return ok, in_app_mock

    def test_plays_the_exact_track_quietly_through_the_app(self):
        client = self._client([[{"id": "pc", "is_active": True}]])
        spoken = []
        ok, in_app = self._run(client, spoken, in_app=True)
        self.assertTrue(ok)
        in_app.assert_called_once_with(client, "spotify:track:0vJYFKg9z1IvZiQUyX19cD")
        client.start_playback.assert_not_called()
        self.assertEqual(spoken, [])

    def test_falls_back_to_the_web_api_if_the_app_does_not_start_it(self):
        client = self._client([[{"id": "pc", "is_active": True}]])
        ok, _ = self._run(client, [], in_app=False)
        self.assertTrue(ok)
        client.start_playback.assert_called_once_with(uris=["spotify:track:0vJYFKg9z1IvZiQUyX19cD"], device_id="pc")

    def test_play_track_in_app_waits_until_spotify_reports_the_track(self):
        uri = "spotify:track:abc"
        client = mock.Mock()
        client.current_playback.side_effect = [None, {"is_playing": False, "item": None}, {"is_playing": True, "item": {"uri": uri}}]
        opened = []
        self.assertTrue(media_actions.play_track_in_app(client, uri, opener=opened.append, sleep=lambda s: None))
        self.assertEqual(opened, [uri])

    def test_play_track_in_app_reports_failure_when_nothing_plays(self):
        client = mock.Mock()
        client.current_playback.return_value = {"is_playing": False, "item": None}
        self.assertFalse(media_actions.play_track_in_app(client, "spotify:track:x", timeout=2, opener=lambda u: None, sleep=lambda s: None))

    def test_explains_when_spotify_cannot_start(self):
        client = self._client([[]] * 40)
        spoken = []
        with mock.patch.object(media_actions, "get_spotify_client", return_value=client), mock.patch.object(
            media_actions, "wait_for_device", return_value=None
        ), mock.patch.object(media_actions, "play_track_in_app", return_value=False):
            ok = media_actions.handle_media_action(
                "spotify_play_track", {"query": "spotify:track:x"}, {"speak": spoken.append, "logger": mock.Mock()}
            )
        self.assertFalse(ok)
        self.assertIn("Spotify", spoken[0])
        client.start_playback.assert_not_called()


if __name__ == "__main__":
    unittest.main()
