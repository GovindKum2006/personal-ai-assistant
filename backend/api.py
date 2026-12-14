"""FastAPI REST API routes for the JARVIS Mobile & Web PWA.

Reuses the existing MemoryManager (SQLite), JarvisBrain (ONLINE AI / BACKUP AI /
LOCAL MODE), CommandRouter, and edge-tts female neural voice synthesis without
exposing API keys to the client.
"""

from __future__ import annotations

import os
import platform
import re
from pathlib import Path
from typing import Literal
from urllib.parse import quote_plus

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from assistant.automation import WindowsAutomation
from assistant.brain import JarvisBrain
from assistant.commands import CommandRouter
from assistant.listener import VoiceListener
from assistant.memory import MemoryManager
from assistant.voice import VoiceEngine
from config import JarvisConfig, load_config

try:
    import edge_tts
except ImportError:  # pragma: no cover
    edge_tts = None


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    language: Literal["auto", "en", "hi", "hinglish"] = "auto"


class ChatResponse(BaseModel):
    reply: str
    language: str
    mode: str
    user_name: str
    requires_confirmation: bool = False
    confirmation_prompt: str = ""
    open_url: str | None = None
    api_error: str = ""


class ConfirmRequest(BaseModel):
    confirm: bool
    language: str = "auto"


class TTSRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2500)
    language: str = "auto"
    voice_profile: str = "auto"
    rate: int = Field(default=175, ge=110, le=260)


class PreferencePayload(BaseModel):
    key: str = Field(..., min_length=1, max_length=60)
    value: str = Field(..., min_length=1, max_length=500)


class TaskPayload(BaseModel):
    title: str = Field(..., min_length=1, max_length=300)
    due_time: str = ""


class TaskUpdatePayload(BaseModel):
    title: str | None = None
    due_time: str | None = None
    status: Literal["pending", "completed"] | None = None


class NotePayload(BaseModel):
    title: str = Field(default="Note", max_length=120)
    content: str = Field(..., min_length=1, max_length=2000)


class JarvisWebService:
    """Holds singleton JARVIS core services for FastAPI."""

    def __init__(self, cfg: JarvisConfig | None = None) -> None:
        self.cfg = cfg or load_config()
        db_override = os.getenv("JARVIS_DB_PATH", "").strip()
        db_path = Path(db_override) if db_override else self.cfg.database_path

        self.memory = MemoryManager(db_path=db_path)
        self.brain = JarvisBrain(
            memory=self.memory,
            api_key=self.cfg.gemini_api_key,
            model=self.cfg.gemini_model,
            backup_api_key=self.cfg.backup_ai_api_key,
            backup_base_url=self.cfg.backup_ai_base_url,
            backup_model=self.cfg.backup_ai_model,
            max_history_messages=self.cfg.max_history_messages,
        )
        self.automation = WindowsAutomation(approved_scripts_dir=self.cfg.scripts_dir)
        self.router = CommandRouter(memory=self.memory, brain=self.brain, automation=self.automation)
        self.is_windows = platform.system() == "Windows"

    def detect_web_open_url(self, text: str) -> tuple[str | None, str | None]:
        """Return (url, spoken_reply) for browser-open or search requests."""
        raw = text.strip()
        yt_match = re.match(r"^(?:search\s+youtube\s+for|play\s+on\s+youtube|youtube\s+search)\s+(.+)$", raw, re.IGNORECASE)
        if yt_match:
            q = yt_match.group(1).strip()
            return f"https://www.youtube.com/results?search_query={quote_plus(q)}", f"Searching YouTube for {q}."

        google_match = re.match(r"^(?:search\s+google\s+for|google\s+search|search\s+web\s+for)\s+(.+)$", raw, re.IGNORECASE)
        if google_match:
            q = google_match.group(1).strip()
            return f"https://www.google.com/search?q={quote_plus(q)}", f"Searching Google for {q}."

        open_match = re.match(r"^(?:open|launch|start)\s+(.+)$", raw, re.IGNORECASE)
        if open_match:
            target = open_match.group(1).strip().strip(".")
            lower = target.lower()
            if lower in WindowsAutomation.WEBSITES:
                return WindowsAutomation.WEBSITES[lower], f"Opening {target.title()}."
            if "." in target and " " not in target:
                url = target if target.startswith(("http://", "https://")) else f"https://{target}"
                return url, f"Opening {url}."
        return None, None

    def is_windows_only_command(self, text: str) -> bool:
        lowered = text.lower().strip(" .!?")
        if any(k in lowered for k in ("screenshot", "show desktop", "minimize all", "lock screen", "lock laptop", "shutdown", "restart computer", "sleep computer")):
            return True
        if re.search(r"\bvolume\b|\bmute\b|\bunmute\b", lowered):
            return True
        if re.match(r"^(?:open|launch|start|close|quit|kill)\s+", lowered):
            url, _ = self.detect_web_open_url(text)
            return url is None
        return False

    def handle_chat(self, message: str, language: str = "auto") -> ChatResponse:
        clean = message.strip()
        if not clean:
            raise HTTPException(status_code=400, detail="Message cannot be empty.")

        detected_lang = language if language in ("en", "hi", "hinglish") else VoiceListener.detect_spoken_language(clean)
        user_name = self.memory.get_user_name() or "Govind Kumar"

        # 1. Browser-open / web search actions work directly on mobile & desktop browsers
        open_url, web_reply = self.detect_web_open_url(clean)
        if open_url and web_reply:
            self.memory.add_message("user", clean, language=detected_lang)
            self.memory.add_message("assistant", web_reply, language=detected_lang)
            return ChatResponse(
                reply=web_reply,
                language=detected_lang,
                mode=self.brain.get_mode(),
                user_name=user_name,
                open_url=open_url,
                api_error=self.brain.last_api_error,
            )

        # 2. Honest guard when running in Linux cloud for Windows-desktop-only commands
        if not self.is_windows and self.is_windows_only_command(clean):
            msg = (
                f"{user_name}, desktop hardware controls like opening Windows apps, volume, or screenshots "
                "are only available when running JARVIS locally on your Windows laptop."
            )
            self.memory.add_message("user", clean, language=detected_lang)
            self.memory.add_message("assistant", msg, language=detected_lang)
            return ChatResponse(
                reply=msg,
                language=detected_lang,
                mode=self.brain.get_mode(),
                user_name=user_name,
                api_error=self.brain.last_api_error,
            )

        # 3. Normal CommandRouter pipeline (Identity, Memory, Date/Time, Math, 3-Mode AI)
        result = self.router.handle(clean, language=detected_lang)
        return ChatResponse(
            reply=result.text,
            language=result.language,
            mode=self.brain.get_mode(),
            user_name=self.memory.get_user_name() or "Govind Kumar",
            requires_confirmation=result.requires_confirmation,
            confirmation_prompt=result.confirmation_prompt,
            api_error=self.brain.last_api_error,
        )


def create_api_router(service: JarvisWebService) -> APIRouter:
    router = APIRouter(prefix="/api", tags=["jarvis"])

    @router.get("/health")
    def health() -> dict:
        return {
            "status": "ok",
            "assistant": "JARVIS",
            "mode": service.brain.get_mode(),
            "model": service.brain.model,
            "user_name": service.memory.get_user_name() or "Govind Kumar",
            "gemini_configured": service.brain.is_configured(),
            "backup_configured": service.brain.is_backup_configured(),
            "tts_available": edge_tts is not None,
            "platform": platform.system(),
            "api_error": service.brain.last_api_error,
        }

    @router.post("/chat", response_model=ChatResponse)
    def chat(payload: ChatRequest) -> ChatResponse:
        return service.handle_chat(payload.message, payload.language)

    @router.post("/confirm", response_model=ChatResponse)
    def confirm_action(payload: ConfirmRequest) -> ChatResponse:
        if payload.confirm:
            res = service.router.confirm_pending(payload.language)
        else:
            res = service.router.cancel_pending(payload.language)
        return ChatResponse(
            reply=res.text,
            language=res.language,
            mode=service.brain.get_mode(),
            user_name=service.memory.get_user_name() or "Govind Kumar",
            api_error=service.brain.last_api_error,
        )

    @router.post("/tts")
    async def text_to_speech(payload: TTSRequest) -> Response:
        if edge_tts is None:
            raise HTTPException(status_code=503, detail="edge-tts is not installed on the server.")

        cleaned = VoiceEngine._clean_for_speech(payload.text)
        if not cleaned:
            raise HTTPException(status_code=400, detail="No speakable text provided.")

        profile = payload.voice_profile.lower().strip()
        if profile == "swara":
            voice_name = "hi-IN-SwaraNeural"
        elif profile == "aria":
            voice_name = "en-US-AriaNeural"
        elif profile == "neerja":
            voice_name = "en-IN-NeerjaNeural"
        else:
            has_devanagari = any("\u0900" <= ch <= "\u097F" for ch in cleaned)
            voice_name = "hi-IN-SwaraNeural" if (payload.language == "hi" or has_devanagari) else "en-IN-NeerjaNeural"

        pct = max(-35, min(45, round(((payload.rate - 175) / 175.0) * 65.0)))
        rate_str = f"+{pct}%" if pct >= 0 else f"{pct}%"

        try:
            comm = edge_tts.Communicate(cleaned, voice=voice_name, rate=rate_str)
            mp3_buf = bytearray()
            async for chunk in comm.stream():
                if chunk.get("type") == "audio":
                    mp3_buf.extend(chunk["data"])
            if not mp3_buf:
                raise HTTPException(status_code=502, detail="Empty audio stream from edge-tts.")
            return Response(content=bytes(mp3_buf), media_type="audio/mpeg")
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"Female TTS synthesis failed: {exc}") from exc

    # ------------------------------------------------------------------
    # Personal Memory (SQLite) CRUD Endpoints
    # ------------------------------------------------------------------

    @router.get("/memory")
    def get_memory_snapshot() -> dict:
        return {
            "user_name": service.memory.get_user_name() or "Govind Kumar",
            "preferences": service.memory.get_all_preferences(),
            "tasks": service.memory.get_tasks(),
            "notes": service.memory.get_notes(),
            "history": list(reversed(service.memory.get_recent_messages(limit=30))),
        }

    @router.post("/memory/preferences")
    def upsert_preference(payload: PreferencePayload) -> dict:
        service.memory.set_preference(payload.key, payload.value)
        return {"ok": True, "preferences": service.memory.get_all_preferences()}

    @router.delete("/memory/preferences/{key}")
    def delete_preference(key: str) -> dict:
        removed = service.memory.delete_preference(key)
        return {"ok": removed}

    @router.post("/memory/tasks")
    def add_task(payload: TaskPayload) -> dict:
        tid = service.memory.add_task(payload.title, payload.due_time)
        return {"ok": True, "id": tid, "tasks": service.memory.get_tasks()}

    @router.patch("/memory/tasks/{task_id}")
    def update_task(task_id: int, payload: TaskUpdatePayload) -> dict:
        ok = service.memory.update_task(task_id, title=payload.title, due_time=payload.due_time, status=payload.status)
        if not ok:
            raise HTTPException(status_code=404, detail="Task not found.")
        return {"ok": True, "tasks": service.memory.get_tasks()}

    @router.delete("/memory/tasks/{task_id}")
    def delete_task(task_id: int) -> dict:
        ok = service.memory.delete_task(task_id)
        return {"ok": ok}

    @router.post("/memory/notes")
    def add_note(payload: NotePayload) -> dict:
        nid = service.memory.add_note(payload.title, payload.content)
        return {"ok": True, "id": nid, "notes": service.memory.get_notes()}

    @router.delete("/memory/notes/{note_id}")
    def delete_note(note_id: int) -> dict:
        ok = service.memory.delete_note(note_id)
        return {"ok": ok}

    @router.delete("/memory/history")
    def clear_history() -> dict:
        count = service.memory.clear_conversations()
        return {"ok": True, "deleted": count}

    return router
