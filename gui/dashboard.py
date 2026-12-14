"""Modern dark JARVIS dashboard GUI built with CustomTkinter.

Provides an animated voice waveform, listening/thinking/speaking indicators,
chat history display, push-to-talk and continuous assistant controls, inline
confirmation bar for sensitive actions, and a full SQLite Memory Manager.
"""

from __future__ import annotations

import math
import queue
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from typing import Callable

import customtkinter as ctk

from assistant.brain import MODE_BACKUP, MODE_LOCAL, MODE_ONLINE
from assistant.commands import CommandResponse, CommandRouter
from assistant.listener import VoiceListener, list_input_devices
from assistant.memory import MemoryManager
from assistant.voice import VOICE_PROFILES, VoiceEngine, list_output_devices


# Color palette (JARVIS Futuristic Dark Theme)
BG_MAIN = "#070B14"
BG_PANEL = "#0D1424"
BG_CARD = "#131D33"
BG_INPUT = "#0A101E"
ACCENT_CYAN = "#00E5FF"
ACCENT_BLUE = "#0EA5E9"
ACCENT_GREEN = "#10B981"
ACCENT_AMBER = "#F59E0B"
ACCENT_RED = "#EF4444"
ACCENT_PURPLE = "#8B5CF6"
TEXT_PRIMARY = "#F1F5F9"
TEXT_MUTED = "#94A3B8"
BORDER_COLOR = "#1E293B"


class MemoryManagerWindow(ctk.CTkToplevel):
    """Modal window to view, add, edit, and delete SQLite memories."""

    def __init__(self, parent: ctk.CTk, memory: MemoryManager, on_history_changed: Callable[[], None]) -> None:
        super().__init__(parent)
        self.memory = memory
        self.on_history_changed = on_history_changed

        self.title("JARVIS Personal Memory Manager")
        self.geometry("820x580")
        self.minsize(720, 480)
        self.configure(fg_color=BG_MAIN)
        self.grab_set()

        header = ctk.CTkLabel(
            self,
            text="PERSONAL MEMORY VAULT",
            font=ctk.CTkFont(family="Segoe UI", size=18, weight="bold"),
            text_color=ACCENT_CYAN,
        )
        header.pack(padx=20, pady=(16, 4), anchor="w")

        sub = ctk.CTkLabel(
            self,
            text="View, edit, or delete your stored profile, tasks, notes, and conversation history.",
            font=ctk.CTkFont(size=12),
            text_color=TEXT_MUTED,
        )
        sub.pack(padx=20, pady=(0, 12), anchor="w")

        self.tabs = ctk.CTkTabview(
            self,
            fg_color=BG_PANEL,
            segmented_button_fg_color=BG_CARD,
            segmented_button_selected_color=ACCENT_BLUE,
            segmented_button_unselected_color=BG_CARD,
        )
        self.tabs.pack(fill="both", expand=True, padx=16, pady=(0, 16))

        self.tab_prefs = self.tabs.add("Profile & Preferences")
        self.tab_tasks = self.tabs.add("Tasks & Reminders")
        self.tab_notes = self.tabs.add("Notes")
        self.tab_history = self.tabs.add("Chat History")

        self._build_prefs_tab()
        self._build_tasks_tab()
        self._build_notes_tab()
        self._build_history_tab()
        self.refresh_all()

    # ---- Preferences Tab ----
    def _build_prefs_tab(self) -> None:
        form = ctk.CTkFrame(self.tab_prefs, fg_color=BG_CARD, corner_radius=10)
        form.pack(fill="x", padx=12, pady=10)

        self.pref_key_entry = ctk.CTkEntry(form, placeholder_text="Preference key (e.g. user_name, favorite_language)")
        self.pref_key_entry.pack(side="left", fill="x", expand=True, padx=(10, 6), pady=10)

        self.pref_val_entry = ctk.CTkEntry(form, placeholder_text="Value (e.g. Alex, Python)")
        self.pref_val_entry.pack(side="left", fill="x", expand=True, padx=6, pady=10)

        save_btn = ctk.CTkButton(form, text="Save / Update", width=120, fg_color=ACCENT_BLUE, command=self._save_pref)
        save_btn.pack(side="left", padx=(6, 10), pady=10)

        self.prefs_scroll = ctk.CTkScrollableFrame(self.tab_prefs, fg_color="transparent")
        self.prefs_scroll.pack(fill="both", expand=True, padx=10, pady=(0, 10))

    def _save_pref(self) -> None:
        key = self.pref_key_entry.get().strip()
        val = self.pref_val_entry.get().strip()
        if not key or not val:
            return
        self.memory.set_preference(key, val)
        self.pref_key_entry.delete(0, "end")
        self.pref_val_entry.delete(0, "end")
        self.refresh_all()

    # ---- Tasks Tab ----
    def _build_tasks_tab(self) -> None:
        form = ctk.CTkFrame(self.tab_tasks, fg_color=BG_CARD, corner_radius=10)
        form.pack(fill="x", padx=12, pady=10)

        self.task_title_entry = ctk.CTkEntry(form, placeholder_text="Task or reminder description")
        self.task_title_entry.pack(side="left", fill="x", expand=True, padx=(10, 6), pady=10)

        self.task_due_entry = ctk.CTkEntry(form, placeholder_text="Due time (optional)", width=160)
        self.task_due_entry.pack(side="left", padx=6, pady=10)

        add_btn = ctk.CTkButton(form, text="Add Task", width=110, fg_color=ACCENT_GREEN, command=self._add_task)
        add_btn.pack(side="left", padx=(6, 10), pady=10)

        self.tasks_scroll = ctk.CTkScrollableFrame(self.tab_tasks, fg_color="transparent")
        self.tasks_scroll.pack(fill="both", expand=True, padx=10, pady=(0, 10))

    def _add_task(self) -> None:
        title = self.task_title_entry.get().strip()
        due = self.task_due_entry.get().strip()
        if not title:
            return
        self.memory.add_task(title, due)
        self.task_title_entry.delete(0, "end")
        self.task_due_entry.delete(0, "end")
        self.refresh_all()

    # ---- Notes Tab ----
    def _build_notes_tab(self) -> None:
        form = ctk.CTkFrame(self.tab_notes, fg_color=BG_CARD, corner_radius=10)
        form.pack(fill="x", padx=12, pady=10)

        self.note_title_entry = ctk.CTkEntry(form, placeholder_text="Note title", width=200)
        self.note_title_entry.pack(side="left", padx=(10, 6), pady=10)

        self.note_content_entry = ctk.CTkEntry(form, placeholder_text="Note content")
        self.note_content_entry.pack(side="left", fill="x", expand=True, padx=6, pady=10)

        add_btn = ctk.CTkButton(form, text="Save Note", width=110, fg_color=ACCENT_BLUE, command=self._add_note)
        add_btn.pack(side="left", padx=(6, 10), pady=10)

        self.notes_scroll = ctk.CTkScrollableFrame(self.tab_notes, fg_color="transparent")
        self.notes_scroll.pack(fill="both", expand=True, padx=10, pady=(0, 10))

    def _add_note(self) -> None:
        title = self.note_title_entry.get().strip()
        content = self.note_content_entry.get().strip()
        if not content:
            return
        self.memory.add_note(title or "Note", content)
        self.note_title_entry.delete(0, "end")
        self.note_content_entry.delete(0, "end")
        self.refresh_all()

    # ---- History Tab ----
    def _build_history_tab(self) -> None:
        bar = ctk.CTkFrame(self.tab_history, fg_color="transparent")
        bar.pack(fill="x", padx=12, pady=(8, 4))

        ctk.CTkLabel(bar, text="Recent stored messages", text_color=TEXT_MUTED).pack(side="left")
        ctk.CTkButton(
            bar,
            text="Clear All History",
            fg_color=ACCENT_RED,
            hover_color="#DC2626",
            width=140,
            command=self._clear_all_history,
        ).pack(side="right")

        self.history_scroll = ctk.CTkScrollableFrame(self.tab_history, fg_color="transparent")
        self.history_scroll.pack(fill="both", expand=True, padx=10, pady=(4, 10))

    def _clear_all_history(self) -> None:
        self.memory.clear_conversations()
        self.on_history_changed()
        self.refresh_all()

    def refresh_all(self) -> None:
        """Reload all 4 memory tabs from SQLite."""
        self._render_prefs()
        self._render_tasks()
        self._render_notes()
        self._render_history()

    def _clear_frame(self, frame: ctk.CTkScrollableFrame) -> None:
        for child in frame.winfo_children():
            child.destroy()

    def _render_prefs(self) -> None:
        self._clear_frame(self.prefs_scroll)
        prefs = self.memory.get_all_preferences()
        if not prefs:
            ctk.CTkLabel(self.prefs_scroll, text="No preferences stored yet.", text_color=TEXT_MUTED).pack(pady=20)
            return
        for pref in prefs:
            row = ctk.CTkFrame(self.prefs_scroll, fg_color=BG_CARD, corner_radius=8)
            row.pack(fill="x", pady=4, padx=4)
            ctk.CTkLabel(row, text=pref["key"], font=ctk.CTkFont(weight="bold"), text_color=ACCENT_CYAN, width=180, anchor="w").pack(side="left", padx=10, pady=8)
            val_entry = ctk.CTkEntry(row, fg_color=BG_INPUT)
            val_entry.insert(0, pref["value"])
            val_entry.pack(side="left", fill="x", expand=True, padx=6, pady=6)

            def _update(k=pref["key"], e=val_entry):
                self.memory.set_preference(k, e.get())
                self.refresh_all()

            def _delete(k=pref["key"]):
                self.memory.delete_preference(k)
                self.refresh_all()

            ctk.CTkButton(row, text="Update", width=70, fg_color=ACCENT_BLUE, command=_update).pack(side="left", padx=4)
            ctk.CTkButton(row, text="Delete", width=70, fg_color=ACCENT_RED, command=_delete).pack(side="left", padx=(4, 10))

    def _render_tasks(self) -> None:
        self._clear_frame(self.tasks_scroll)
        tasks = self.memory.get_tasks()
        if not tasks:
            ctk.CTkLabel(self.tasks_scroll, text="No tasks or reminders yet.", text_color=TEXT_MUTED).pack(pady=20)
            return
        for task in tasks:
            row = ctk.CTkFrame(self.tasks_scroll, fg_color=BG_CARD, corner_radius=8)
            row.pack(fill="x", pady=4, padx=4)
            is_done = task["status"] == "completed"
            badge_color = ACCENT_GREEN if is_done else ACCENT_AMBER
            ctk.CTkLabel(row, text=f"#{task['id']}", width=40, text_color=badge_color, font=ctk.CTkFont(weight="bold")).pack(side="left", padx=(8, 4))

            title_entry = ctk.CTkEntry(row, fg_color=BG_INPUT)
            title_entry.insert(0, task["title"])
            title_entry.pack(side="left", fill="x", expand=True, padx=4, pady=6)

            due_entry = ctk.CTkEntry(row, fg_color=BG_INPUT, width=110)
            due_entry.insert(0, task["due_time"] or "")
            due_entry.pack(side="left", padx=4, pady=6)

            def _toggle(tid=task["id"], cur=task["status"]):
                new_status = "pending" if cur == "completed" else "completed"
                self.memory.update_task(tid, status=new_status)
                self.refresh_all()

            def _save(tid=task["id"], te=title_entry, de=due_entry):
                self.memory.update_task(tid, title=te.get(), due_time=de.get())
                self.refresh_all()

            def _delete(tid=task["id"]):
                self.memory.delete_task(tid)
                self.refresh_all()

            toggle_label = "Reopen" if is_done else "Done"
            ctk.CTkButton(row, text=toggle_label, width=68, fg_color=badge_color, command=_toggle).pack(side="left", padx=3)
            ctk.CTkButton(row, text="Save", width=60, fg_color=ACCENT_BLUE, command=_save).pack(side="left", padx=3)
            ctk.CTkButton(row, text="Del", width=50, fg_color=ACCENT_RED, command=_delete).pack(side="left", padx=(3, 8))

    def _render_notes(self) -> None:
        self._clear_frame(self.notes_scroll)
        notes = self.memory.get_notes()
        if not notes:
            ctk.CTkLabel(self.notes_scroll, text="No saved notes yet.", text_color=TEXT_MUTED).pack(pady=20)
            return
        for note in notes:
            row = ctk.CTkFrame(self.notes_scroll, fg_color=BG_CARD, corner_radius=8)
            row.pack(fill="x", pady=4, padx=4)

            title_entry = ctk.CTkEntry(row, fg_color=BG_INPUT, width=160)
            title_entry.insert(0, note["title"])
            title_entry.pack(side="left", padx=(10, 4), pady=6)

            content_entry = ctk.CTkEntry(row, fg_color=BG_INPUT)
            content_entry.insert(0, note["content"])
            content_entry.pack(side="left", fill="x", expand=True, padx=4, pady=6)

            def _save(nid=note["id"], te=title_entry, ce=content_entry):
                self.memory.update_note(nid, te.get(), ce.get())
                self.refresh_all()

            def _delete(nid=note["id"]):
                self.memory.delete_note(nid)
                self.refresh_all()

            ctk.CTkButton(row, text="Save", width=65, fg_color=ACCENT_BLUE, command=_save).pack(side="left", padx=3)
            ctk.CTkButton(row, text="Delete", width=65, fg_color=ACCENT_RED, command=_delete).pack(side="left", padx=(3, 10))

    def _render_history(self) -> None:
        self._clear_frame(self.history_scroll)
        msgs = self.memory.get_all_messages(limit=100)
        if not msgs:
            ctk.CTkLabel(self.history_scroll, text="Conversation history is empty.", text_color=TEXT_MUTED).pack(pady=20)
            return
        for msg in msgs:
            row = ctk.CTkFrame(self.history_scroll, fg_color=BG_CARD, corner_radius=8)
            row.pack(fill="x", pady=3, padx=4)
            role_color = ACCENT_CYAN if msg["role"] == "assistant" else ACCENT_GREEN
            ctk.CTkLabel(
                row,
                text=f"{msg['role'].upper()} [{msg['created_at']}]",
                font=ctk.CTkFont(size=11, weight="bold"),
                text_color=role_color,
                width=190,
                anchor="w",
            ).pack(side="left", padx=10, pady=6)

            preview = msg["content"].replace("\n", " ")[:110]
            ctk.CTkLabel(row, text=preview, anchor="w", text_color=TEXT_PRIMARY).pack(side="left", fill="x", expand=True, padx=6)

            def _delete(mid=msg["id"]):
                self.memory.delete_message(mid)
                self.on_history_changed()
                self.refresh_all()

            ctk.CTkButton(row, text="Delete", width=65, fg_color=ACCENT_RED, command=_delete).pack(side="right", padx=10, pady=4)


class SettingsWindow(ctk.CTkToplevel):
    """Modal window to configure Gemini, optional Backup AI, and female voice settings."""

    def __init__(
        self,
        parent: "JarvisDashboard",
        env_path: Path,
        current_key: str,
        current_model: str,
        current_backup_key: str,
        current_backup_url: str,
        current_backup_model: str,
        current_voice_profile: str,
        current_rate: int,
        current_volume: float,
        on_save: Callable[[str, str, str, str, str, str, int, float], None],
    ) -> None:
        super().__init__(parent)
        self.env_path = env_path
        self.on_save = on_save

        self.title("JARVIS Settings")
        self.geometry("550x560")
        self.resizable(False, False)
        self.configure(fg_color=BG_MAIN)
        self.grab_set()

        ctk.CTkLabel(
            self,
            text="JARVIS SETTINGS",
            font=ctk.CTkFont(family="Segoe UI", size=18, weight="bold"),
            text_color=ACCENT_CYAN,
        ).pack(padx=20, pady=(16, 4), anchor="w")

        ctk.CTkLabel(
            self,
            text="Keys are saved locally in `.env` and never hardcoded or exposed.",
            font=ctk.CTkFont(size=12),
            text_color=TEXT_MUTED,
        ).pack(padx=20, pady=(0, 10), anchor="w")

        card = ctk.CTkScrollableFrame(self, fg_color=BG_PANEL, corner_radius=12)
        card.pack(fill="both", expand=True, padx=18, pady=(0, 12))

        ctk.CTkLabel(card, text="Primary: Google Gemini API Key (GEMINI_API_KEY)", anchor="w", font=ctk.CTkFont(weight="bold")).pack(
            fill="x", padx=12, pady=(10, 2)
        )
        self.api_entry = ctk.CTkEntry(card, show="*", placeholder_text="AIza...", fg_color=BG_INPUT)
        if current_key and current_key != "your_gemini_api_key_here":
            self.api_entry.insert(0, current_key)
        self.api_entry.pack(fill="x", padx=12, pady=(0, 8))

        ctk.CTkLabel(card, text="Gemini Model", anchor="w", font=ctk.CTkFont(weight="bold")).pack(
            fill="x", padx=12, pady=(4, 2)
        )
        self.model_menu = ctk.CTkOptionMenu(
            card,
            values=["gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-3.8-flash", "gemini-3.1-flash-lite"],
            fg_color=BG_CARD,
            button_color=ACCENT_BLUE,
        )
        if current_model:
            self.model_menu.set(current_model)
        self.model_menu.pack(fill="x", padx=12, pady=(0, 10))

        ctk.CTkLabel(card, text="Optional Free Backup AI Key (Groq / OpenRouter)", anchor="w", font=ctk.CTkFont(weight="bold")).pack(
            fill="x", padx=12, pady=(6, 2)
        )
        self.backup_key_entry = ctk.CTkEntry(card, show="*", placeholder_text="gsk_... or sk-or-...", fg_color=BG_INPUT)
        if current_backup_key:
            self.backup_key_entry.insert(0, current_backup_key)
        self.backup_key_entry.pack(fill="x", padx=12, pady=(0, 8))

        ctk.CTkLabel(card, text="Backup AI Endpoint URL", anchor="w", font=ctk.CTkFont(weight="bold")).pack(
            fill="x", padx=12, pady=(2, 2)
        )
        self.backup_url_entry = ctk.CTkEntry(card, fg_color=BG_INPUT)
        self.backup_url_entry.insert(0, current_backup_url or "https://api.groq.com/openai/v1/chat/completions")
        self.backup_url_entry.pack(fill="x", padx=12, pady=(0, 8))

        ctk.CTkLabel(card, text="Backup AI Model", anchor="w", font=ctk.CTkFont(weight="bold")).pack(
            fill="x", padx=12, pady=(2, 2)
        )
        self.backup_model_entry = ctk.CTkEntry(card, fg_color=BG_INPUT)
        self.backup_model_entry.insert(0, current_backup_model or "llama-3.3-70b-versatile")
        self.backup_model_entry.pack(fill="x", padx=12, pady=(0, 10))

        ctk.CTkLabel(card, text="Female Voice Selection", anchor="w", font=ctk.CTkFont(weight="bold")).pack(
            fill="x", padx=12, pady=(6, 2)
        )
        self._voice_label_to_key = {label: key for key, label in VOICE_PROFILES.items()}
        self.voice_menu = ctk.CTkOptionMenu(
            card,
            values=list(VOICE_PROFILES.values()),
            fg_color=BG_CARD,
            button_color=ACCENT_BLUE,
        )
        self.voice_menu.set(VOICE_PROFILES.get(current_voice_profile, VOICE_PROFILES["auto"]))
        self.voice_menu.pack(fill="x", padx=12, pady=(0, 8))

        ctk.CTkLabel(card, text="Voice Speed (WPM)", anchor="w", font=ctk.CTkFont(weight="bold")).pack(
            fill="x", padx=12, pady=(4, 2)
        )
        self.rate_slider = ctk.CTkSlider(card, from_=120, to=240, number_of_steps=24)
        self.rate_slider.set(current_rate)
        self.rate_slider.pack(fill="x", padx=12, pady=(0, 6))

        ctk.CTkLabel(card, text="Voice Volume", anchor="w", font=ctk.CTkFont(weight="bold")).pack(
            fill="x", padx=12, pady=(4, 2)
        )
        self.vol_slider = ctk.CTkSlider(card, from_=0.1, to=1.0, number_of_steps=18)
        self.vol_slider.set(current_volume)
        self.vol_slider.pack(fill="x", padx=12, pady=(0, 10))

        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", padx=18, pady=(0, 16))
        ctk.CTkButton(btn_row, text="Cancel", fg_color=BG_CARD, width=100, command=self.destroy).pack(side="right", padx=(8, 0))
        ctk.CTkButton(btn_row, text="Save & Apply", fg_color=ACCENT_GREEN, width=140, command=self._save).pack(side="right")

    def _save(self) -> None:
        api_key = self.api_entry.get().strip()
        model = self.model_menu.get().strip() or "gemini-3.5-flash-lite"
        backup_key = self.backup_key_entry.get().strip()
        backup_url = self.backup_url_entry.get().strip()
        backup_model = self.backup_model_entry.get().strip()
        voice_profile = self._voice_label_to_key.get(self.voice_menu.get(), "auto")
        rate = int(self.rate_slider.get())
        volume = round(float(self.vol_slider.get()), 2)

        lines = [
            "# JARVIS runtime configuration (keep private)",
            f"GEMINI_API_KEY={api_key}",
            f"GEMINI_MODEL={model}",
            f"BACKUP_AI_API_KEY={backup_key}",
            f"BACKUP_AI_BASE_URL={backup_url}",
            f"BACKUP_AI_MODEL={backup_model}",
            f"JARVIS_VOICE_PROFILE={voice_profile}",
            f"JARVIS_VOICE_RATE={rate}",
            f"JARVIS_VOICE_VOLUME={volume}",
            "",
        ]
        self.env_path.write_text("\n".join(lines), encoding="utf-8")
        self.on_save(api_key, model, backup_key, backup_url, backup_model, voice_profile, rate, volume)
        self.destroy()


class JarvisDashboard(ctk.CTk):
    """Main futuristic JARVIS GUI dashboard."""

    def __init__(
        self,
        memory: MemoryManager,
        router: CommandRouter,
        voice: VoiceEngine,
        listener: VoiceListener,
        model_name: str,
        icon_path: Path | None = None,
        auto_start_voice: bool = True,
    ) -> None:
        super().__init__()
        self.memory = memory
        self.router = router
        self.voice = voice
        self.listener = listener
        self.model_name = model_name
        self.auto_start_voice = auto_start_voice

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title("J.A.R.V.I.S. — Personal AI Assistant")
        self.geometry("1160x740")
        self.minsize(960, 620)
        self.configure(fg_color=BG_MAIN)

        if icon_path and icon_path.exists():
            try:
                icon_img = tk.PhotoImage(file=str(icon_path))
                self.iconphoto(False, icon_img)
                self._icon_ref = icon_img
            except Exception:
                pass

        # Runtime UI & animation state
        self._state: str = "idle"  # idle, standby, listening, processing, speaking
        self._audio_energy: float = 0.0
        self._wave_phase: float = 0.0
        self._command_queue: queue.Queue[tuple[str, str]] = queue.Queue()
        self._worker_running = True

        self._build_layout()
        self._load_recent_chat()
        self._start_command_worker()
        self._animate_waveform()

        # Bring window to front on launch
        self.lift()
        self.attributes("-topmost", True)
        self.after(300, lambda: self.attributes("-topmost", False))
        self.after(350, self.focus_force)

        if self.auto_start_voice:
            self.after(450, self._startup_voice_session)

        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------------
    # Layout Construction
    # ------------------------------------------------------------------

    def _build_layout(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # Left Sidebar (Status, Waveform, Audio Controls, Devices, Quick Actions)
        self.sidebar = ctk.CTkScrollableFrame(self, width=308, fg_color=BG_PANEL, corner_radius=0)
        self.sidebar.grid(row=0, column=0, sticky="nsew")

        self._build_sidebar()

        # Right Main Panel (Top Bar, Chat Stream, Confirmation Banner, Input Box)
        self.main_area = ctk.CTkFrame(self, fg_color=BG_MAIN, corner_radius=0)
        self.main_area.grid(row=0, column=1, sticky="nsew")
        self.main_area.grid_rowconfigure(1, weight=1)
        self.main_area.grid_columnconfigure(0, weight=1)

        self._build_main_area()

    def _build_sidebar(self) -> None:
        # Brand header
        brand_frame = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        brand_frame.pack(fill="x", padx=20, pady=(20, 8))

        ctk.CTkLabel(
            brand_frame,
            text="J.A.R.V.I.S.",
            font=ctk.CTkFont(family="Segoe UI", size=26, weight="bold"),
            text_color=ACCENT_CYAN,
        ).pack(anchor="w")

        ctk.CTkLabel(
            brand_frame,
            text="Personal Windows AI Assistant",
            font=ctk.CTkFont(size=12),
            text_color=TEXT_MUTED,
        ).pack(anchor="w")

        # Animated Waveform Card
        wave_card = ctk.CTkFrame(self.sidebar, fg_color=BG_CARD, corner_radius=14, border_width=1, border_color=BORDER_COLOR)
        wave_card.pack(fill="x", padx=16, pady=10)

        self.status_badge = ctk.CTkLabel(
            wave_card,
            text="● IDLE",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=TEXT_MUTED,
        )
        self.status_badge.pack(pady=(10, 2))

        self.status_detail = ctk.CTkLabel(
            wave_card,
            text="Click Start Assistant or Mic",
            font=ctk.CTkFont(size=11),
            text_color=TEXT_MUTED,
            wraplength=240,
        )
        self.status_detail.pack(pady=(0, 6))

        self.wave_canvas = tk.Canvas(
            wave_card,
            height=96,
            bg=BG_CARD,
            highlightthickness=0,
        )
        self.wave_canvas.pack(fill="x", padx=12, pady=(0, 12))

        # Start / Stop Assistant Buttons
        btn_row = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        btn_row.pack(fill="x", padx=16, pady=6)

        self.start_btn = ctk.CTkButton(
            btn_row,
            text="Start Assistant",
            fg_color=ACCENT_GREEN,
            hover_color="#059669",
            font=ctk.CTkFont(weight="bold"),
            height=38,
            command=self.start_assistant,
        )
        self.start_btn.pack(side="left", fill="x", expand=True, padx=(0, 5))

        self.stop_btn = ctk.CTkButton(
            btn_row,
            text="Stop",
            fg_color=ACCENT_RED,
            hover_color="#DC2626",
            font=ctk.CTkFont(weight="bold"),
            height=38,
            width=82,
            state="disabled",
            command=self.stop_assistant,
        )
        self.stop_btn.pack(side="left", padx=(5, 0))

        # Language & Voice Controls
        ctrl_card = ctk.CTkFrame(self.sidebar, fg_color=BG_CARD, corner_radius=12)
        ctrl_card.pack(fill="x", padx=16, pady=10)

        ctk.CTkLabel(ctrl_card, text="Voice Language", font=ctk.CTkFont(size=12, weight="bold"), text_color=TEXT_PRIMARY).pack(
            anchor="w", padx=12, pady=(10, 4)
        )
        self.lang_selector = ctk.CTkSegmentedButton(
            ctrl_card,
            values=["Auto", "English", "Hindi"],
            selected_color=ACCENT_BLUE,
            command=self._on_language_change,
        )
        self.lang_selector.set("Auto")
        self.lang_selector.pack(fill="x", padx=12, pady=(0, 10))

        self.continuous_switch = ctk.CTkSwitch(
            ctrl_card,
            text="Continuous Listening",
            progress_color=ACCENT_GREEN,
            command=self._on_continuous_toggle,
        )
        self.continuous_switch.select()
        self.continuous_switch.pack(anchor="w", padx=12, pady=(0, 8))

        self.mute_switch = ctk.CTkSwitch(
            ctrl_card,
            text="Mute Voice Responses",
            progress_color=ACCENT_CYAN,
            command=self._on_mute_toggle,
        )
        self.mute_switch.pack(anchor="w", padx=12, pady=(0, 8))

        self.stop_speaking_btn = ctk.CTkButton(
            ctrl_card,
            text="⏹ Stop Speaking",
            height=32,
            fg_color="#334155",
            hover_color=ACCENT_RED,
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self._on_stop_speaking_click,
        )
        self.stop_speaking_btn.pack(fill="x", padx=12, pady=(0, 10))

        # Audio Devices & Connection Status Card
        audio_card = ctk.CTkFrame(self.sidebar, fg_color=BG_CARD, corner_radius=12)
        audio_card.pack(fill="x", padx=16, pady=(0, 10))

        ctk.CTkLabel(audio_card, text="Audio Hardware", font=ctk.CTkFont(size=12, weight="bold"), text_color=TEXT_PRIMARY).pack(
            anchor="w", padx=12, pady=(10, 2)
        )

        self.audio_conn_lbl = ctk.CTkLabel(
            audio_card,
            text="Checking mic & speaker...",
            font=ctk.CTkFont(size=10),
            text_color=TEXT_MUTED,
            wraplength=260,
            justify="left",
        )
        self.audio_conn_lbl.pack(anchor="w", padx=12, pady=(0, 6))

        self._input_devices = list_input_devices()
        self._input_device_map = {label: idx for idx, label in self._input_devices}
        ctk.CTkLabel(audio_card, text="Microphone", font=ctk.CTkFont(size=11), text_color=TEXT_MUTED).pack(
            anchor="w", padx=12
        )
        self.mic_menu = ctk.CTkOptionMenu(
            audio_card,
            values=[label for _, label in self._input_devices],
            fg_color=BG_PANEL,
            button_color=ACCENT_BLUE,
            command=self._on_mic_device_change,
        )
        self.mic_menu.pack(fill="x", padx=12, pady=(2, 8))

        self._output_devices = list_output_devices()
        self._output_device_map = {label: idx for idx, label in self._output_devices}
        ctk.CTkLabel(audio_card, text="Speaker", font=ctk.CTkFont(size=11), text_color=TEXT_MUTED).pack(
            anchor="w", padx=12
        )
        self.speaker_menu = ctk.CTkOptionMenu(
            audio_card,
            values=[label for _, label in self._output_devices],
            fg_color=BG_PANEL,
            button_color=ACCENT_BLUE,
            command=self._on_speaker_device_change,
        )
        self.speaker_menu.pack(fill="x", padx=12, pady=(2, 10))
        self._refresh_audio_status()

        # Memory & Settings Buttons
        mem_settings_row = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        mem_settings_row.pack(fill="x", padx=16, pady=(6, 10))

        ctk.CTkButton(
            mem_settings_row,
            text="Memory Manager",
            fg_color="#1E293B",
            hover_color="#334155",
            border_width=1,
            border_color=ACCENT_CYAN,
            height=38,
            command=self._open_memory_manager,
        ).pack(side="left", fill="x", expand=True, padx=(0, 5))

        ctk.CTkButton(
            mem_settings_row,
            text="⚙ Settings",
            fg_color="#1E293B",
            hover_color="#334155",
            border_width=1,
            border_color=BORDER_COLOR,
            width=92,
            height=38,
            command=self._open_settings,
        ).pack(side="left", padx=(5, 0))

        quick_card = ctk.CTkFrame(self.sidebar, fg_color=BG_CARD, corner_radius=12)
        quick_card.pack(fill="x", padx=16, pady=(2, 12))

        ctk.CTkLabel(quick_card, text="Quick Commands", font=ctk.CTkFont(size=12, weight="bold"), text_color=TEXT_MUTED).pack(
            anchor="w", padx=12, pady=(10, 6)
        )

        quick_grid = ctk.CTkFrame(quick_card, fg_color="transparent")
        quick_grid.pack(fill="x", padx=10, pady=(0, 10))
        quick_grid.grid_columnconfigure((0, 1), weight=1)

        quick_items = [
            ("Time & Date", "what is the date and time"),
            ("System Stats", "system status"),
            ("Open VS Code", "open vs code"),
            ("Open Google", "open google"),
            ("My Tasks", "show my tasks"),
            ("Screenshot", "take a screenshot"),
        ]
        for idx, (label, cmd) in enumerate(quick_items):
            r, c = divmod(idx, 2)
            ctk.CTkButton(
                quick_grid,
                text=label,
                height=30,
                font=ctk.CTkFont(size=11),
                fg_color=BG_PANEL,
                hover_color="#1E293B",
                command=lambda text=cmd: self.submit_text(text),
            ).grid(row=r, column=c, padx=3, pady=3, sticky="ew")

        # Brain status footer
        self.brain_status_lbl = ctk.CTkLabel(
            self.sidebar,
            text="",
            font=ctk.CTkFont(size=11),
            text_color=ACCENT_GREEN,
        )
        self.brain_status_lbl.pack(side="bottom", pady=12)

    def _build_main_area(self) -> None:
        # Top status bar
        top_bar = ctk.CTkFrame(self.main_area, height=56, fg_color=BG_PANEL, corner_radius=0)
        top_bar.grid(row=0, column=0, sticky="ew")

        self.greeting_lbl = ctk.CTkLabel(
            top_bar,
            text=self._format_greeting(),
            font=ctk.CTkFont(size=15, weight="bold"),
            text_color=TEXT_PRIMARY,
        )
        self.greeting_lbl.pack(side="left", padx=20, pady=14)

        self.thinking_pill = ctk.CTkLabel(
            top_bar,
            text="READY",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=ACCENT_CYAN,
            fg_color=BG_CARD,
            corner_radius=12,
            padx=12,
            pady=4,
        )
        self.thinking_pill.pack(side="right", padx=(6, 20), pady=12)

        self.mode_pill = ctk.CTkLabel(
            top_bar,
            text=MODE_ONLINE,
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=ACCENT_GREEN,
            fg_color=BG_CARD,
            corner_radius=12,
            padx=12,
            pady=4,
        )
        self.mode_pill.pack(side="right", padx=6, pady=12)
        self._refresh_brain_status()

        # Scrollable Chat History Display
        self.chat_scroll = ctk.CTkScrollableFrame(self.main_area, fg_color=BG_MAIN)
        self.chat_scroll.grid(row=1, column=0, sticky="nsew", padx=16, pady=(12, 6))

        # Pending Confirmation Banner (hidden unless sensitive action awaits confirmation)
        self.confirm_frame = ctk.CTkFrame(
            self.main_area,
            fg_color="#1E1B18",
            border_width=1,
            border_color=ACCENT_AMBER,
            corner_radius=10,
        )
        self.confirm_label = ctk.CTkLabel(
            self.confirm_frame,
            text="",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=ACCENT_AMBER,
            wraplength=540,
            justify="left",
        )
        self.confirm_label.pack(side="left", fill="x", expand=True, padx=12, pady=10)

        ctk.CTkButton(
            self.confirm_frame,
            text="Confirm",
            width=90,
            fg_color=ACCENT_GREEN,
            command=self._handle_confirm_click,
        ).pack(side="right", padx=(4, 10), pady=8)

        ctk.CTkButton(
            self.confirm_frame,
            text="Cancel",
            width=80,
            fg_color=ACCENT_RED,
            command=self._handle_cancel_click,
        ).pack(side="right", padx=4, pady=8)

        # Bottom Input Bar (Live Speech Transcript + Mic button + Optional Text Input)
        input_bar = ctk.CTkFrame(self.main_area, fg_color=BG_PANEL, corner_radius=14)
        input_bar.grid(row=3, column=0, sticky="ew", padx=16, pady=(6, 16))
        input_bar.grid_columnconfigure(1, weight=1)

        self.live_transcript_lbl = ctk.CTkLabel(
            input_bar,
            text="🎙 Voice-First Ready — speak naturally anytime (barge-in enabled)",
            font=ctk.CTkFont(size=11),
            text_color=ACCENT_CYAN,
            anchor="w",
        )
        self.live_transcript_lbl.grid(row=0, column=0, columnspan=3, sticky="ew", padx=14, pady=(8, 0))

        self.mic_btn = ctk.CTkButton(
            input_bar,
            text="🎙 Mic",
            width=88,
            height=40,
            fg_color=BG_CARD,
            hover_color="#1E293B",
            border_width=1,
            border_color=ACCENT_CYAN,
            font=ctk.CTkFont(weight="bold"),
            command=self.listen_single_shot,
        )
        self.mic_btn.grid(row=1, column=0, padx=(10, 6), pady=10)

        self.text_entry = ctk.CTkEntry(
            input_bar,
            placeholder_text="Optional text input — or just speak naturally in English, Hindi, or Hinglish...",
            height=40,
            fg_color=BG_INPUT,
            border_color=BORDER_COLOR,
            font=ctk.CTkFont(size=13),
        )
        self.text_entry.grid(row=1, column=1, sticky="ew", padx=6, pady=10)
        self.text_entry.bind("<Return>", lambda _e: self._on_send_clicked())

        self.send_btn = ctk.CTkButton(
            input_bar,
            text="Send",
            width=92,
            height=40,
            fg_color=ACCENT_BLUE,
            hover_color="#0284C7",
            font=ctk.CTkFont(weight="bold"),
            command=self._on_send_clicked,
        )
        self.send_btn.grid(row=1, column=2, padx=(6, 10), pady=10)

    # ------------------------------------------------------------------
    # Chat Feed Rendering
    # ------------------------------------------------------------------

    def _format_greeting(self) -> str:
        name = self.memory.get_user_name()
        return f"Welcome back, {name}" if name else "JARVIS Command Center"

    def _load_recent_chat(self) -> None:
        for child in self.chat_scroll.winfo_children():
            child.destroy()

        recent = self.memory.get_recent_messages(limit=12)
        if not recent:
            self._append_chat_bubble(
                "assistant",
                "Hello! I am JARVIS, your personal Windows AI assistant. "
                "Click 'Start Assistant' for hands-free 'Hey JARVIS' wake-word detection, "
                "use the Mic button for a voice query, or type below.",
            )
            return

        for msg in recent:
            self._append_chat_bubble(msg["role"], msg["content"], timestamp=msg["created_at"])

    def _append_chat_bubble(self, role: str, text: str, timestamp: str | None = None) -> None:
        is_user = role == "user"
        wrapper = ctk.CTkFrame(self.chat_scroll, fg_color="transparent")
        wrapper.pack(fill="x", pady=5, padx=6)

        bubble_color = "#132A4A" if is_user else BG_CARD
        border_col = ACCENT_BLUE if is_user else BORDER_COLOR
        anchor = "e" if is_user else "w"
        sender_label = "YOU" if is_user else "JARVIS"
        sender_color = ACCENT_BLUE if is_user else ACCENT_CYAN
        ts = timestamp or datetime.now().strftime("%H:%M")

        bubble = ctk.CTkFrame(
            wrapper,
            fg_color=bubble_color,
            corner_radius=12,
            border_width=1,
            border_color=border_col,
        )
        bubble.pack(anchor=anchor, padx=4, pady=2)

        ctk.CTkLabel(
            bubble,
            text=f"{sender_label} • {ts}",
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=sender_color,
        ).pack(anchor="w", padx=12, pady=(8, 2))

        ctk.CTkLabel(
            bubble,
            text=text,
            font=ctk.CTkFont(size=13),
            text_color=TEXT_PRIMARY,
            justify="left",
            wraplength=640,
        ).pack(anchor="w", padx=12, pady=(0, 10))

        self.after(30, self._scroll_chat_to_bottom)

    def _scroll_chat_to_bottom(self) -> None:
        try:
            self.chat_scroll._parent_canvas.yview_moveto(1.0)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Assistant Lifecycle & Input Handling
    # ------------------------------------------------------------------

    def _startup_voice_session(self) -> None:
        """Greet the primary user aloud and start continuous two-way listening."""
        user_name = self.memory.get_user_name() or "Govind"
        greeting = f"Hello {user_name}! Welcome back. How can I help you?"
        self._append_chat_bubble("assistant", greeting)
        self.voice.speak(greeting, language="en")
        self.start_assistant()

    def start_assistant(self) -> None:
        """Start continuous real-time two-way voice listening."""
        ok, message = self.listener.start(start_active=True)
        if ok:
            self.start_btn.configure(state="disabled")
            self.stop_btn.configure(state="normal")
            self.set_status("processing", "Opening microphone stream...")
            self.live_transcript_lbl.configure(
                text="🎙 Initializing microphone stream...",
                text_color=ACCENT_AMBER,
            )
            self._refresh_audio_status()
        else:
            self.set_status("idle", f"Mic error: {message}")
            self.live_transcript_lbl.configure(text=f"⚠ {message}", text_color=ACCENT_RED)
            self._append_chat_bubble("assistant", f"Voice input could not start: {message}")
            self._refresh_audio_status()

    def stop_assistant(self) -> None:
        """Stop continuous background listening and interrupt active speech."""
        self.listener.stop()
        self.voice.stop_speaking()
        self.start_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        self.set_status("idle", "Assistant stopped")

    def listen_single_shot(self) -> None:
        """Capture one voice utterance on a worker thread without blocking the GUI."""
        self.mic_btn.configure(state="disabled", text="Listening...")
        self.set_status("listening", "Speak now...")

        def _worker():
            was_running = self.listener.is_running()
            if was_running:
                self.listener.set_paused(True)
            text, lang, err = self.listener.listen_once()
            if was_running:
                self.listener.set_paused(False)
            self._safe_ui(lambda: self._on_single_shot_done(text, lang, err))

        threading.Thread(target=_worker, name="JarvisPushToTalk", daemon=True).start()

    def _on_single_shot_done(self, text: str | None, lang: str, err: str | None) -> None:
        self.mic_btn.configure(state="normal", text="🎙 Mic")
        if err:
            self.set_status("idle" if not self.listener.is_running() else "standby", err)
            self._append_chat_bubble("assistant", err)
            return
        if text:
            self.submit_text(text, language=lang)

    def _on_send_clicked(self) -> None:
        text = self.text_entry.get().strip()
        if not text:
            return
        self.text_entry.delete(0, "end")
        self.submit_text(text)

    def submit_text(self, text: str, language: str | None = None) -> None:
        """Queue a user command or message for background processing."""
        clean = text.strip()
        if not clean:
            return
        if clean != "__WAKE_ONLY__":
            self._append_chat_bubble("user", clean)
        lang = language or self._selected_language_code()
        self.set_status("processing", "Thinking...")
        self._command_queue.put((clean, lang))

    def _start_command_worker(self) -> None:
        def _loop():
            while self._worker_running:
                try:
                    text, lang = self._command_queue.get(timeout=0.3)
                except queue.Empty:
                    continue
                try:
                    response = self.router.handle(text, language=lang)
                    self._safe_ui(lambda resp=response: self._handle_response(resp))
                except Exception as exc:
                    self._safe_ui(lambda e=exc: self._append_chat_bubble("assistant", f"Error: {e}"))
                finally:
                    self._command_queue.task_done()

        threading.Thread(target=_loop, name="JarvisCommandWorker", daemon=True).start()

    def _handle_response(self, response: CommandResponse) -> None:
        if response.text:
            self._append_chat_bubble("assistant", response.text)
            if self.voice.muted:
                self.live_transcript_lbl.configure(
                    text="🔇 Voice output is muted — toggle Mute OFF to hear JARVIS",
                    text_color=ACCENT_AMBER,
                )
            else:
                self.voice.speak(response.text, language=response.language)

        if response.requires_confirmation:
            self.confirm_label.configure(text=response.confirmation_prompt)
            self.confirm_frame.grid(row=2, column=0, sticky="ew", padx=16, pady=(4, 4))
        else:
            self.confirm_frame.grid_forget()

        if response.enter_standby:
            self.listener.deactivate_conversation()

        self.greeting_lbl.configure(text=self._format_greeting())
        self._refresh_brain_status()

        if self._state == "processing":
            if self.listener.is_running():
                self.set_status("listening", "Two-way voice active — listening")
            else:
                self.set_status("idle", "Ready")

    def _handle_confirm_click(self) -> None:
        self.confirm_frame.grid_forget()
        resp = self.router.confirm_pending(self._selected_language_code())
        self._handle_response(resp)

    def _handle_cancel_click(self) -> None:
        self.confirm_frame.grid_forget()
        resp = self.router.cancel_pending(self._selected_language_code())
        self._handle_response(resp)

    # ------------------------------------------------------------------
    # Thread-Safe Callback Hooks for Listener & VoiceEngine
    # ------------------------------------------------------------------

    def _safe_ui(self, fn: Callable[[], None]) -> None:
        """Schedule a UI update safely even during shutdown."""
        if not self._worker_running:
            return
        try:
            if self.winfo_exists():
                self.after(0, fn)
        except Exception:
            pass

    def on_listener_transcript(self, text: str, lang: str) -> None:
        """Called from VoiceListener worker thread when speech is recognized."""
        def _handle():
            if text != "__WAKE_ONLY__":
                self.live_transcript_lbl.configure(
                    text=f'🎙 Heard ({lang}): "{text}"',
                    text_color=ACCENT_CYAN,
                )
            self.submit_text(text, language=lang)

        self._safe_ui(_handle)

    def on_listener_status(self, state: str, message: str) -> None:
        """Called from VoiceListener worker thread on state changes."""
        self._safe_ui(lambda: self.set_status(state, message))

    def on_listener_audio_level(self, level: float) -> None:
        """Called from VoiceListener with normalized RMS level (0..1)."""
        self._safe_ui(lambda: self._set_audio_energy(level))

    def on_barge_in(self) -> None:
        """Called immediately when user interrupts JARVIS mid-speech."""
        self.voice.stop_speaking()
        def _ui():
            self.set_status("listening", "Interrupted — listening to you...")
            self.live_transcript_lbl.configure(
                text="⚡ Interrupted — listening to your new command...",
                text_color=ACCENT_GREEN,
            )
        self._safe_ui(_ui)

    def on_listener_error(self, message: str) -> None:
        """Called from VoiceListener on hardware or API errors."""
        def _show():
            self.start_btn.configure(state="normal")
            self.stop_btn.configure(state="disabled")
            self.set_status("idle", "Microphone error")
            self._append_chat_bubble("assistant", message)

        self._safe_ui(_show)

    def on_speaking_change(self, speaking: bool) -> None:
        """Called from VoiceEngine worker thread when TTS starts/stops."""
        def _update():
            # Keep VAD mic active during speech so user can interrupt anytime!
            if speaking:
                self.set_status("speaking", "Speaking... (speak to interrupt)")
            else:
                if self.listener.is_running():
                    self.set_status("listening", "Two-way voice active — listening")
                else:
                    self.set_status("idle", "Ready")

        self._safe_ui(_update)

    # ------------------------------------------------------------------
    # Status & Animated Voice Waveform
    # ------------------------------------------------------------------

    def set_status(self, state: str, detail: str = "") -> None:
        """Update status badge, top pill, and waveform mode."""
        self._state = state
        palette = {
            "idle": ("● IDLE", TEXT_MUTED, "READY"),
            "standby": ("● STANDBY", ACCENT_CYAN, "WAKE WORD ACTIVE"),
            "listening": ("● LISTENING", ACCENT_GREEN, "LISTENING"),
            "processing": ("● THINKING", ACCENT_AMBER, "THINKING..."),
            "speaking": ("● SPEAKING", ACCENT_PURPLE, "SPEAKING"),
        }
        badge_text, color, pill_text = palette.get(state, ("● READY", ACCENT_CYAN, "READY"))
        self.status_badge.configure(text=badge_text, text_color=color)
        if detail:
            self.status_detail.configure(text=detail)
        self.thinking_pill.configure(text=pill_text, text_color=color)

    def _set_audio_energy(self, level: float) -> None:
        self._audio_energy = max(self._audio_energy, min(1.0, level))

    def _animate_waveform(self) -> None:
        """Render futuristic multi-bar animated waveform on canvas (~30 FPS)."""
        canvas = self.wave_canvas
        width = canvas.winfo_width() or 240
        height = canvas.winfo_height() or 96
        mid_y = height / 2

        canvas.delete("all")

        bar_count = 24
        spacing = width / (bar_count + 1)
        bar_width = max(3, spacing * 0.5)

        color_map = {
            "idle": "#334155",
            "standby": ACCENT_BLUE,
            "listening": ACCENT_GREEN,
            "processing": ACCENT_AMBER,
            "speaking": ACCENT_CYAN,
        }
        bar_color = color_map.get(self._state, ACCENT_CYAN)

        amp_map = {
            "idle": 0.14,
            "standby": 0.25,
            "listening": 0.55 + self._audio_energy * 0.45,
            "processing": 0.48,
            "speaking": 0.78,
        }
        base_amp = amp_map.get(self._state, 0.2)

        speed_map = {
            "idle": 0.08,
            "standby": 0.14,
            "listening": 0.26,
            "processing": 0.34,
            "speaking": 0.38,
        }
        self._wave_phase += speed_map.get(self._state, 0.1)
        self._audio_energy *= 0.88  # Smooth decay

        for i in range(bar_count):
            x = (i + 1) * spacing
            envelope = math.sin((i / (bar_count - 1)) * math.pi)
            wave = 0.5 + 0.5 * math.sin(self._wave_phase + i * 0.55)
            bar_h = max(6.0, (height * 0.76) * base_amp * envelope * (0.35 + 0.65 * wave))

            x0 = x - bar_width / 2
            x1 = x + bar_width / 2
            y0 = mid_y - bar_h / 2
            y1 = mid_y + bar_h / 2
            canvas.create_rectangle(x0, y0, x1, y1, fill=bar_color, outline="")

        self.after(33, self._animate_waveform)

    # ------------------------------------------------------------------
    # Sidebar & Window Actions
    # ------------------------------------------------------------------

    def _selected_language_code(self) -> str:
        val = self.lang_selector.get()
        if val == "English":
            return "en"
        if val == "Hindi":
            return "hi"
        return "auto"

    def _on_language_change(self, choice: str) -> None:
        code = "en" if choice == "English" else ("hi" if choice == "Hindi" else "auto")
        self.listener.set_language(code)

    def _on_continuous_toggle(self) -> None:
        enabled = bool(self.continuous_switch.get())
        self.listener.set_continuous_mode(enabled)
        if enabled:
            self.start_btn.configure(state="disabled")
            self.stop_btn.configure(state="normal")
            self.set_status("listening", "Two-way voice active — listening")
        else:
            self.start_btn.configure(state="normal")
            self.stop_btn.configure(state="disabled")
            self.set_status("idle", "Continuous listening paused (Mic button ready)")

    def _on_mic_device_change(self, label: str) -> None:
        dev_idx = self._input_device_map.get(label)
        threading.Thread(
            target=lambda: self.listener.set_input_device(dev_idx),
            name="JarvisSwitchMic",
            daemon=True,
        ).start()
        self._refresh_audio_status()

    def _on_speaker_device_change(self, label: str) -> None:
        dev_idx = self._output_device_map.get(label)
        self.voice.set_output_device(dev_idx)
        self._refresh_audio_status()

    def _refresh_audio_status(self) -> None:
        mic_ok, mic_msg = self.listener.is_available()
        spk_ok, spk_msg = self.voice.get_status()
        color = ACCENT_GREEN if (mic_ok and spk_ok) else ACCENT_AMBER
        self.audio_conn_lbl.configure(
            text=f"Mic: {mic_msg}\nSpeaker: {spk_msg}",
            text_color=color,
        )

    def _refresh_brain_status(self) -> None:
        mode = self.router.brain.get_mode()
        if mode == MODE_ONLINE:
            self.mode_pill.configure(text=MODE_ONLINE, text_color=ACCENT_GREEN)
            self.brain_status_lbl.configure(text=f"ONLINE AI • {self.model_name}", text_color=ACCENT_GREEN)
        elif mode == MODE_BACKUP:
            self.mode_pill.configure(text=MODE_BACKUP, text_color=ACCENT_CYAN)
            self.brain_status_lbl.configure(
                text=f"BACKUP AI • {self.router.brain.backup_model}",
                text_color=ACCENT_CYAN,
            )
        else:
            self.mode_pill.configure(text=MODE_LOCAL, text_color=ACCENT_AMBER)
            detail = self.router.brain.last_api_error or "Offline Commands Ready"
            self.brain_status_lbl.configure(text=f"LOCAL MODE • {detail}", text_color=ACCENT_AMBER)

    def _on_mute_toggle(self) -> None:
        self.voice.set_muted(bool(self.mute_switch.get()))

    def _on_stop_speaking_click(self) -> None:
        self.voice.stop_speaking()
        self.live_transcript_lbl.configure(
            text="⏹ Speech stopped — listening for your command",
            text_color=ACCENT_AMBER,
        )

    def _open_memory_manager(self) -> None:
        win = MemoryManagerWindow(self, self.memory, on_history_changed=self._load_recent_chat)
        win.bind("<Destroy>", lambda _e: self.greeting_lbl.configure(text=self._format_greeting()))

    def _open_settings(self) -> None:
        env_path = Path(__file__).resolve().parents[1] / ".env"
        SettingsWindow(
            parent=self,
            env_path=env_path,
            current_key=self.router.brain.api_key,
            current_model=self.router.brain.model,
            current_backup_key=self.router.brain.backup_api_key,
            current_backup_url=self.router.brain.backup_base_url,
            current_backup_model=self.router.brain.backup_model,
            current_voice_profile=self.voice.voice_profile,
            current_rate=self.voice.rate,
            current_volume=self.voice.volume,
            on_save=self._apply_settings,
        )

    def _apply_settings(
        self,
        api_key: str,
        model: str,
        backup_key: str,
        backup_url: str,
        backup_model: str,
        voice_profile: str,
        rate: int,
        volume: float,
    ) -> None:
        self.model_name = model
        self.router.brain.update_credentials(
            api_key=api_key,
            model=model,
            backup_api_key=backup_key,
            backup_base_url=backup_url,
            backup_model=backup_model,
        )
        self.voice.set_voice_profile(voice_profile)
        self.voice.set_rate(rate)
        self.voice.set_volume(volume)
        self._refresh_audio_status()
        self._refresh_brain_status()

        mode = self.router.brain.get_mode()
        self._append_chat_bubble(
            "assistant",
            f"Settings saved! Active AI mode: {mode} | Voice: {VOICE_PROFILES.get(voice_profile, voice_profile)}.",
        )

    def _on_close(self) -> None:
        self._worker_running = False
        self.listener.stop()
        self.voice.shutdown()
        self.destroy()
