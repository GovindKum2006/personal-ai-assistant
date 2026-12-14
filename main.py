"""Entry point for the JARVIS Personal AI Assistant.

Wires together configuration, SQLite personal memory (with Govind's permanent
identity), Google Gemini AI brain, Windows automation, real-time VAD listener
with barge-in interruption, interruptible text-to-speech, and the CustomTkinter GUI.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Ensure project root is on sys.path when launched from any working directory
PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from assistant.automation import WindowsAutomation
from assistant.brain import JarvisBrain
from assistant.commands import CommandRouter
from assistant.listener import ListenerCallbacks, VoiceListener
from assistant.memory import MemoryManager
from assistant.voice import VoiceEngine
from config import load_config
from gui.dashboard import JarvisDashboard


def main() -> None:
    """Initialize all JARVIS subsystems and launch the voice-first GUI."""
    cfg = load_config()

    memory = MemoryManager(db_path=cfg.database_path)
    brain = JarvisBrain(
        memory=memory,
        api_key=cfg.gemini_api_key,
        model=cfg.gemini_model,
        backup_api_key=cfg.backup_ai_api_key,
        backup_base_url=cfg.backup_ai_base_url,
        backup_model=cfg.backup_ai_model,
        max_history_messages=cfg.max_history_messages,
    )
    automation = WindowsAutomation(approved_scripts_dir=cfg.scripts_dir)
    router = CommandRouter(memory=memory, brain=brain, automation=automation)

    voice = VoiceEngine(
        rate=cfg.voice_rate,
        volume=cfg.voice_volume,
        voice_profile=cfg.voice_profile,
    )
    listener = VoiceListener(
        wake_words=cfg.wake_words,
        language=cfg.default_language,
        listen_timeout=cfg.listen_timeout,
        phrase_time_limit=cfg.phrase_time_limit,
        ambient_noise_duration=cfg.ambient_noise_duration,
        pause_threshold=cfg.pause_threshold,
        is_tts_speaking=voice.is_speaking,
        tts_elapsed=voice.speaking_elapsed,
        time_since_tts=voice.time_since_last_speech,
        get_last_tts_text=voice.get_last_spoken_text,
    )

    icon_path = cfg.assets_dir / "jarvis_icon.png"
    app = JarvisDashboard(
        memory=memory,
        router=router,
        voice=voice,
        listener=listener,
        model_name=cfg.gemini_model,
        icon_path=icon_path if icon_path.exists() else None,
        auto_start_voice=True,
    )

    # Wire real-time audio/barge-in/voice callbacks into thread-safe GUI hooks
    listener.callbacks = ListenerCallbacks(
        on_transcript=app.on_listener_transcript,
        on_status=app.on_listener_status,
        on_audio_level=app.on_listener_audio_level,
        on_barge_in=app.on_barge_in,
        on_error=app.on_listener_error,
    )
    voice.on_speaking_change = app.on_speaking_change
    voice.on_speaking_level = app.on_listener_audio_level
    voice.on_error = lambda msg: app._safe_ui(lambda: app._append_chat_bubble("assistant", msg))

    app.mainloop()


if __name__ == "__main__":
    main()
