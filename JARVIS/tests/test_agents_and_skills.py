"""Tests for tool validation, agent orchestration, cancellation, developer skill, and knowledge."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agents.developer_skill import DeveloperIntelligenceSkill
from agents.orchestrator import AgentOrchestrator, PlannedStep
from agents.tooling import ToolDefinition, ToolRegistry
from automation.scheduler import AutomationScheduler
from computer.windows_tools import DesktopToolSuite
from config.settings import SecuritySettings
from core.events import EventBus
from core.paths import get_app_paths
from integrations.registry import IntegrationRegistry
from knowledge.research import read_document
from memory.database import JarvisDatabase
from memory.manager import MemoryManager
from security.permissions import PermissionLevel, PermissionManager


class TestAgentsAndSkills(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["JARVIS_DATA_DIR"] = self.tmp.name
        self.paths = get_app_paths(create=True)
        self.db = JarvisDatabase(self.paths)
        self.mem = MemoryManager(self.db)
        self.bus = EventBus()
        self.perms = PermissionManager(SecuritySettings(), self.paths.workspace)
        self.registry = ToolRegistry(self.perms, self.mem)
        self.desktop = DesktopToolSuite(self.paths)

        self.registry.register(
            ToolDefinition(
                tool_id="create_file",
                description="Create a workspace file",
                input_schema={
                    "required": ["path"],
                    "properties": {
                        "path": {"type": "string"},
                        "content": {"type": "string"},
                        "overwrite": {"type": "boolean"},
                    },
                },
                permission_level=PermissionLevel.STANDARD,
                handler=self.desktop.create_file,
            )
        )
        self.registry.register(
            ToolDefinition(
                tool_id="read_file",
                description="Read a file",
                input_schema={
                    "required": ["path"],
                    "properties": {"path": {"type": "string"}},
                },
                permission_level=PermissionLevel.READ_ONLY,
                handler=self.desktop.read_file,
            )
        )

    def tearDown(self) -> None:
        self.db.close()
        os.environ.pop("JARVIS_DATA_DIR", None)
        self.tmp.cleanup()

    def test_tool_schema_validation_and_audit(self) -> None:
        bad = self.registry.invoke("create_file", {})
        self.assertFalse(bad.success)
        self.assertEqual(bad.decision, "INVALID_ARGS")

        target = str(self.paths.workspace / "hello.txt")
        good = self.registry.invoke("create_file", {"path": target, "content": "Hello JARVIS"})
        self.assertTrue(good.success)
        self.assertTrue(good.verified)
        self.assertGreaterEqual(len(self.mem.list_audit_logs()), 2)

    def test_orchestrator_execution_and_cancellation(self) -> None:
        orch = AgentOrchestrator(self.registry, self.mem, self.bus)
        target = str(self.paths.workspace / "plan_note.txt")
        task = orch.create_task(
            "Create and verify note",
            [
                PlannedStep(1, "create_file", {"path": target, "content": "Verified content"}, "Write note"),
                PlannedStep(2, "read_file", {"path": target}, "Read back note"),
            ],
        )
        completed = orch.execute_task(task)
        self.assertEqual(completed.status, "completed")
        self.assertTrue(all(s.verified for s in completed.steps))

        cancel_task = orch.create_task(
            "Cancelled job",
            [PlannedStep(1, "read_file", {"path": target}, "Read note")],
        )
        self.assertTrue(orch.cancel_task(cancel_task.task_id))
        after = orch.execute_task(cancel_task)
        self.assertEqual(after.status, "cancelled")

    def test_developer_skill_inspection_and_url_validation(self) -> None:
        skill = DeveloperIntelligenceSkill(self.paths)
        self.assertTrue(skill.validate_github_url("https://github.com/octocat/Hello-World"))
        self.assertFalse(skill.validate_github_url("http://evil.example.com/repo.git"))

        sample_android = self.paths.workspace / "repos" / "demo_android"
        (sample_android / "app").mkdir(parents=True, exist_ok=True)
        (sample_android / "gradlew.bat").write_text("@echo off", encoding="utf-8")
        (sample_android / "app" / "build.gradle").write_text("// gradle", encoding="utf-8")

        insp = skill.inspect_project(str(sample_android))
        self.assertTrue(insp.is_android)
        self.assertEqual(insp.build_system, "Gradle")

    def test_knowledge_and_scheduler_and_integrations(self) -> None:
        doc = self.paths.workspace / "spec.txt"
        doc.write_text("Project JARVIS spec", encoding="utf-8")
        item = read_document(doc)
        self.assertEqual(item.trust_level, "local_verified")
        self.assertIn("Project JARVIS spec", item.content)

        sched = AutomationScheduler(self.db)
        job = sched.add_job("Daily Check", 60, "health_check", {"scope": "ollama"})
        self.assertEqual(len(sched.list_jobs()), 1)
        self.assertEqual(sched.list_jobs()[0].id, job.id)

        reg = IntegrationRegistry()
        descs = reg.discover()
        self.assertTrue(any(d.integration_id == "github" for d in descs))

    def test_controller_apply_settings_and_commands_regression(self) -> None:
        from copy import deepcopy
        from config.settings import JarvisSettings
        from core.assistant import JarvisController
        from core.startup import InMemoryRegistryBackend, StartupManager
        from voice.pipeline import resample_pcm16_mono

        ctrl = JarvisController(self.paths, startup_manager=StartupManager(InMemoryRegistryBackend()))
        ctrl.credentials._use_keyring = False
        try:
            updated = deepcopy(ctrl.settings)
            updated.ai.routing_mode = "cloud"
            updated.ai.gemini_model = "gemini-2.5-flash"
            ctrl.apply_settings(updated, gemini_api_key="AIzaTestRegressionKey123456")

            self.assertIsInstance(ctrl.settings, JarvisSettings)
            self.assertEqual(ctrl.settings.ai.routing_mode, "cloud")
            self.assertEqual(ctrl.gemini.get_api_key(), "AIzaTestRegressionKey123456")

            events = []
            ctrl.bus.subscribe("conversation.completed", lambda e: events.append(e.payload))
            ctrl._process_turn("system status", None, False, None, False)
            self.assertEqual(len(events), 1)
            self.assertIn("System status:", events[0]["content"])

            # Verify 48kHz -> 16kHz resampling shrinks byte count by ~3x
            import struct

            pcm_48k = struct.pack("<480h", *([1200] * 480))
            pcm_16k = resample_pcm16_mono(pcm_48k, 48000, 16000)
            self.assertEqual(len(pcm_16k), 320)

            # Empty search_files query works (fixes 50% diagnostic task failure)
            sf_res = ctrl.registry.invoke("search_files", {"query": ""})
            self.assertTrue(sf_res.success)

            # Polite natural-language commands execute deterministically
            events.clear()
            ctrl._process_turn("Hey Jarvis, please create folder demo_check", None, False, None, False)
            self.assertEqual(len(events), 1)
            self.assertIn("Directory ready", events[0]["content"])

            # Ollama model selection persists cleanly
            ctrl.set_ollama_model("llama3.2:3b")
            self.assertEqual(ctrl.settings.ai.ollama_model, "llama3.2:3b")

            # Stale invalid Gemini model heals automatically
            bad_cfg = deepcopy(ctrl.settings)
            bad_cfg.ai.gemini_model = "gemini-3.5-flash"
            ctrl.apply_settings(bad_cfg)
            self.assertEqual(ctrl.settings.ai.gemini_model, "gemini-2.5-flash")

            # LLM [[TOOL:...]] directive runs through ToolRegistry
            cleaned, reports = ctrl._run_llm_tool_directives(
                'Checking windows now.\n[[TOOL:list_windows|{}]]'
            )
            self.assertEqual(cleaned, "Checking windows now.")
            self.assertEqual(len(reports), 1)
            self.assertIn("Verified OK", reports[0])

            # Multi-step autonomous tool loop chains create_file -> read_file -> final verified reply
            from intelligence.router import RoutingDecision
            from intelligence.base import StreamChunk

            round_counter = {"n": 0}

            def _fake_stream_response(messages, system_prompt="", explicit_provider=None):
                round_counter["n"] += 1
                dec = RoutingDecision("mock", "mock-1", "test", False)
                if round_counter["n"] == 1:
                    chunks = [StreamChunk(text='[[TOOL:create_file|{"path":"chain.txt","content":"alpha-42","overwrite":true}]]', provider="mock", model="mock-1", done=True)]
                elif round_counter["n"] == 2:
                    self.assertIn("[VERIFIED TOOL RESULTS]", messages[-1].content)
                    chunks = [StreamChunk(text='[[TOOL:read_file|{"path":"chain.txt"}]]', provider="mock", model="mock-1", done=True)]
                else:
                    self.assertIn("alpha-42", messages[-1].content)
                    chunks = [StreamChunk(text="Created and verified chain.txt containing alpha-42.", provider="mock", model="mock-1", done=True)]
                return dec, iter(chunks)

            orig_stream = ctrl.router.stream_response
            ctrl.router.stream_response = _fake_stream_response  # type: ignore[method-assign]
            try:
                events.clear()
                ctrl._process_turn("Create chain.txt and verify its contents", None, False, None, False)
                self.assertEqual(round_counter["n"], 3)
                self.assertEqual(events[-1]["content"], "Created and verified chain.txt containing alpha-42.")
            finally:
                ctrl.router.stream_response = orig_stream  # type: ignore[method-assign]

            # Expanded tools: move_or_rename, organize_files, delete_file, list_processes, network_status, remember/recall, set_timer
            org_dir = ctrl.paths.workspace / "messy"
            org_dir.mkdir(exist_ok=True)
            (org_dir / "note.txt").write_text("hi", encoding="utf-8")
            (org_dir / "pic.png").write_bytes(b"png")
            org_res = ctrl.registry.invoke("organize_files", {"directory": str(org_dir)})
            self.assertTrue(org_res.success)
            self.assertEqual(org_res.output["moved_files"], 2)
            self.assertTrue((org_dir / "Documents" / "note.txt").exists())

            mv_res = ctrl.registry.invoke("move_or_rename", {"path": "messy/Documents/note.txt", "destination": "messy/Documents/note2.txt"})
            self.assertTrue(mv_res.success)
            del_res = ctrl.registry.invoke("delete_file", {"path": "messy/Documents/note2.txt"})
            self.assertTrue(del_res.success)

            # Shortcut 'downloads' triggers approval check under workspace_only_writes=True
            dl_check = ctrl.permissions.evaluate_tool("organize_files", PermissionLevel.STANDARD, {"directory": "downloads"})
            self.assertEqual(dl_check.decision.value, "REQUIRE_APPROVAL")

            proc_res = ctrl.registry.invoke("list_processes", {"limit": 5, "sort_by": "memory"})
            self.assertTrue(proc_res.success)
            self.assertGreaterEqual(len(proc_res.output["top"]), 1)

            net_res = ctrl.registry.invoke("network_status", {})
            self.assertTrue(net_res.success)
            self.assertIn("local_ip", net_res.output)

            mem_res = ctrl.registry.invoke("remember_fact", {"fact": "User prefers dark cyan HUD"})
            self.assertTrue(mem_res.success)
            rec_res = ctrl.registry.invoke("recall_memory", {"query": "cyan HUD"})
            self.assertTrue(rec_res.success)
            self.assertGreaterEqual(rec_res.output["count"], 1)

            timer_res = ctrl.registry.invoke("set_timer", {"seconds": 60, "message": "Check build"})
            self.assertTrue(timer_res.success)

            # Siri voice stop vs interrupt while speaking
            stopped_events = []
            ctrl.bus.subscribe("voice.mode_stopped", lambda e: stopped_events.append(e))
            ctrl.voice_pipeline._listening_event.set()
            ctrl.synthesizer.is_speaking = lambda: True  # type: ignore[method-assign]
            ctrl._handle_voice_transcript("stop")
            # Interrupts speech while staying in listening mode
            self.assertTrue(ctrl.voice_pipeline.is_listening())
            self.assertEqual(len(stopped_events), 0)

            ctrl.synthesizer.is_speaking = lambda: False  # type: ignore[method-assign]
            ctrl._handle_voice_transcript("stop listening")
            self.assertFalse(ctrl.voice_pipeline.is_listening())
            self.assertEqual(len(stopped_events), 1)

            # Phase 1: hardware_vitals, autonomy profiles, soft-delete & auto screen vision
            for expected_tool in (
                "inspect_screen",
                "ocr_screen",
                "list_ui_elements",
                "click_ui_element",
                "mouse_action",
                "snap_window",
                "switch_virtual_desktop",
                "toggle_system_setting",
                "bluetooth_devices",
                "empty_recycle_bin",
                "hardware_vitals",
            ):
                self.assertIsNotNone(ctrl.registry.get(expected_tool))

            hv = ctrl.registry.invoke("hardware_vitals", {})
            self.assertTrue(hv.success)
            self.assertIn("disk_free_gb", hv.output)

            # Autonomy mode policy tests: safe vs god_mode
            cfg_safe = deepcopy(ctrl.settings)
            cfg_safe.security.autonomy_mode = "safe"
            ctrl.apply_settings(cfg_safe)
            self.assertEqual(
                ctrl.permissions.evaluate_tool("open_application", PermissionLevel.STANDARD, {"app_name": "notepad"}).decision.value,
                "REQUIRE_APPROVAL",
            )

            cfg_god = deepcopy(ctrl.settings)
            cfg_god.security.autonomy_mode = "god_mode"
            ctrl.apply_settings(cfg_god)
            self.assertEqual(
                ctrl.permissions.evaluate_tool("organize_files", PermissionLevel.STANDARD, {"directory": "downloads"}).decision.value,
                "ALLOW",
            )
            self.assertEqual(
                ctrl.permissions.evaluate_tool("empty_recycle_bin", PermissionLevel.APPROVAL_REQUIRED, {}).decision.value,
                "REQUIRE_APPROVAL",
            )
            self.assertEqual(
                ctrl.permissions.evaluate_tool("delete_file", PermissionLevel.STANDARD, {"path": "x.txt", "permanent": True}).decision.value,
                "REQUIRE_APPROVAL",
            )
            self.assertEqual(
                ctrl.permissions.evaluate_tool("run_powershell", PermissionLevel.APPROVAL_REQUIRED, {"command": "format c:"}).decision.value,
                "DENY",
            )

            # Auto screen vision capture attaches live PNG bytes on screen-reading questions
            import core.assistant as assistant_mod
            from perception.screen import ScreenCaptureResult
            from intelligence.router import RoutingDecision
            from intelligence.base import StreamChunk

            fake_shot = self.paths.cache / "screenshots" / "fake_screen.png"
            fake_shot.parent.mkdir(parents=True, exist_ok=True)
            fake_shot.write_bytes(b"\x89PNG\r\n\x1a\nMOCKPNG")
            orig_cap = assistant_mod.capture_screenshot
            orig_stream2 = ctrl.router.stream_response
            captured_msgs = []

            def _fake_cap(out_dir, monitor_index=1):
                return ScreenCaptureResult(fake_shot, 1920, 1080, b"\x89PNG\r\n\x1a\nMOCKPNG")

            def _fake_vision_stream(messages, system_prompt="", explicit_provider=None):
                captured_msgs.extend(messages)
                return RoutingDecision("mock", "vision-1", "vision test", False), iter(
                    [StreamChunk(text="I see VS Code open on your screen.", provider="mock", model="vision-1", done=True)]
                )

            assistant_mod.capture_screenshot = _fake_cap  # type: ignore[assignment]
            ctrl.router.stream_response = _fake_vision_stream  # type: ignore[method-assign]
            try:
                events.clear()
                ctrl._generation_cancel.clear()
                ctrl._process_turn("What is on my screen right now?", None, False, None, False)
                self.assertEqual(captured_msgs[-1].image_bytes, b"\x89PNG\r\n\x1a\nMOCKPNG")
                self.assertIn("Active window:", captured_msgs[-1].content)
                self.assertEqual(events[-1]["content"], "I see VS Code open on your screen.")
            finally:
                assistant_mod.capture_screenshot = orig_cap  # type: ignore[assignment]
                ctrl.router.stream_response = orig_stream2  # type: ignore[method-assign]
        finally:
            ctrl.shutdown()


if __name__ == "__main__":
    unittest.main()
