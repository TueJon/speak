import base64
from email import policy
from email.parser import BytesParser
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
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

    def test_gemini_through_vertex_uses_the_gcloud_token_and_project(self):
        response = {"candidates": [{"content": {"parts": [{"text": "Grüß dich."}]}}],
                    "usageMetadata": {"promptTokenCount": 113, "candidatesTokenCount": 5}}
        with patch.dict(transcribe.VERTEX, project="demo", location="us"), \
                patch.object(transcribe, "post_json", return_value=response) as post:
            self.assertEqual(transcribe.gemini_transcribe(b"audio", "token", "de", 15, ["Keycloak"]), "Grüß dich.")
        url, headers, body, timeout = post.call_args.args
        self.assertEqual(url, "https://aiplatform.us.rep.googleapis.com/v1/projects/demo/locations/us"
                              "/publishers/google/models/gemini-transcribe-1:generateContent")
        self.assertEqual(headers["Authorization"], "Bearer token")
        self.assertEqual(timeout, 15)
        parts = json.loads(body)["contents"][0]["parts"]
        self.assertEqual(base64.b64decode(parts[0]["inlineData"]["data"]), b"audio")
        self.assertEqual(parts[1]["text"], "Vocabulary: Keycloak")

    def test_vertex_project_makes_gcloud_the_gemini_key(self):
        config = {"GEMINI_VERTEX_PROJECT": "demo", "GEMINI_API_KEY": "key"}
        with patch.object(transcribe, "vertex_token", return_value="token"):
            self.assertEqual(transcribe.api_key(config, "gemini"), "token")
            self.assertEqual(transcribe.key_source(config, "gemini"), "gcloud demo")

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
            "os.environ", {"XDG_CONFIG_HOME": directory, "XDG_STATE_HOME": directory, "SPEAK_BACKEND": "gemini", "GEMINI_API_KEY": "key"},
            clear=True,
        ):
            audio = Path(directory) / "recording.wav"
            write_wav(audio)
            with patch.object(transcribe, "connect"), \
                 patch.object(transcribe, "local_model_ready", return_value=True), \
                 patch.object(transcribe, "gemini_transcribe", side_effect=transcribe.CloudError("HTTP 429")), \
                 patch.object(transcribe, "local_transcribe", return_value="lokal") as local, \
                 patch("sys.stderr", new_callable=io.StringIO) as log:
                self.assertEqual(transcribe.transcribe(audio), ("lokal", "local"))
            local.assert_called_once_with(audio, None)
            self.assertIn("HTTP 429", log.getvalue())

    def run_chain(self, results, backend="openai", seconds=1, local="lokal", model=True):
        """Transcribe with keys for every provider; `results` maps a provider to its text, its error, or a list
        of them for one call after the other. `local`: the same for the local model."""
        called = []

        def cloud(provider, *_):
            called.append(provider)
            result = results[provider]
            if isinstance(result, list):
                result = result.pop(0)
            if isinstance(result, Exception):
                raise result
            return result

        with TemporaryDirectory() as directory, patch.dict(
            "os.environ", {"XDG_CONFIG_HOME": directory, "XDG_STATE_HOME": directory, "SPEAK_BACKEND": backend,
                           **{name: "key" for name in transcribe.KEY_NAMES.values()}}, clear=True,
        ), patch.object(transcribe, "cloud_transcribe", side_effect=cloud), \
                patch.object(transcribe, "local_transcribe", side_effect=[local]), \
                patch.object(transcribe, "local_model_ready", return_value=model), \
                patch.object(transcribe.time, "sleep"), \
                patch("sys.stderr", new_callable=io.StringIO) as log:
            audio = Path(directory) / "recording.wav"
            write_wav(audio, seconds=seconds)
            return transcribe.transcribe(audio), called, log.getvalue()

    def test_next_cloud_engine_takes_over_before_the_local_model(self):
        failed = transcribe.CloudError("HTTP 500")
        result, called, log = self.run_chain({"openai": failed, "gemini": failed, "elevenlabs": "Servus."})
        self.assertEqual(result, ("Servus.", "scribe_v3"))
        self.assertEqual(called, ["openai", "gemini", "elevenlabs"])
        self.assertIn("OpenAI: HTTP 500; Gemini: HTTP 500. Used ElevenLabs.", log)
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

    def test_a_long_recording_goes_to_an_engine_that_takes_it(self):
        with TemporaryDirectory() as directory, patch.dict(
            "os.environ", {"XDG_CONFIG_HOME": directory, "XDG_STATE_HOME": directory,
                           "SPEAK_BACKEND": "openai", "OPENAI_API_KEY": "key", "SONIOX_API_KEY": "key"}, clear=True,
        ), patch.object(transcribe, "connect"), patch.object(transcribe, "openai_transcribe") as openai, \
                patch.object(transcribe, "soniox_transcribe", return_value="Lang.") as soniox, \
                patch("sys.stderr", new_callable=io.StringIO):
            audio = Path(directory) / "recording.wav"
            write_wav(audio, seconds=transcribe.MAX_SECONDS["openai"] + 1)
            self.assertEqual(transcribe.transcribe(audio), ("Lang.", "stt-async-v6"))
            openai.assert_not_called()
            self.assertGreater(soniox.call_args.args[3], 120)  # and gets the time it needs

    def test_an_unexpected_error_in_one_engine_does_not_end_the_chain(self):
        result, called, log = self.run_chain({"openai": TypeError("secret detail"), "gemini": "Servus."})
        self.assertEqual(result, ("Servus.", "gemini-transcribe-1"))
        self.assertIn("OpenAI: TypeError.", log)
        self.assertNotIn("secret detail", log)

    def test_an_empty_answer_for_a_long_clip_is_checked_by_a_second_engine(self):
        result, called, _ = self.run_chain({"openai": "", "gemini": "Doch was."}, seconds=11)
        self.assertEqual((result[0], called), ("Doch was.", ["openai", "gemini"]))
        result, called, _ = self.run_chain({"openai": "", "gemini": " "}, seconds=11)
        self.assertEqual((result[0], called), ("", ["openai", "gemini"]))
        result, called, _ = self.run_chain({"openai": ""}, seconds=2)
        self.assertEqual((result[0], called), ("", ["openai"]))

    def test_without_a_local_model_passing_errors_get_a_second_round(self):
        def overloaded():
            return transcribe.http_problem(503)
        others = dict.fromkeys(transcribe.MODELS, transcribe.CloudError("HTTP 401"))
        result, called, _ = self.run_chain({**others, "openai": [overloaded(), "Servus."]}, model=False)
        self.assertEqual((result[0], called[-1], len(called)), ("Servus.", "openai", 6))
        with self.assertRaisesRegex(transcribe.NotTranscribed, "HTTP 503.*not downloaded"):
            self.run_chain({**others, "openai": [overloaded(), overloaded()]}, model=False)

    def test_all_engines_and_the_local_model_failing_says_why(self):
        failed = dict.fromkeys(transcribe.MODELS, transcribe.CloudError("HTTP 500"))
        with self.assertRaisesRegex(transcribe.NotTranscribed, "OpenAI: HTTP 500.*no GPU"):
            self.run_chain(failed, local=ValueError("no GPU"))

    def test_a_mac_transcribes_a_file_with_whisper_cpp(self):
        with TemporaryDirectory() as directory, patch.object(transcribe, "MACOS", True), \
                patch.object(transcribe, "whisper_cli", return_value="/bin/whisper-cli"), \
                patch.object(transcribe, "ensure_whisper_model", return_value=Path("model.bin")), \
                patch.object(transcribe, "read_vocabulary", return_value=["ARCHOS"]), \
                patch.object(transcribe.subprocess, "run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = " Grüß\n dich.\n".encode()
            audio = Path(directory) / "recording.wav"
            write_wav(audio)
            self.assertEqual(transcribe.local_transcribe(audio, "de"), "Grüß dich.")
            command = run.call_args.args[0]
            self.assertTrue(command[command.index("-f") + 1].endswith(".wav"))
            self.assertEqual(command[command.index("-l") + 1], "de")
            self.assertEqual(command[command.index("--prompt") + 1], "ARCHOS")

    @unittest.skipUnless(sys.platform == "darwin", "macOS only")
    def test_discard_on_a_mac_stops_whisper_and_deletes_the_temporary_recording(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            model = root / ".local/share/speak/models" / transcribe.WHISPER_MODEL
            model.parent.mkdir(parents=True)
            model.touch()
            (root / "tmp").mkdir()
            program = root / "whisper-cli"
            program.write_text(f"#!/bin/sh\necho $$ > '{root}/pid'\nexec sleep 30\n")
            program.chmod(0o755)
            write_wav(root / "recording.wav")
            env = {"HOME": directory, "TMPDIR": str(root / "tmp"), "PATH": f"{directory}:/usr/bin:/bin"}
            running = subprocess.Popen([sys.executable, transcribe.__file__, str(root / "recording.wav")], env=env)
            deadline = time.monotonic() + 10
            while not ((root / "pid").exists() and (root / "pid").read_text().strip()) and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertEqual(len(list((root / "tmp").glob("*.wav"))), 1)
            running.terminate()
            self.assertEqual(running.wait(timeout=5), 143)
            self.assertEqual(list((root / "tmp").glob("*.wav")), [])
            with self.assertRaises(ProcessLookupError):
                os.kill(int((root / "pid").read_text()), 0)

    def test_a_damaged_whisper_model_is_never_used(self):
        with TemporaryDirectory() as directory, patch("sys.stderr", new_callable=io.StringIO), \
                patch.object(transcribe, "whisper_model_path", return_value=Path(directory) / "m.bin"), \
                patch.object(transcribe, "WHISPER_MODEL_BYTES", 4), patch.object(transcribe.subprocess, "run") as run:
            partial = Path(directory) / "m.part"
            run.side_effect = lambda *_, **__: partial.write_bytes(b"too long")
            with self.assertRaisesRegex(ValueError, "damaged"):
                transcribe.ensure_whisper_model()
            self.assertEqual((partial.exists(), (Path(directory) / "m.bin").exists()), (False, False))
            run.side_effect = lambda *_, **__: partial.write_bytes(b"good")
            self.assertEqual(transcribe.ensure_whisper_model().read_bytes(), b"good")

    def test_the_local_model_is_tried_again_on_the_cpu(self):
        with TemporaryDirectory() as directory, patch.object(transcribe, "MACOS", False), \
                patch.object(transcribe, "ask_local_model", side_effect=[ValueError("out of memory"), "lokal"]) as ask, \
                patch.object(transcribe, "local_model_ready", return_value=True), \
                patch("sys.stderr", new_callable=io.StringIO):
            audio = Path(directory) / "recording.wav"
            self.assertEqual(transcribe.local_transcribe(audio, None), "lokal")
            self.assertEqual(ask.call_args.args, (audio, None, "cpu"))

    def test_a_recording_without_a_finished_header_is_sent_with_a_correct_one(self):
        with TemporaryDirectory() as directory:
            audio = Path(directory) / "recording.wav"
            write_wav(audio)
            whole = audio.read_bytes()
            audio.write_bytes(whole[:4] + b"\xff" * 4 + whole[8:40] + b"\xff" * 4 + whole[44:])
            self.assertEqual(transcribe.wav_bytes(audio), whole)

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


class ProblemTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict("os.environ", {"XDG_STATE_HOME": self.tmp.name, "SPEAK_DESKTOP": "1"}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def test_errors_are_sorted_by_the_providers_code_not_only_the_status(self):
        # Shapes and codes as documented by the providers; the wrong-key ones as they really answered.
        for status, body, kind in (
            (429, {"error": {"code": "credit_balance_exhausted", "type": "insufficient_quota"}}, "credits"),
            (429, {"error": {"code": "project_spend_limit_exceeded", "type": "insufficient_quota"}}, "limit"),
            (429, {"error": {"code": "rate_limit_exceeded", "type": "requests"}}, "rate"),
            (503, {"error": {"code": "server_is_overloaded"}}, "down"),
            (401, {"error": {"code": "invalid_api_key", "type": "invalid_request_error"}}, "key"),
            (400, {"detail": {"type": "authentication_error", "code": "invalid_api_key"}}, "key"),
            (401, {"detail": {"status": "quota_exceeded"}}, "credits"),
            (402, {"status_code": 402, "error_type": "organization_balance_exhausted"}, "credits"),
            (402, {"status_code": 402, "error_type": "project_monthly_budget_exhausted"}, "limit"),
            (402, {"err_code": "ASR_PAYMENT_REQUIRED"}, "credits"),
            (400, {"error": {"code": 400, "status": "INVALID_ARGUMENT",
                             "details": [{"reason": "API_KEY_INVALID"}]}}, "key"),
            (429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED"}}, "rate"),
            (404, {}, "model"),
            (400, {"error": {"message": "invalid_api_key quota_exceeded"}}, ""),  # messages do not count
        ):
            with self.subTest(body=body):
                self.assertEqual(transcribe.http_problem(status, json.dumps(body).encode()).kind, kind)
        self.assertEqual(transcribe.http_problem(502, b"<html>").kind, "down")

    def test_the_message_of_an_error_reply_is_never_shown(self):
        body = json.dumps({"error": {"message": "you said: secret", "code": "you said secret"}}).encode()
        self.assertNotIn("secret", str(transcribe.http_problem(429, body)))

    def test_an_empty_balance_is_said_once_a_day_and_shown_until_it_works_again(self):
        error = transcribe.http_problem(402)
        with patch.object(transcribe, "notify") as notify:
            transcribe.note_problem("soniox", error)
            transcribe.note_problem("soniox", error)
            transcribe.note_problem("openai", transcribe.http_problem(503))
            self.assertEqual([c.args[0] for c in notify.call_args_list], ["Soniox: no credits left"])
            self.assertEqual(set(transcribe.read_problems()), {"soniox", "openai"})
            with patch.object(transcribe.time, "time", return_value=transcribe.time.time() + 90000):
                self.assertEqual(set(transcribe.read_problems()), {"soniox"})  # a hiccup is old news
                transcribe.note_problem("soniox", error)
            self.assertEqual(notify.call_count, 2)
        transcribe.clear_problem("soniox", ("key",))
        self.assertIn("soniox", transcribe.read_problems())
        transcribe.clear_problem("soniox")
        self.assertNotIn("soniox", transcribe.read_problems())

    def test_the_history_says_why_another_engine_did_it(self):
        with patch.dict("os.environ", {"XDG_CONFIG_HOME": self.tmp.name, "SPEAK_BACKEND": "openai",
                                       "OPENAI_API_KEY": "key", "GEMINI_API_KEY": "key"}), \
                patch.object(transcribe, "cloud_transcribe", side_effect=[transcribe.http_problem(402), "Servus."]), \
                patch.object(transcribe, "notify"), patch("sys.stderr", new_callable=io.StringIO):
            audio = Path(self.tmp.name) / "recording.wav"
            write_wav(audio)
            transcribe.finish(audio)
        self.assertEqual(transcribe.read_history()[0]["failed"], "OpenAI: no credits left (HTTP 402)")


class RecordingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict("os.environ", {"XDG_CONFIG_HOME": self.tmp.name, "XDG_STATE_HOME": self.tmp.name,
                                        "XDG_RUNTIME_DIR": self.tmp.name}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.dir = transcribe.recordings_dir()
        self.dir.mkdir(parents=True)

    def add(self, name, reason=None, seconds=1, age_days=0):
        path = self.dir / f"{name}.wav"
        write_wav(path, seconds=seconds)
        if reason is not None:
            path.with_suffix(".txt").write_text(reason + "\n")
        when = transcribe.time.time() - age_days * 86400
        transcribe.os.utime(path, (when, when))
        return path

    def test_retry_transcribes_the_failed_ones_and_then_deletes_them(self):
        failed, kept = self.add("a", "openai: HTTP 500"), self.add("b")
        self.add("current")
        with patch.object(transcribe, "transcribe", return_value=("Servus.", "local")):
            self.assertEqual(list(transcribe.retry()), [("a", "Servus.", None)])
        self.assertFalse(failed.exists() or failed.with_suffix(".txt").exists())
        self.assertTrue(kept.exists())
        self.assertEqual(transcribe.read_history()[0]["text"], "Servus.")

    def test_retry_keeps_the_recording_when_all_are_kept_or_it_fails_again(self):
        path = self.add("a", "openai: HTTP 500")
        with patch.object(transcribe, "transcribe", side_effect=transcribe.NotTranscribed("offline")):
            self.assertEqual(list(transcribe.retry()), [("a", None, "offline")])
        self.assertEqual([(r["clip"], r["reason"]) for r in transcribe.recordings()], [("a", "offline")])
        transcribe.save_config({"keep_recordings": "all"})
        with patch.object(transcribe, "transcribe", return_value=("Servus.", "local")):
            list(transcribe.retry("a"))
        self.assertTrue(path.exists())
        self.assertIsNone(transcribe.recordings()[0]["reason"])

    def test_retrying_all_leaves_long_recordings_for_a_single_click(self):
        transcribe.save_config({"confirm_minutes": "1"})
        self.add("long", "Long recording, waiting for your OK", seconds=61)
        with patch.object(transcribe, "transcribe", return_value=("Servus.", "local")) as engine:
            (clip, text, problem), = transcribe.retry()
            self.assertIsNone(text)
            self.assertIn("speak retry long", problem)
            engine.assert_not_called()
            self.assertEqual(list(transcribe.retry("long")), [("long", "Servus.", None)])

    def test_the_estimate_names_the_engine_that_takes_the_length(self):
        transcribe.save_config({"backend": "openai", "OPENAI_API_KEY": "x", "SONIOX_API_KEY": "x"})
        self.assertEqual(transcribe.describe(transcribe.estimate(660)), "OpenAI, about $0.05, ready in about 25 s")
        plan = transcribe.estimate(47 * 60)
        self.assertEqual((plan["provider"], round(plan["cost"], 2)), ("soniox", 0.08))
        with patch.object(transcribe, "notify"):
            transcribe.note_problem("openai", transcribe.http_problem(402))
        self.assertEqual(transcribe.estimate(660)["provider"], "soniox")
        for _ in range(3):  # own experience beats the default
            transcribe.add_usage("stt-async-v6", 100, wait=10)
        self.assertEqual(transcribe.estimate(660)["wait"], 66)
        self.assertEqual(transcribe.duration(3 * 3600 + 300), "3 h 5 min")
        transcribe.save_config({"backend": "local"})
        self.assertEqual(transcribe.describe(transcribe.estimate(660)), "On this PC, free")
        transcribe.save_config({"confirm_minutes": "0"})
        self.assertFalse(transcribe.is_long(99999))

    def test_old_recordings_go_after_the_chosen_time(self):
        for name, age in (("new", 1), ("old", 31)):
            self.add(name, "offline", age_days=age)
        transcribe.save_config({"keep_days": "0"})
        transcribe.prune_recordings()
        self.assertEqual(len(transcribe.recordings()), 2)
        transcribe.save_config({})
        transcribe.prune_recordings()
        self.assertEqual([r["clip"] for r in transcribe.recordings()], ["new"])
        self.assertEqual(len(list(self.dir.iterdir())), 2)

    def test_a_clip_name_never_leaves_the_folder(self):
        write_wav(Path(self.tmp.name) / "x.wav")
        for name in ("../x", "../../x", "", None, "current", "a/b"):
            self.assertIsNone(transcribe.clip_path(name))

    def test_the_text_is_handed_over_even_if_the_history_cannot_be_written(self):
        path, out = self.add("a"), io.StringIO()
        with patch.object(transcribe, "transcribe", return_value=("Servus.", "local")), \
                patch.object(transcribe, "add_usage", side_effect=OSError("No space left on device")), \
                patch("sys.stderr", new_callable=io.StringIO):
            self.assertEqual(transcribe.finish(path, output=out), "Servus.")
        self.assertEqual(out.getvalue(), "Servus.")

    def test_a_longer_clip_without_text_counts_as_not_transcribed(self):
        with patch.object(transcribe, "transcribe", return_value=("", "local")):
            self.assertEqual(transcribe.finish(self.add("short", seconds=2)), "")
            with self.assertRaisesRegex(transcribe.NotTranscribed, "No speech"):
                transcribe.finish(self.add("long", seconds=11))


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
