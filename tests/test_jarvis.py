"""Comprehensive test suite for JARVIS 3-mode resilience, voice, memory, and automation."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from fastapi.testclient import TestClient

from assistant.automation import WindowsAutomation
from assistant.brain import (
    MODE_BACKUP,
    MODE_LOCAL,
    MODE_ONLINE,
    JarvisBrain,
    LocalKnowledgeEngine,
)
from assistant.commands import CommandRouter
from assistant.listener import VoiceListener, list_input_devices
from assistant.memory import MemoryManager
from assistant.voice import VOICE_PROFILES, VoiceEngine, list_output_devices
from backend.api import JarvisWebService, create_api_router
from config import JarvisConfig, load_config
from server import create_app


class TestMemoryAndProfile(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "test_memory.db"

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_restart_preserves_govind_kumar_profile(self) -> None:
        mem1 = MemoryManager(self.db_path)
        self.assertEqual(mem1.get_user_name(), "Govind Kumar")
        self.assertEqual(mem1.get_preference("education"), "B.Tech student")
        self.assertIn("Bansal Institute", mem1.get_preference("college") or "")
        self.assertIn("AIML", mem1.get_preference("branch") or "")
        self.assertEqual(mem1.get_preference("career_interest"), "AI/ML Developer")

        tid = mem1.add_task("Practice Python lists")
        nid = mem1.add_note("Interview", "Revise linked lists")
        mem1.add_message("user", "Aaj mujhe Python padhana", language="hinglish")
        mem1.add_message("assistant", "Bilkul Govind!", language="hinglish")

        mem2 = MemoryManager(self.db_path)
        self.assertEqual(mem2.get_user_name(), "Govind Kumar")
        self.assertEqual(len(mem2.get_tasks(status="pending")), 1)
        self.assertEqual(mem2.get_notes()[0]["id"], nid)
        self.assertEqual(len(mem2.get_recent_messages(10)), 2)

        self.assertTrue(mem2.update_task(tid, status="completed"))
        self.assertTrue(mem2.delete_task(tid))
        self.assertTrue(mem2.delete_note(nid))
        self.assertEqual(mem2.clear_conversations(), 2)


class TestThreeModeAIResilience(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "brain.db"
        self.mem = MemoryManager(self.db_path)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_online_ai_mode_and_dedup(self) -> None:
        brain = JarvisBrain(memory=self.mem, api_key="test-key", model="gemini-3.5-flash-lite", max_history_messages=4)
        self.assertEqual(brain.get_mode(), MODE_ONLINE)

        mock_resp = MagicMock()
        mock_resp.text = "Hello Govind Kumar! Ready to help."
        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = mock_resp
        brain._client = mock_client

        r1 = brain.think("How does attention work?", language="en")
        r2 = brain.think("How does attention work?", language="en")
        self.assertEqual(r1, r2)
        self.assertEqual(mock_client.models.generate_content.call_count, 1)
        self.assertEqual(brain.get_mode(), MODE_ONLINE)

    def test_daily_429_switches_to_backup_ai_without_retrying(self) -> None:
        brain = JarvisBrain(
            memory=self.mem,
            api_key="gemini-key",
            model="gemini-3.5-flash-lite",
            backup_api_key="gsk_test_backup_key",
            backup_model="llama-3.3-70b-versatile",
            max_retries=2,
            base_backoff_seconds=0.05,
        )

        class DailyQuota429(Exception):
            code = 429
            status = "RESOURCE_EXHAUSTED"
            message = "Generate content requests per day limit exceeded on Free Tier. Please retry in 56m23s."

        mock_client = MagicMock()
        mock_client.models.generate_content.side_effect = DailyQuota429("daily quota")
        brain._client = mock_client

        backup_http_resp = MagicMock()
        backup_http_resp.status_code = 200
        backup_http_resp.json.return_value = {
            "choices": [{"message": {"content": "Recursion is when a function calls itself."}}]
        }

        with patch("assistant.brain.requests.post", return_value=backup_http_resp) as mock_post:
            r1 = brain.think("Explain recursion", language="en")
            self.assertEqual(brain.get_mode(), MODE_BACKUP)
            self.assertEqual(mock_client.models.generate_content.call_count, 1)  # Did NOT retry daily 429
            self.assertIn("Switching to Backup AI", r1)
            self.assertIn("Recursion is when a function calls itself.", r1)

            # Second turn stays directly in BACKUP AI without retrying Gemini or repeating switch notice
            r2 = brain.think("Explain dynamic programming", language="en")
            self.assertEqual(mock_client.models.generate_content.call_count, 1)
            self.assertEqual(mock_post.call_count, 2)
            self.assertNotIn("Switching to Backup AI", r2)

    def test_all_cloud_unavailable_switches_to_local_mode(self) -> None:
        brain = JarvisBrain(
            memory=self.mem,
            api_key="gemini-key",
            model="gemini-3.5-flash-lite",
            backup_api_key="",
            max_retries=2,
            base_backoff_seconds=0.05,
        )

        class DailyQuota429(Exception):
            code = 429
            status = "RESOURCE_EXHAUSTED"
            message = "Generate content requests per day limit exceeded on Free Tier."

        mock_client = MagicMock()
        mock_client.models.generate_content.side_effect = DailyQuota429("daily quota")
        brain._client = mock_client

        # Turn 1: transitions ONLINE AI -> LOCAL MODE with spoken explanation + offline DSA answer
        r1 = brain.think("Explain binary search", language="en")
        self.assertEqual(brain.get_mode(), MODE_LOCAL)
        self.assertIn("Switching to Local Mode", r1)
        self.assertIn("[Local Mode - Offline Reference]", r1)
        self.assertIn("O(log n)", r1)

        # Turn 2: stays in LOCAL MODE, does NOT repeat "wait" or "quota exhausted"
        r2 = brain.think("What is a Python tuple?", language="en")
        self.assertEqual(mock_client.models.generate_content.call_count, 1)
        self.assertNotIn("wait", r2.lower())
        self.assertNotIn("quota", r2.lower())
        self.assertIn("[Local Mode - Offline Reference]", r2)

        # Turn 3: Local math & profile
        r3 = brain.think("What is 15 percent of 200?", language="en")
        self.assertIn("30", r3)
        r4 = brain.think("Where is my college?", language="en")
        self.assertIn("Bansal Institute of Science and Technology, Bhopal", r4)

    def test_transient_429_retries_once_then_recovers(self) -> None:
        brain = JarvisBrain(
            memory=self.mem,
            api_key="test-key",
            model="gemini-3.5-flash-lite",
            max_retries=1,
            base_backoff_seconds=0.02,
        )

        class Transient429(Exception):
            code = 429
            status = "RESOURCE_EXHAUSTED"
            message = "Rate limit exceeded, retry in 0.02s"

        mock_resp = MagicMock()
        mock_resp.text = "Recovered cleanly!"
        mock_client = MagicMock()
        mock_client.models.generate_content.side_effect = [Transient429("429"), mock_resp]
        brain._client = mock_client

        reply = brain.think("Test retry", language="en")
        self.assertEqual(reply, "Recovered cleanly!")
        self.assertEqual(brain.get_mode(), MODE_ONLINE)


class TestListenerAndLocalCalculator(unittest.TestCase):
    def test_calculator_expressions(self) -> None:
        self.assertIn("100", LocalKnowledgeEngine.try_math("what is 25 times 4") or "")
        self.assertIn("12", LocalKnowledgeEngine.try_math("square root of 144") or "")
        self.assertIn("30", LocalKnowledgeEngine.try_math("15 percent of 200") or "")
        self.assertIn("42", LocalKnowledgeEngine.try_math("calculate 50 minus 8") or "")

    def test_wake_word_stutter_echo_and_dedup(self) -> None:
        seen: list[tuple[str, str]] = []
        listener = VoiceListener(
            wake_words=("hey jarvis", "jarvis"),
            time_since_tts=lambda: 0.8,
            get_last_tts_text=lambda: "Hello Govind Kumar! Welcome back.",
        )
        listener.callbacks.on_transcript = lambda t, l: seen.append((t, l))

        self.assertEqual(VoiceListener.clean_transcript_stutter("hello hello hello"), "hello")
        self.assertTrue(listener._is_speaker_echo("hello Govind"))
        self.assertFalse(listener._is_speaker_echo("ruko pehle example do"))

        self.assertEqual(VoiceListener.detect_spoken_language("Aaj mujhe Python padhana."), "hinglish")
        self.assertEqual(VoiceListener.detect_spoken_language("आज की तारीख क्या है"), "hi")
        self.assertEqual(VoiceListener.detect_spoken_language("Explain linked lists"), "en")

        listener._emit_transcript("explain binary search", "en")
        listener._emit_transcript("explain binary search", "en")
        self.assertEqual(len(seen), 1)

    def test_audio_and_config(self) -> None:
        cfg = load_config()
        self.assertIn(cfg.voice_profile, VOICE_PROFILES)
        self.assertGreaterEqual(len(list_input_devices()), 1)
        self.assertGreaterEqual(len(list_output_devices()), 1)


class TestRouterOfflineCommands(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "router.db"
        self.mem = MemoryManager(self.db_path)
        self.brain = JarvisBrain(memory=self.mem, api_key="")
        self.auto = WindowsAutomation(approved_scripts_dir=PROJECT_ROOT / "scripts")
        self.router = CommandRouter(memory=self.mem, brain=self.brain, automation=self.auto)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_local_mode_commands_and_script_confirmation(self) -> None:
        self.assertEqual(self.brain.get_mode(), MODE_LOCAL)
        r_time = self.router.handle("What time is it?")
        self.assertIn("current time is", r_time.text)

        r_sys = self.router.handle("System status")
        self.assertIn("CPU usage", r_sys.text)

        r_calc = self.router.handle("calculate 25 * 4 + 10")
        self.assertIn("110", r_calc.text)

        r_dsa = self.router.handle("Explain linked list in Python")
        self.assertIn("[Local Mode - Offline Reference]", r_dsa.text)

        r1 = self.router.handle("Run script hello_jarvis.py")
        self.assertTrue(r1.requires_confirmation)
        r2 = self.router.handle("yes")
        self.assertIn("Executed `hello_jarvis.py` successfully", r2.text)


class TestFastAPIWebBackend(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "web_memory.db"
        cfg = JarvisConfig(
            gemini_api_key="",
            gemini_model="gemini-3.5-flash-lite",
            database_path=self.db_path,
        )
        self.service = JarvisWebService(cfg=cfg)
        from fastapi import FastAPI
        app = FastAPI()
        app.include_router(create_api_router(self.service))
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_health_chat_memory_and_web_open_endpoints(self) -> None:
        h = self.client.get("/api/health")
        self.assertEqual(h.status_code, 200)
        h_json = h.json()
        self.assertEqual(h_json["status"], "ok")
        self.assertEqual(h_json["user_name"], "Govind Kumar")
        self.assertEqual(h_json["mode"], MODE_LOCAL)

        # Calculator & DSA in web API
        c1 = self.client.post("/api/chat", json={"message": "What is 15 percent of 200?", "language": "en"})
        self.assertEqual(c1.status_code, 200)
        self.assertIn("30", c1.json()["reply"])

        c2 = self.client.post("/api/chat", json={"message": "Open YouTube", "language": "en"})
        self.assertEqual(c2.status_code, 200)
        self.assertEqual(c2.json()["open_url"], "https://www.youtube.com")

        # Memory CRUD endpoints
        t_add = self.client.post("/api/memory/tasks", json={"title": "Test mobile PWA"})
        self.assertEqual(t_add.status_code, 200)
        tid = t_add.json()["id"]
        m_get = self.client.get("/api/memory")
        self.assertEqual(m_get.status_code, 200)
        self.assertTrue(any(t["id"] == tid for t in m_get.json()["tasks"]))
        self.assertEqual(self.client.delete(f"/api/memory/tasks/{tid}").status_code, 200)

    def test_full_app_serves_pwa_files(self) -> None:
        app = create_app()
        client = TestClient(app)
        self.assertEqual(client.get("/").status_code, 200)
        self.assertEqual(client.get("/manifest.json").status_code, 200)
        self.assertEqual(client.get("/sw.js").status_code, 200)
        self.assertEqual(client.get("/styles.css").status_code, 200)
        self.assertEqual(client.get("/app.js").status_code, 200)


if __name__ == "__main__":
    unittest.main()
