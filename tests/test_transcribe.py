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
            "os.environ", {"XDG_CONFIG_HOME": directory, "WD_BACKEND": "gemini", "GEMINI_API_KEY": "key"},
            clear=True,
        ):
            audio = Path(directory) / "recording.wav"
            write_wav(audio)
            with patch.object(transcribe, "gemini_transcribe", side_effect=transcribe.CloudError("HTTP 429")), \
                 patch.object(transcribe, "local_transcribe", return_value="lokal") as local, \
                 patch("sys.stderr", new_callable=io.StringIO) as log:
                self.assertEqual(transcribe.transcribe(audio), ("lokal", "local"))
            local.assert_called_once_with(audio, None)
            self.assertIn("HTTP 429", log.getvalue())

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
            "os.environ", {"XDG_CONFIG_HOME": directory, "WD_BACKEND": "openai", "OPENAI_API_KEY": "key"},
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
            # bin/whisper-dictate greps for exactly this.
            self.assertIn('"auto_paste": "off"', transcribe.config_path().read_text())

    def test_shortcuts_are_shown_the_way_people_read_them(self):
        self.assertEqual(transcribe.shortcut_label("<Control><Alt>space"), "Ctrl+Alt+Space")
        self.assertEqual(transcribe.shortcut_label("<Primary><Shift>F5"), "Ctrl+Shift+F5")
        self.assertEqual(transcribe.shortcut_label(""), "")
