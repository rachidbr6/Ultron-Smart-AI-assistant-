import unittest

import numpy as np

from ultron.audio import voice_match as vm

RATE = 24000


def _voice(f0: float, seconds: float = 1.0, amplitude: float = 6000.0) -> np.ndarray:
    """A buzzy harmonic tone - close enough to a voiced vowel for pitch tests."""

    t = np.arange(int(RATE * seconds)) / RATE
    signal = sum(np.sin(2 * np.pi * f0 * k * t) / k for k in range(1, 8))
    return (signal / np.max(np.abs(signal)) * amplitude).astype(np.float32)


class PitchEstimationTests(unittest.TestCase):
    def test_estimates_deep_and_high_voices(self):
        for f0 in (110.0, 140.0, 190.0):
            self.assertAlmostEqual(vm.estimate_pitch(_voice(f0), RATE), f0, delta=f0 * 0.04)

    def test_silence_has_no_pitch(self):
        self.assertIsNone(vm.estimate_pitch(np.zeros(RATE, dtype=np.float32), RATE))


class LoudnessMatchingTests(unittest.TestCase):
    profile = vm.VoiceProfile(pitch_hz=139.0, rms=0.12)

    def test_quiet_take_is_brought_to_greeting_level_without_changing_pitch(self):
        quiet = _voice(170.0, amplitude=4000.0)
        matched = vm.match_loudness(quiet, self.profile)
        self.assertAlmostEqual(vm.rms_level(matched), 0.12, delta=0.02)
        self.assertAlmostEqual(vm.estimate_pitch(matched, RATE), 170.0, delta=7.0)

    def test_never_clips(self):
        loud = _voice(140.0, amplitude=30000.0)
        matched = vm.match_loudness(loud, vm.VoiceProfile(139.0, 0.9))
        self.assertLessEqual(float(np.max(np.abs(matched))), 32000.0)

    def test_match_clip_round_trips_wav(self):
        wav = vm.to_wav_bytes(_voice(150.0, amplitude=3000.0), RATE)
        samples, rate = vm.decode_audio(vm.match_clip(wav, self.profile))
        self.assertEqual(rate, RATE)
        self.assertAlmostEqual(vm.rms_level(samples), 0.12, delta=0.02)

    def test_undecodable_audio_returns_none(self):
        self.assertIsNone(vm.match_clip(b"RIFF-not-really-a-wav", self.profile))


if __name__ == "__main__":
    unittest.main()
