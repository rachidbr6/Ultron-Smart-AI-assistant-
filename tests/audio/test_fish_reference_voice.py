import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import msgpack

from ultron.audio import fish_tts

ENV = {"FISH_AUDIO_API_KEY": "key", "FISH_AUDIO_VOICE_ID": "voice-ref-test"}


class GreetingReferenceVoiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        fish_tts._reference_cache.clear()
        self.addCleanup(fish_tts._reference_cache.clear)
        patcher = patch.object(fish_tts, "fish_cache_path", side_effect=lambda text: self.tmp / f"{abs(hash(text))}.mp3")
        patcher.start()
        self.addCleanup(patcher.stop)

    def _write_references(self, count):
        for text in fish_tts.REFERENCE_TEXTS[:count]:
            fish_tts.fish_cache_path(text).write_bytes(f"audio:{text}".encode())

    @patch("ultron.audio.fish_tts.requests.post")
    def test_live_speech_clones_the_chosen_voice_takes(self, mock_post):
        self._write_references(len(fish_tts.REFERENCE_TEXTS))
        mock_post.return_value = MagicMock(status_code=200, content=b"cloned-mp3")

        with patch.dict("os.environ", ENV):
            result = fish_tts.synthesize("Here are the latest headlines, sir.")

        self.assertEqual(result, b"cloned-mp3")
        _, kwargs = mock_post.call_args
        self.assertEqual(kwargs["headers"]["Content-Type"], "application/msgpack")
        body = msgpack.unpackb(kwargs["data"], raw=False)
        self.assertEqual(body["text"], "Here are the latest headlines, sir.")
        self.assertNotIn("reference_id", body)
        self.assertEqual([ref["text"] for ref in body["references"]], list(fish_tts.REFERENCE_TEXTS))
        self.assertEqual(body["references"][0]["audio"], f"audio:{fish_tts.REFERENCE_TEXTS[0]}".encode())
        self.assertEqual(body["temperature"], 0.45)
        self.assertTrue(body["condition_on_previous_chunks"])

    @patch("ultron.audio.fish_tts.requests.post")
    def test_falls_back_to_voice_model_when_reference_request_fails(self, mock_post):
        self._write_references(len(fish_tts.REFERENCE_TEXTS))
        mock_post.side_effect = [MagicMock(status_code=500, content=b""), MagicMock(status_code=200, content=b"voice-id-mp3")]

        with patch.dict("os.environ", ENV):
            result = fish_tts.synthesize("hello")

        self.assertEqual(result, b"voice-id-mp3")
        self.assertEqual(mock_post.call_args.kwargs["json"]["reference_id"], "voice-ref-test")

    @patch("ultron.audio.fish_tts.requests.post")
    def test_too_few_greeting_takes_uses_voice_model(self, mock_post):
        self._write_references(2)
        mock_post.return_value = MagicMock(status_code=200, content=b"voice-id-mp3")

        with patch.dict("os.environ", ENV):
            fish_tts.synthesize("hello")

        self.assertEqual(mock_post.call_count, 1)
        self.assertIn("json", mock_post.call_args.kwargs)

    @patch("ultron.audio.fish_tts.requests.post")
    def test_reference_mode_can_be_switched_off(self, mock_post):
        self._write_references(len(fish_tts.REFERENCE_TEXTS))
        mock_post.return_value = MagicMock(status_code=200, content=b"voice-id-mp3")

        with patch.dict("os.environ", {**ENV, "JARVIS_FISH_REFERENCE_MODE": "voice_id"}):
            fish_tts.synthesize("hello")

        self.assertIn("json", mock_post.call_args.kwargs)


if __name__ == "__main__":
    unittest.main()
