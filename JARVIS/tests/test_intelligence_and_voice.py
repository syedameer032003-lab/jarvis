"""Tests for Ollama discovery/streaming, hybrid routing, VAD, and interruptible TTS queue."""
from __future__ import annotations

import json
import os
import struct
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config.settings import AISettings
from core.paths import get_app_paths
from intelligence.base import ChatMessage
from intelligence.gemini_provider import GeminiProvider
from intelligence.ollama_provider import OllamaProvider
from intelligence.router import HybridRouter
from security.credentials import CredentialStore
from voice.tts import SpeechSynthesizer
from voice.vad import VoiceActivityDetector


class _MockOllamaHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/api/tags":
            body = json.dumps(
                {"models": [{"name": "nomic-embed-text:latest"}, {"name": "qwen2.5:7b"}]}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        _ = self.rfile.read(length)
        if self.path == "/api/chat":
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.end_headers()
            lines = [
                json.dumps({"message": {"content": "Systems "}, "done": False}),
                json.dumps({"message": {"content": "nominal."}, "done": True}),
            ]
            for line in lines:
                self.wfile.write((line + "\n").encode("utf-8"))
        elif self.path == "/api/generate":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

    def log_message(self, format, *args) -> None:  # noqa: A002
        return


class TestIntelligenceAndVoice(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["JARVIS_DATA_DIR"] = self.tmp.name
        self.paths = get_app_paths(create=True)
        self.server = HTTPServer(("127.0.0.1", 0), _MockOllamaHandler)
        self.port = self.server.server_port
        self.srv_thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.srv_thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        os.environ.pop("JARVIS_DATA_DIR", None)
        self.tmp.cleanup()

    def test_ollama_discovery_streaming_and_unload(self) -> None:
        provider = OllamaProvider(base_url=f"http://127.0.0.1:{self.port}")
        health = provider.health_check()
        self.assertTrue(health.available)
        # Should skip embedding model and choose qwen2.5:7b
        self.assertEqual(health.active_model, "qwen2.5:7b")

        chunks = list(provider.stream_chat([ChatMessage(role="user", content="Status report")]))
        full_text = "".join(c.text for c in chunks)
        self.assertEqual(full_text, "Systems nominal.")
        self.assertTrue(provider.unload_model("qwen2.5:7b"))

    def test_ollama_prefers_chat_over_translate_and_router_fallbacks(self) -> None:
        provider = OllamaProvider(base_url=f"http://127.0.0.1:{self.port}")
        provider.list_models = lambda: ["nomic-embed-text:latest", "sarvam-translate:latest", "llama3.2:3b"]  # type: ignore[method-assign]
        self.assertEqual(provider.select_best_model(), "llama3.2:3b")

        # Verify HybridRouter auto-falls back from broken Gemini to healthy Ollama
        ollama = OllamaProvider(base_url=f"http://127.0.0.1:{self.port}")
        creds = CredentialStore(self.paths, use_keyring=False)
        creds.set_secret("gemini_api_key", "AIzaFakeKeyForFallbackTest")
        gemini = GeminiProvider(credentials=creds)
        gemini.has_network = lambda timeout=1.5: True  # type: ignore[method-assign]
        gemini.stream_chat = lambda **_kw: iter(())  # type: ignore[method-assign]

        def _failing_gemini(**_kw):
            raise RuntimeError("503 UNAVAILABLE")
            yield  # pragma: no cover

        gemini.stream_chat = _failing_gemini  # type: ignore[method-assign]
        router = HybridRouter(AISettings(routing_mode="auto"), ollama, gemini)
        _dec, stream = router.stream_response([ChatMessage(role="user", content="architecture deep dive")])
        out = "".join(c.text for c in stream)
        self.assertEqual(out, "Systems nominal.")

    def test_hybrid_router_privacy_and_local_first(self) -> None:
        ollama = OllamaProvider(base_url=f"http://127.0.0.1:{self.port}")
        creds = CredentialStore(self.paths, use_keyring=False)
        gemini = GeminiProvider(credentials=creds)
        router = HybridRouter(AISettings(), ollama, gemini)

        # Normal prompt routes local-first
        d1 = router.decide("Summarize my schedule for today")
        self.assertEqual(d1.provider_name, "ollama")

        # Sensitive prompt cannot route to cloud even if requested when allow_cloud_for_private=False
        with self.assertRaises(PermissionError):
            router.decide("Read my local password file", explicit_provider="cloud")

    def test_vad_detects_speech_and_end_of_utterance(self) -> None:
        vad = VoiceActivityDetector(threshold=0.02, min_speech_frames=2, end_silence_frames=3)
        silence = struct.pack("<320h", *([0] * 320))
        speech = struct.pack("<320h", *([8000, -8000] * 160))

        self.assertEqual(vad.process_frame(silence)[:2], (False, False))
        self.assertEqual(vad.process_frame(speech)[:2], (True, False))
        self.assertEqual(vad.process_frame(speech)[:2], (True, False))
        self.assertTrue(vad.state.speech_active)

        vad.process_frame(silence)
        vad.process_frame(silence)
        _, finished, _ = vad.process_frame(silence)
        self.assertTrue(finished)

    def test_tts_interruption_clears_queue(self) -> None:
        tts = SpeechSynthesizer(self.paths)
        tts._synthesize_and_play = lambda _text: threading.Event().wait(0.2)  # type: ignore[method-assign]
        tts.speak("First sentence. Second sentence. Third sentence.")
        tts.interrupt()
        self.assertTrue(tts._queue.empty())
        tts.stop()

    def test_continuous_voice_pipeline_echo_guard_and_wake_word(self) -> None:
        import time
        from config.settings import VoiceSettings
        from core.events import EventBus
        from voice.pipeline import VoicePipeline

        vs = VoiceSettings()
        self.assertTrue(vs.continuous_listening)
        self.assertEqual(vs.wake_word, "jarvis")
        self.assertFalse(vs.wake_word_required)

        bus = EventBus()
        heard: list[str] = []

        class _FakeRecognizer:
            def __init__(self) -> None:
                self.replies = ["open notepad", "stop listening"]

            def transcribe_pcm16(self, _pcm, sample_rate=16000, on_status=None) -> str:
                return self.replies.pop(0) if self.replies else ""

        tts = SpeechSynthesizer(self.paths)
        pipe = VoicePipeline(vs, bus, _FakeRecognizer(), tts, heard.append)  # type: ignore[arg-type]
        pipe.vad = VoiceActivityDetector(threshold=0.02, min_speech_frames=2, end_silence_frames=3)
        pipe._listening_event.set()

        silence = struct.pack("<320h", *([0] * 320))
        speaker_bleed = struct.pack("<320h", *([1200, -1200] * 160))
        speech = struct.pack("<320h", *([8000, -8000] * 160))

        # Suppress moderate speaker-bleed frames while JARVIS is speaking (RMS ~0.037 < barge threshold 0.09)
        pipe.on_tts_state(True)
        for _ in range(5):
            pipe.process_pcm_frame(speaker_bleed)
        self.assertEqual(len(pipe._audio_buffer), 0)
        pipe.on_tts_state(False)
        pipe._last_tts_end = time.monotonic() - 1.0  # Skip post-TTS cooldown in unit test

        # Utterance 1 completes AND keeps _listening_event active for Utterance 2
        for _ in range(12):
            pipe.process_pcm_frame(speech)
        for _ in range(5):
            pipe.process_pcm_frame(silence)
        time.sleep(0.1)
        self.assertTrue(pipe.is_listening())

        # Utterance 2 works without restarting mic
        for _ in range(12):
            pipe.process_pcm_frame(speech)
        for _ in range(5):
            pipe.process_pcm_frame(silence)
        time.sleep(0.1)
        self.assertEqual(heard, ["open notepad", "stop listening"])

        # Wake word filter skips unrelated chatter unless wake word or stop command
        vs.wake_word_required = True
        self.assertFalse(pipe._passes_wake_word("what time is it"))
        self.assertTrue(pipe._passes_wake_word("hey jarvis what time is it"))
        self.assertTrue(pipe._passes_wake_word("stop listening"))
        tts.stop()


if __name__ == "__main__":
    unittest.main()
