from pathlib import Path
import sys
import unittest

try:
    import numpy
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import listen
except ImportError:
    numpy = None


@unittest.skipIf(numpy is None, "needs numpy")
class ListenerTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.listener = listen.Listener(self.now)

    def play(self, seconds, rms=0, offset=0):
        """Feed noise in the real read rhythm; return when the warning first showed, or None."""
        rng, first = numpy.random.default_rng(1), None
        for _ in range(round(seconds / listen.POLL)):
            self.now += listen.POLL
            noise = rng.normal(offset, rms, round(listen.RATE * listen.POLL))
            self.listener.feed(noise.astype("<i2").tobytes(), self.now)
            if self.listener.silent(self.now) and first is None:
                first = self.now
        return first

    def test_muted_microphone_warns_quickly(self):
        self.assertEqual(self.play(10), listen.DEAD_SECONDS)

    def test_recorder_without_any_data_warns(self):
        self.assertFalse(self.listener.silent(1.9))
        self.assertTrue(self.listener.silent(2.0))

    def test_room_noise_without_speech_warns_later(self):
        self.assertEqual(self.play(10, rms=40), listen.QUIET_SECONDS)

    def test_constant_offset_is_not_speech(self):
        self.assertEqual(self.play(10, offset=900), listen.QUIET_SECONDS)

    def test_speech_never_warns_and_pauses_are_fine(self):
        self.assertIsNone(self.play(3, rms=700))
        self.assertIsNone(self.play(60, rms=40))
        self.assertIsNone(self.play(listen.LOST_SECONDS - 1))
        self.assertIsNone(self.play(1, rms=700))

    def test_quiet_speaker_counts(self):
        self.assertIsNone(self.play(10, rms=150))

    def test_a_click_is_not_speech(self):
        click = numpy.zeros(3200, "<i2")
        click[::2] = 5000
        click[1600:] = 0
        self.listener.feed(click.tobytes(), self.now)
        self.assertIsNotNone(self.play(6))

    def test_warning_ends_with_speech_and_returns_after_a_late_mute(self):
        self.play(4)
        self.assertTrue(self.listener.silent(self.now))
        self.play(1, rms=700)
        self.assertFalse(self.listener.silent(self.now))
        start = self.now
        self.assertEqual(self.play(12) - start, listen.LOST_SECONDS)


if __name__ == "__main__":
    unittest.main()
