import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ultron.audio import ses_motoru
from ultron.audio.voice_match import VoiceProfile


class GetAudioFishIntegrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._tmp_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self._tmp_dir, ignore_errors=True)
        # Never touch the real on-disk voice cache from tests.
        for target, value in (
            ("ultron.audio.ses_motoru._MATCHED_CACHE_DIR", self._tmp_dir / "matched"),
            ("ultron.audio.ses_motoru._voice_profile", lambda: VoiceProfile(139.0, 0.12)),
        ):
            patcher = patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    async def test_cached_fish_take_is_level_matched_and_cached(self):
        cache_file = self._tmp_dir / "cached.mp3"
        cache_file.write_bytes(b"cached-fish-bytes")
        with (
            patch("ultron.audio.ses_motoru.fish_cache_path", return_value=cache_file),
            patch("ultron.audio.ses_motoru.match_clip", return_value=b"matched-bytes") as match,
        ):
            result = await ses_motoru._get_audio("some text")
            again = await ses_motoru._get_audio("some text")

        self.assertEqual(result, b"matched-bytes")
        self.assertEqual(again, b"matched-bytes")
        match.assert_called_once()  # second call served from the matched cache

    async def test_cached_fish_take_is_used_as_is_when_matching_is_unavailable(self):
        cache_file = self._tmp_dir / "cached2.mp3"
        cache_file.write_bytes(b"cached-fish-bytes")
        with (
            patch("ultron.audio.ses_motoru.fish_cache_path", return_value=cache_file),
            patch("ultron.audio.ses_motoru.match_clip", return_value=None),
        ):
            result = await ses_motoru._get_audio("other text")

        self.assertEqual(result, b"cached-fish-bytes")

    async def test_live_reply_is_one_request_for_the_whole_text(self):
        cache_file = self._tmp_dir / "new.mp3"
        text = "Here are the latest headlines, sir. 1. First story. 2. Second story."
        with (
            patch("ultron.audio.ses_motoru.fish_cache_path", return_value=cache_file),
            patch("ultron.audio.ses_motoru.fish_enabled", return_value=True),
            patch("ultron.audio.ses_motoru.fish_synthesize", return_value=b"live-fish-bytes") as mock_synth,
            patch("ultron.audio.ses_motoru.match_clip", return_value=b"level-matched") as match,
            patch("ultron.audio.ses_motoru._synthesize") as mock_edge_synth,
        ):
            result = await ses_motoru._get_audio(text)

        self.assertEqual(result, b"level-matched")
        mock_synth.assert_called_once_with(text)  # never split into sentences
        match.assert_called_once()
        mock_edge_synth.assert_not_called()

    async def test_matching_can_be_switched_off(self):
        cache_file = self._tmp_dir / "new3.mp3"
        with (
            patch.dict("os.environ", {"JARVIS_VOICE_MATCH": "false"}),
            patch("ultron.audio.ses_motoru.fish_cache_path", return_value=cache_file),
            patch("ultron.audio.ses_motoru.fish_enabled", return_value=True),
            patch("ultron.audio.ses_motoru.fish_synthesize", return_value=b"live-fish-bytes"),
            patch("ultron.audio.ses_motoru.match_clip") as match,
        ):
            result = await ses_motoru._get_audio("brand new dynamic text")

        self.assertEqual(result, b"live-fish-bytes")
        match.assert_not_called()

    async def test_falls_back_to_edge_tts_when_fish_synthesis_fails(self):
        cache_file = self._tmp_dir / "missing.mp3"
        with (
            patch("ultron.audio.ses_motoru.fish_cache_path", return_value=cache_file),
            patch("ultron.audio.ses_motoru.fish_enabled", return_value=True),
            patch("ultron.audio.ses_motoru.fish_synthesize", return_value=None),
            patch("ultron.audio.ses_motoru._cache_path", return_value=self._tmp_dir / "edge_cache.mp3"),
            patch("ultron.audio.ses_motoru._synthesize", return_value=b"edge-tts-bytes") as mock_edge_synth,
        ):
            result = await ses_motoru._get_audio("some text")

        self.assertEqual(result, b"edge-tts-bytes")
        mock_edge_synth.assert_called_once()

    async def test_re_recording_a_phrase_replaces_what_is_played(self):
        import os

        raw = self._tmp_dir / "take.mp3"
        raw.write_bytes(b"old-take")
        with patch("ultron.audio.ses_motoru.fish_cache_path", return_value=raw):
            first = ses_motoru._matched_cache_path("hello")
            raw.write_bytes(b"new, longer take")
            os.utime(raw, (raw.stat().st_atime, raw.stat().st_mtime + 5))
            second = ses_motoru._matched_cache_path("hello")
        self.assertNotEqual(first, second)

    async def test_falls_back_to_edge_tts_when_fish_disabled(self):
        cache_file = self._tmp_dir / "missing2.mp3"
        with (
            patch("ultron.audio.ses_motoru.fish_cache_path", return_value=cache_file),
            patch("ultron.audio.ses_motoru.fish_enabled", return_value=False),
            patch("ultron.audio.ses_motoru.fish_synthesize") as mock_synth,
            patch("ultron.audio.ses_motoru._cache_path", return_value=self._tmp_dir / "edge_cache2.mp3"),
            patch("ultron.audio.ses_motoru._synthesize", return_value=b"edge-tts-bytes") as mock_edge_synth,
        ):
            result = await ses_motoru._get_audio("some text")

        self.assertEqual(result, b"edge-tts-bytes")
        mock_synth.assert_not_called()
        mock_edge_synth.assert_called_once()


if __name__ == "__main__":
    unittest.main()
