import unittest

import numpy as np

from ultron.audio.clap_detector import ClapDetector

RATE = 16000
rng = np.random.default_rng(7)


def silence(seconds, level=0.002):
    return rng.normal(0, level, int(RATE * seconds)).astype(np.float32)


def clap(amplitude=0.4, decay=0.012, length=0.12):
    """Hand clap: broadband noise burst with a near-instant attack and fast decay."""

    t = np.arange(int(RATE * length)) / RATE
    envelope = np.exp(-t / decay)
    envelope[:16] *= np.linspace(0.2, 1, 16)  # ~1 ms attack
    return (rng.normal(0, 1, t.size) * envelope * amplitude).astype(np.float32)


def thump(amplitude=0.4, length=0.12):
    """Knock on a table: sharp but low-frequency (no high-frequency snap)."""

    t = np.arange(int(RATE * length)) / RATE
    return (np.sin(2 * np.pi * 90 * t) * np.exp(-t / 0.02) * amplitude).astype(np.float32)


def speech(seconds=2.0, amplitude=0.15):
    """Voiced syllables: harmonic tone with smooth ~4 Hz syllable envelope."""

    t = np.arange(int(RATE * seconds)) / RATE
    pitch = 130 + 20 * np.sin(2 * np.pi * 0.7 * t)
    phase = 2 * np.pi * np.cumsum(pitch) / RATE
    voiced = sum(np.sin(k * phase) / k for k in range(1, 12))
    syllables = np.clip(np.sin(2 * np.pi * 4 * t), 0, None) ** 1.5
    return (voiced / 3 * syllables * amplitude + rng.normal(0, 0.002, t.size)).astype(np.float32)


def sequence(*parts):
    return np.concatenate(parts)


def run(signal, **kwargs):
    detector = ClapDetector(RATE, **kwargs)
    for start in range(0, signal.size, 512):  # same block size as the live stream
        detector.process(signal[start : start + 512])
    return detector.fired


class DoubleClapTests(unittest.TestCase):
    def test_double_clap_fires_once(self):
        self.assertEqual(run(sequence(silence(1), clap(), silence(0.3), clap(), silence(1))), 1)

    def test_quieter_double_clap_from_across_the_room(self):
        self.assertEqual(run(sequence(silence(1), clap(0.06), silence(0.35), clap(0.05), silence(1))), 1)

    def test_single_clap_does_nothing(self):
        self.assertEqual(run(sequence(silence(1), clap(), silence(1.5))), 0)

    def test_triple_clap_and_applause_do_nothing(self):
        self.assertEqual(run(sequence(silence(1), clap(), silence(0.3), clap(), silence(0.3), clap(), silence(1))), 0)
        applause = sequence(*[part for _ in range(8) for part in (clap(0.3), silence(0.15))])
        self.assertEqual(run(sequence(silence(1), applause, silence(1))), 0)

    def test_claps_too_far_apart_do_nothing(self):
        self.assertEqual(run(sequence(silence(1), clap(), silence(1.2), clap(), silence(1))), 0)

    def test_speech_does_not_trigger(self):
        self.assertEqual(run(sequence(silence(0.5), speech(4.0), silence(0.5))), 0)

    def test_table_knocks_do_not_trigger(self):
        self.assertEqual(run(sequence(silence(1), thump(), silence(0.3), thump(), silence(1))), 0)

    def test_double_clap_still_works_over_steady_background_noise(self):
        noisy = sequence(silence(1, 0.01), clap(0.4), silence(0.3, 0.01), clap(0.4), silence(1, 0.01))
        self.assertEqual(run(noisy), 1)

    def test_drum_hits_inside_loud_music_do_not_trigger(self):
        music = speech(3.0, amplitude=0.5) + rng.normal(0, 0.05, int(RATE * 3.0)).astype(np.float32)
        music[int(RATE * 1.0) : int(RATE * 1.0) + 1920] += clap(0.35)
        music[int(RATE * 1.3) : int(RATE * 1.3) + 1920] += clap(0.35)
        self.assertEqual(run(sequence(silence(0.5), music, silence(0.2))), 0)

    def test_cooldown_prevents_immediate_retrigger(self):
        double = sequence(clap(), silence(0.3), clap(), silence(0.8))
        self.assertEqual(run(sequence(silence(1), double, double, silence(1))), 1)

    def test_callback_is_called(self):
        calls = []
        signal = sequence(silence(1), clap(), silence(0.3), clap(), silence(1))
        run(signal, on_double_clap=lambda: calls.append(1))
        self.assertEqual(calls, [1])


class ArmingTests(unittest.TestCase):
    def test_disarmed_detector_ignores_claps(self):
        detector = ClapDetector(RATE)
        detector.armed.clear()  # window minimized / in the tray
        signal = sequence(silence(1), clap(), silence(0.3), clap(), silence(1))
        for start in range(0, signal.size, 512):
            detector.process(signal[start : start + 512])
        self.assertEqual(detector.fired, 0)

    def test_rearming_works_again(self):
        detector = ClapDetector(RATE)
        detector.armed.clear()
        signal = sequence(silence(1), clap(), silence(0.3), clap(), silence(1))
        for start in range(0, signal.size, 512):
            detector.process(signal[start : start + 512])
        detector.armed.set()
        for start in range(0, signal.size, 512):
            detector.process(signal[start : start + 512])
        self.assertEqual(detector.fired, 1)

    def test_int16_blocks_from_the_microphone_are_accepted(self):
        signal = sequence(silence(1), clap(), silence(0.3), clap(), silence(1))
        pcm = (np.clip(signal, -1, 1) * 32767).astype(np.int16)
        detector = ClapDetector(RATE)
        for start in range(0, pcm.size, 512):
            detector.process(pcm[start : start + 512])
        self.assertEqual(detector.fired, 1)


if __name__ == "__main__":
    unittest.main()
