import base64
from email import policy
from email.parser import BytesParser
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import wave

import transcribe


def write_wav(path, level=3000, seconds=1):
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(16000)
        file.writeframes(level.to_bytes(2, "little", signed=True) * (16000 * seconds))


class CloudTranscriptionTests(unittest.TestCase):
    def test_gemini_sends_inline_audio_and_reads_model_text(self):
        response = {
            "status": "completed",
            "steps": [
                {"type": "thought", "content": [{"type": "text", "text": "hidden"}]},
                {"type": "model_output", "content": [{"type": "text", "text": "Grüß dich."}]},
            ],
        }
        with patch.object(transcribe, "post_json", return_value=response) as post:
            self.assertEqual(transcribe.gemini_transcribe(b"audio", "key", "de", 15, ["Keycloak"]), "Grüß dich.")
        url, headers, body, timeout = post.call_args.args
        self.assertTrue(url.endswith("/v1beta/interactions"))
        self.assertEqual(headers["x-goog-api-key"], "key")
        self.assertEqual(headers["Api-Revision"], "2026-05-20")
        self.assertEqual(timeout, 15)
        payload = json.loads(body)
        self.assertEqual(payload["model"], "gemini-transcribe-1")
        self.assertFalse(payload["store"])
        self.assertEqual(payload["generation_config"]["transcription_config"]["language_codes"], ["de"])
        self.assertEqual(payload["generation_config"]["transcription_config"]["custom_vocabulary"], ["Keycloak"])
        self.assertEqual(base64.b64decode(payload["input"][0]["data"]), b"audio")

    def test_openai_sends_audio_and_language_as_multipart(self):
        with patch.object(transcribe, "post_json", return_value={"text": "Servus."}) as post:
            self.assertEqual(transcribe.openai_transcribe(b"audio", "key", None, 15, ["Pull Request"]), "Servus.")
        url, headers, body, _ = post.call_args.args
        self.assertTrue(url.endswith("/v1/audio/transcriptions"))
        self.assertEqual(headers["Authorization"], "Bearer key")
        message = BytesParser(policy=policy.default).parsebytes(
            f'Content-Type: {headers["Content-Type"]}\r\n\r\n'.encode() + body
        )
        parts = [(part.get_param("name", header="Content-Disposition"), part) for part in message.iter_parts()]
        fields = dict(parts)
        self.assertEqual([p.get_content() for name, p in parts if name == "languages[]"], ["de", "en"])
        self.assertEqual(fields["model"].get_content(), "gpt-transcribe")
        self.assertEqual(fields["keywords[]"].get_content(), "Pull Request")
        self.assertEqual(fields["file"].get_payload(decode=True), b"audio")

    def test_cloud_failure_uses_the_same_recording_locally(self):
        with TemporaryDirectory() as directory, patch.dict(
            "os.environ", {"XDG_CONFIG_HOME": directory, "SPEAK_BACKEND": "gemini", "GEMINI_API_KEY": "key"},
            clear=True,
        ):
            audio = Path(directory) / "recording.wav"
            write_wav(audio)
            with patch.object(transcribe, "connect"), \
                 patch.object(transcribe, "gemini_transcribe", side_effect=transcribe.CloudError("HTTP 429")), \
                 patch.object(transcribe, "local_transcribe", return_value="lokal") as local, \
                 patch("sys.stderr", new_callable=io.StringIO) as log:
                self.assertEqual(transcribe.transcribe(audio), ("lokal", "local"))
            local.assert_called_once_with(audio, None)
            self.assertIn("HTTP 429", log.getvalue())

    def run_chain(self, results, backend="openai"):
        """Transcribe with keys for every provider; `results` maps a provider to its text or error."""
        called = []

        def cloud(provider, *_):
            called.append(provider)
            if isinstance(results[provider], Exception):
                raise results[provider]
            return results[provider]

        with TemporaryDirectory() as directory, patch.dict(
            "os.environ", {"XDG_CONFIG_HOME": directory, "SPEAK_BACKEND": backend,
                           **{name: "key" for name in transcribe.KEY_NAMES.values()}}, clear=True,
        ), patch.object(transcribe, "cloud_transcribe", side_effect=cloud), \
                patch.object(transcribe, "local_transcribe", return_value="lokal"), \
                patch("sys.stderr", new_callable=io.StringIO) as log:
            audio = Path(directory) / "recording.wav"
            write_wav(audio)
            return transcribe.transcribe(audio), called, log.getvalue()

    def test_next_cloud_engine_takes_over_before_the_local_model(self):
        failed = transcribe.CloudError("HTTP 500")
        result, called, log = self.run_chain({"openai": failed, "gemini": failed, "elevenlabs": "Servus."})
        self.assertEqual(result, ("Servus.", "scribe_v3"))
        self.assertEqual(called, ["openai", "gemini", "elevenlabs"])
        self.assertIn("openai: HTTP 500; gemini: HTTP 500. Used elevenlabs.", log)
        result, called, _ = self.run_chain(dict.fromkeys(transcribe.MODELS, failed), backend="soniox")
        self.assertEqual(result, ("lokal", "local"))
        self.assertEqual(called, ["soniox", "openai", "gemini", "elevenlabs", "deepgram"])

    def test_offline_goes_local_after_two_providers(self):
        offline = transcribe.Unreachable("no connection (No route to host)")
        result, called, log = self.run_chain(dict.fromkeys(transcribe.MODELS, offline))
        self.assertEqual(result, ("lokal", "local"))
        self.assertEqual(called, ["openai", "gemini"])
        self.assertIn("No route to host", log)

    def test_local_choice_never_uses_the_cloud(self):
        result, called, _ = self.run_chain({}, backend="local")
        self.assertEqual((result, called), (("lokal", "local"), []))

    def test_a_momentary_dropout_is_retried_once(self):
        dropout = OSError(113, "No route to host")
        with patch.object(transcribe.time, "sleep"), \
                patch.object(transcribe.socket, "create_connection") as create:
            create.side_effect = [dropout, create.return_value]
            transcribe.connect("openai")
            create.side_effect = [dropout, dropout]
            with self.assertRaisesRegex(transcribe.Unreachable, "No route to host"):
                transcribe.connect("openai")

    def test_soniox_deletes_the_recording_even_after_a_failure(self):
        calls = []

        def post(url, headers, body, timeout, method="POST"):
            path = url.removeprefix("https://api.soniox.com/v1/")
            calls.append((method, path))
            return {"files": {"id": "f"}, "transcriptions": {"id": "t"}}.get(path, {"status": "error"})

        with patch.object(transcribe, "post_json", side_effect=post):
            with self.assertRaises(transcribe.CloudError):
                transcribe.soniox_transcribe(b"audio", "key", None, 15, ["Keycloak"])
        self.assertEqual(calls[-2:], [("DELETE", "transcriptions/t"), ("DELETE", "files/f")])

    def test_elevenlabs_skips_terms_it_would_reject(self):
        with patch.object(transcribe, "post_json", return_value={"text": "Servus."}) as post:
            transcribe.elevenlabs_transcribe(b"audio", "key", None, 15, ["Keycloak", "x" * 51, "a b c d e f"])
        body = post.call_args.args[2]
        self.assertEqual(body.count(b'name="keyterms"'), 1)
        self.assertIn(b'name="secondary_language_codes"\r\n\r\nen', body)

    def test_default_stays_local_even_with_a_cloud_key(self):
        with TemporaryDirectory() as directory, patch.dict(
            "os.environ", {"XDG_CONFIG_HOME": directory, "OPENAI_API_KEY": "key"}, clear=True,
        ), patch.object(transcribe, "local_transcribe", return_value="lokal") as local:
            audio = Path(directory) / "recording.wav"
            write_wav(audio)
            self.assertEqual(transcribe.transcribe(audio), ("lokal", "local"))
            local.assert_called_once_with(audio, None)

    def test_configure_saves_key_and_provider_with_private_permissions(self):
        with TemporaryDirectory() as directory, patch.dict(
            "os.environ", {"XDG_CONFIG_HOME": directory}, clear=True,
        ), patch("sys.stdin.isatty", return_value=True), patch.object(
            transcribe, "getpass", return_value="test-key",
        ), patch("sys.stdout", new_callable=io.StringIO):
            transcribe.configure("gemini")
            self.assertEqual(transcribe.config_path().stat().st_mode & 0o777, 0o600)
            self.assertEqual(transcribe.read_config(), {"backend": "gemini", "GEMINI_API_KEY": "test-key"})
            transcribe.configure("local")
            self.assertEqual(transcribe.read_config()["backend"], "local")

    def test_silence_is_not_transcribed(self):
        with TemporaryDirectory() as directory, patch.dict(
            "os.environ", {"XDG_CONFIG_HOME": directory}, clear=True,
        ), patch.object(transcribe, "local_transcribe") as local:
            audio = Path(directory) / "recording.wav"
            write_wav(audio, level=5)
            self.assertEqual(transcribe.transcribe(audio), ("", "silence"))
            local.assert_not_called()

    def test_long_recordings_stay_local(self):
        with TemporaryDirectory() as directory, patch.dict(
            "os.environ", {"XDG_CONFIG_HOME": directory, "SPEAK_BACKEND": "openai", "OPENAI_API_KEY": "key"},
            clear=True,
        ), patch.object(transcribe, "openai_transcribe") as cloud, \
                patch.object(transcribe, "local_transcribe", return_value="lokal"), \
                patch("sys.stderr", new_callable=io.StringIO):
            audio = Path(directory) / "recording.wav"
            write_wav(audio, seconds=transcribe.CLOUD_MAX_SECONDS + 1)
            self.assertEqual(transcribe.transcribe(audio), ("lokal", "local"))
            cloud.assert_not_called()

    def test_key_can_come_from_a_referenced_env_file(self):
        with TemporaryDirectory() as directory, patch.dict("os.environ", {}, clear=True):
            source = Path(directory) / "keys.env"
            source.write_text("# keys\nOTHER=1\nexport OPENAI_API_KEY='from-file'\n")
            self.assertEqual(transcribe.api_key({"OPENAI_API_KEY_FILE": str(source)}, "openai"), "from-file")
            self.assertIsNone(transcribe.api_key({"OPENAI_API_KEY_FILE": "/missing"}, "openai"))

    def test_history_is_private_and_bounded(self):
        with TemporaryDirectory() as directory, patch.dict(
            "os.environ", {"XDG_STATE_HOME": directory}, clear=True,
        ), patch.object(transcribe, "HISTORY_ENTRIES", 3):
            for number in range(5):
                transcribe.add_history(f"Text {number}", "local", 0.5)
            self.assertEqual([e["text"] for e in transcribe.read_history()], ["Text 2", "Text 3", "Text 4"])
            self.assertEqual(transcribe.history_path().stat().st_mode & 0o777, 0o600)

    def test_auto_paste_is_on_until_switched_off_and_keeps_other_settings(self):
        with TemporaryDirectory() as directory, patch.dict(
            "os.environ", {"XDG_CONFIG_HOME": directory}, clear=True,
        ):
            self.assertTrue(transcribe.auto_paste())
            transcribe.save_config({"backend": "openai"})
            transcribe.set_auto_paste(False)
            self.assertFalse(transcribe.auto_paste())
            self.assertEqual(transcribe.read_config()["backend"], "openai")
            # bin/speak greps for exactly this.
            self.assertIn('"auto_paste": "off"', transcribe.config_path().read_text())

    def test_mute_others_is_on_until_switched_off(self):
        with TemporaryDirectory() as directory, patch.dict(
            "os.environ", {"XDG_CONFIG_HOME": directory}, clear=True,
        ):
            self.assertTrue(transcribe.mute_others())
            transcribe.set_auto_paste(False)
            transcribe.set_mute_others(False)
            self.assertFalse(transcribe.mute_others())
            self.assertFalse(transcribe.auto_paste())
            # bin/speak greps for exactly this.
            self.assertIn('"mute_others": "off"', transcribe.config_path().read_text())

    def test_shortcuts_are_shown_the_way_people_read_them(self):
        self.assertEqual(transcribe.shortcut_label("<Control><Alt>space"), "Ctrl+Alt+Space")
        self.assertEqual(transcribe.shortcut_label("<Primary><Shift>F5"), "Ctrl+Shift+F5")
        self.assertEqual(transcribe.shortcut_label(""), "")


class UsageLogTests(unittest.TestCase):
    def test_usage_keeps_counts_and_provider_figures_but_no_text(self):
        with TemporaryDirectory() as directory, patch.dict("os.environ", {"XDG_STATE_HOME": directory}):
            transcribe.add_usage("gpt-transcribe", 60.0, text="Hallo Welt, wie geht's", wait=1.234,
                                 fallback=True, reported={"billed_seconds": 60})
            transcribe.add_usage("gemini-transcribe-1", 30.0, mode="live", text="",
                                 reported={"input_tokens": 750, "output_tokens": 90})
            first, second = transcribe.read_usage()
            raw = (Path(directory) / "speak" / "usage.jsonl").read_text()
        self.assertNotIn("Hallo", raw)
        self.assertEqual((first["words"], first["chars"], first["wait_seconds"], first["fallback"],
                          first["billed_seconds"]), (4, 22, 1.23, True, 60))
        self.assertAlmostEqual(transcribe.cost(first), 0.0045)
        self.assertEqual((second["mode"], second["input_tokens"], second["output_tokens"]), ("live", 750, 90))
        self.assertNotIn("fallback", second)

    def test_openai_reports_billed_seconds(self):
        reply = {"text": "Hallo", "usage": {"type": "duration", "seconds": 15}}
        with patch.object(transcribe, "post_json", return_value=reply):
            self.assertEqual(transcribe.openai_transcribe(b"x", "key", None, 5), "Hallo")
        self.assertEqual(transcribe.LAST_USAGE, {"billed_seconds": 15})
