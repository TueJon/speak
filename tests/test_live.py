from pathlib import Path
import json
import struct
import sys
from tempfile import TemporaryDirectory
import threading
import unittest

import numpy

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
import live  # noqa: E402

try:
    from websockets.sync.client import connect
    from websockets.sync.server import serve
except ImportError:  # the app's venv has it; the system Python may not
    serve = None


def header(size=0):
    return (b"RIFF" + struct.pack("<I", 36 + size) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16)
            + b"data" + struct.pack("<I", size))


class GrowingWavTests(unittest.TestCase):
    def test_reads_the_data_while_it_grows_and_stops_at_the_finished_length(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "rec.wav"
            reader = live.GrowingWav(path)
            self.assertEqual(reader.read(), b"")  # not there yet
            with open(path, "wb") as file:
                file.write(header())
                file.write(b"\x01\x02\x03")  # half a sample: kept for later
                file.flush()
                self.assertEqual(reader.read(), b"\x01\x02")
                file.write(b"\x04\x05")
                file.flush()
                self.assertEqual(reader.read(), b"\x03\x04")
                file.write(b"\x06TRAILER!")  # e.g. a chunk after the data
                file.seek(4)
                file.write(struct.pack("<I", 36 + 6))
                file.seek(40)
                file.write(struct.pack("<I", 6))
            self.assertEqual(reader.read(final=True), b"\x05\x06")


    def test_stays_with_its_recording_when_the_next_one_takes_the_name(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "current.wav"
            path.write_bytes(header() + b"\x01\x02")
            reader = live.GrowingWav(path)
            reader.wait(1)
            path.rename(path.with_name("current-1.wav"))
            path.write_bytes(header() + b"\x08\x09")
            self.assertEqual(reader.read(), b"\x01\x02")


class ResamplerTests(unittest.TestCase):
    def test_keeps_pitch_and_level_across_chunks(self):
        t = numpy.arange(16000) / 16000
        tone = (8000 * numpy.sin(2 * numpy.pi * 1000 * t)).astype("<i2").tobytes()
        resample = live.Resampler()
        out = b"".join(resample(tone[i:i + 3200]) for i in range(0, len(tone), 3200))
        samples = numpy.frombuffer(out, dtype="<i2").astype(float)
        self.assertEqual(len(samples), 24000)
        steady = samples[2400:-2400]
        spectrum = numpy.abs(numpy.fft.rfft(steady))
        peak = numpy.argmax(spectrum) * 24000 / len(steady)
        self.assertAlmostEqual(peak, 1000, delta=5)
        self.assertAlmostEqual(numpy.sqrt(numpy.mean(steady ** 2)), 8000 / numpy.sqrt(2), delta=300)


@unittest.skipIf(serve is None, "websockets is not installed")
class SonioxTests(unittest.TestCase):
    def test_streams_audio_and_returns_the_final_text(self):
        seen = {"bytes": 0}

        def handler(ws):
            seen["config"] = json.loads(ws.recv())
            seen["auth"] = ws.request.headers.get("Authorization")
            for message in ws:
                if isinstance(message, bytes):
                    seen["bytes"] += len(message)
                    ws.send(json.dumps({"tokens": [{"text": "Hallo", "is_final": True},
                                                   {"text": " Wel", "is_final": False}]}))
                elif message == "":
                    ws.send(json.dumps({"tokens": [], "finished": True}))
                    return
                elif json.loads(message).get("type") == "finalize":
                    ws.send(json.dumps({"tokens": [{"text": " Welt", "is_final": True},
                                                   {"text": "<fin>", "is_final": True}]}))

        with serve(handler, "127.0.0.1", 0) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            port = server.socket.getsockname()[1]
            engine = live.Soniox("secret", None, ["Kubernetes"], "stt-rt-v6")
            engine.URL = f"ws://127.0.0.1:{port}"
            engine.open(connect)
            engine.send(b"\0" * 3200)
            self.assertTrue(engine.changed.wait(2))
            self.assertEqual(engine.text, "Hallo Wel")
            engine.finish()
            self.assertTrue(engine.done.wait(2))
            self.assertIsNone(engine.error)
            self.assertEqual(engine.text, "Hallo Welt")
            engine.close()
            server.shutdown()
        self.assertEqual(seen["auth"], "Bearer secret")
        self.assertEqual(seen["bytes"], 3200)
        self.assertEqual(seen["config"]["context"], {"terms": ["Kubernetes"]})
        self.assertEqual(seen["config"]["language_hints"], ["de", "en"])


class LiveProblemTests(unittest.TestCase):
    def test_an_error_frame_names_the_problem(self):
        engine = live.Soniox("secret", None, [], "stt-rt-v6")
        engine.fail("402 organization_balance_exhausted", 402, "organization_balance_exhausted")
        self.assertEqual((engine.error.kind, str(engine.error)),
                         ("credits", "no credits left (402 organization_balance_exhausted)"))
        engine = live.OpenAI("secret", None, [], "gpt-live-transcribe")
        engine.fail("connection closed before the end")
        self.assertEqual((engine.error.kind, str(engine.error)), ("", "connection closed before the end"))


if __name__ == "__main__":
    unittest.main()
