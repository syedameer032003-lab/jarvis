"""Tests for paths, event bus, settings persistence, startup registration, single-instance, and log redaction."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config.settings import JarvisSettings, SettingsManager
from core.events import EventBus, OrbState
from core.logging_setup import redact_secrets
from core.paths import get_app_paths
from core.single_instance import SingleInstanceGuard
from core.startup import InMemoryRegistryBackend, StartupManager


class TestCoreAndConfig(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["JARVIS_DATA_DIR"] = self.tmp.name
        self.paths = get_app_paths(create=True)

    def tearDown(self) -> None:
        os.environ.pop("JARVIS_DATA_DIR", None)
        self.tmp.cleanup()

    def test_paths_structure_created(self) -> None:
        for sub in (
            self.paths.config,
            self.paths.database,
            self.paths.conversations,
            self.paths.memory,
            self.paths.logs,
            self.paths.cache,
            self.paths.models,
            self.paths.backups,
            self.paths.workspace,
        ):
            self.assertTrue(sub.is_dir(), f"Expected directory to exist: {sub}")

    def test_event_bus_isolates_subscriber_failures(self) -> None:
        bus = EventBus()
        seen = []

        def broken(_ev):
            raise RuntimeError("boom")

        def healthy(ev):
            seen.append(ev.payload["state"])

        bus.subscribe("orb.state_changed", broken)
        bus.subscribe("orb.state_changed", healthy)
        bus.publish("orb.state_changed", state=OrbState.REASONING)
        self.assertEqual(seen, [OrbState.REASONING])

    def test_settings_persistence_and_validation(self) -> None:
        mgr = SettingsManager(self.paths)
        s = JarvisSettings()
        s.ai.routing_mode = "invalid_mode"
        s.ai.ollama_timeout_sec = 9999
        s.voice.speech_rate = 5.0
        mgr.save(s)

        reloaded = SettingsManager(self.paths).settings
        self.assertEqual(reloaded.ai.routing_mode, "auto")
        self.assertEqual(reloaded.ai.ollama_timeout_sec, 300)
        self.assertEqual(reloaded.voice.speech_rate, 1.8)

    def test_startup_registration_idempotent(self) -> None:
        backend = InMemoryRegistryBackend()
        mgr = StartupManager(backend=backend)
        self.assertFalse(mgr.is_enabled())

        cmd1 = mgr.enable(minimized=True, entry_script=ROOT / "main.py")
        cmd2 = mgr.enable(minimized=True, entry_script=ROOT / "main.py")
        self.assertEqual(cmd1, cmd2)
        self.assertTrue(mgr.is_enabled())
        self.assertIn("--minimized", cmd1)

        mgr.disable()
        self.assertFalse(mgr.is_enabled())

    def test_single_instance_guard(self) -> None:
        g1 = SingleInstanceGuard(app_id="JARVIS_TEST_LOCK_1")
        g2 = SingleInstanceGuard(app_id="JARVIS_TEST_LOCK_1")
        try:
            self.assertTrue(g1.acquire(lock_dir=self.paths.cache))
            self.assertFalse(g2.acquire(lock_dir=self.paths.cache))
        finally:
            g1.release()
            g2.release()

    def test_secret_redaction_in_logs(self) -> None:
        raw = "Failed calling Gemini with AIzaSyAbCdEfGhIjKlMnOpQrStUvWxYz1234 and Bearer tok_secret_987654321"
        cleaned = redact_secrets(raw)
        self.assertNotIn("AIzaSy", cleaned)
        self.assertNotIn("tok_secret_987654321", cleaned)
        self.assertIn("[REDACTED_API_KEY]", cleaned)


if __name__ == "__main__":
    unittest.main()
