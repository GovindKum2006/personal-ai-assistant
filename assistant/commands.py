"""Natural-language command router for JARVIS.

Routes user requests (voice or text, English, Hindi, or Hinglish) to Windows
automation, personal SQLite memory management, identity recognition,
interruption handling, confirmation workflows, or the OpenAI/local brain.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from assistant.automation import AutomationResult, WindowsAutomation
from assistant.brain import JarvisBrain, LocalKnowledgeEngine
from assistant.listener import VoiceListener
from assistant.memory import MemoryManager


@dataclass
class CommandResponse:
    """Structured response returned by CommandRouter.handle()."""

    text: str
    language: str = "en"
    requires_confirmation: bool = False
    confirmation_prompt: str = ""
    enter_standby: bool = False


class CommandRouter:
    """Dispatches natural language commands and conversational queries."""

    AFFIRMATIVE_WORDS = {
        "yes", "yeah", "yep", "sure", "confirm", "confirmed", "ok", "okay",
        "do it", "proceed", "go ahead", "haan", "ha", "hanji", "हाँ", "हां", "कर दो", "ठीक है",
    }
    NEGATIVE_WORDS = {
        "no", "nope", "cancel", "abort", "stop", "don't", "dont", "nahi", "nahin", "नहीं", "रद्द", "मत करो",
    }

    def __init__(
        self,
        memory: MemoryManager,
        brain: JarvisBrain,
        automation: WindowsAutomation,
    ) -> None:
        self.memory = memory
        self.brain = brain
        self.automation = automation
        self._pending_action: Callable[[], AutomationResult] | None = None

    def has_pending_confirmation(self) -> bool:
        """Return True when an action is awaiting user confirmation."""
        return self._pending_action is not None

    def confirm_pending(self, language: str = "en") -> CommandResponse:
        """Execute the currently pending sensitive action."""
        if self._pending_action is None:
            return CommandResponse("There is no pending action to confirm.", language=language)
        action = self._pending_action
        self._pending_action = None
        result = action()
        self.memory.add_message("assistant", result.message, language=language)
        return CommandResponse(text=result.message, language=language)

    def cancel_pending(self, language: str = "en") -> CommandResponse:
        """Cancel any pending sensitive action."""
        self._pending_action = None
        if language in ("hi", "hinglish"):
            msg = "Thik hai sir, action cancel kar diya gaya hai."
        else:
            msg = "Action cancelled."
        self.memory.add_message("assistant", msg, language=language)
        return CommandResponse(text=msg, language=language)

    def handle(self, user_input: str, language: str = "auto") -> CommandResponse:
        """Process a user text or voice utterance and return a CommandResponse."""
        raw = user_input.strip()
        if not raw:
            return CommandResponse("", language=language)

        resolved_lang = self._detect_language(raw, language)
        user_name = self.memory.get_user_name() or "Govind"

        # Wake-word-only trigger
        if raw == "__WAKE_ONLY__":
            if resolved_lang in ("hi", "hinglish"):
                greeting = f"Hello {user_name}! Ji sir, bataiye kaise madad karun?"
            else:
                greeting = f"Hello {user_name}! How can I help you?"
            return CommandResponse(text=greeting, language=resolved_lang)

        # Strip conversational interruption prefixes like "Ruko, pehle example do"
        raw = re.sub(r"^(?:ruko|wait|stop|hold on|suno|listen)[,:\s]+", "", raw, flags=re.IGNORECASE).strip()
        if not raw:
            reply = f"Ji {user_name} sir, main sun raha hoon. Bataiye?" if resolved_lang in ("hi", "hinglish") else f"Yes {user_name}, I'm listening."
            return CommandResponse(text=reply, language=resolved_lang)

        lowered = raw.lower().strip(" .!?")

        # 1. Handle pending confirmation first
        if self._pending_action is not None:
            if lowered in self.AFFIRMATIVE_WORDS or any(lowered.startswith(w + " ") for w in ("yes", "confirm", "haan", "हाँ")):
                self.memory.add_message("user", raw, language=resolved_lang)
                return self.confirm_pending(resolved_lang)
            if lowered in self.NEGATIVE_WORDS or any(lowered.startswith(w + " ") for w in ("no", "cancel", "नहीं", "nahi")):
                self.memory.add_message("user", raw, language=resolved_lang)
                return self.cancel_pending(resolved_lang)
            self._pending_action = None

        # Log user message
        self.memory.add_message("user", raw, language=resolved_lang)

        # 2. Standby / sleep voice listener
        if lowered in ("go to sleep", "sleep mode", "standby", "stop listening", "jarvis sleep", "so jao"):
            reply = f"Going to standby, {user_name}. Say 'Hey JARVIS' whenever you need me."
            self.memory.add_message("assistant", reply, language=resolved_lang)
            return CommandResponse(text=reply, language=resolved_lang, enter_standby=True)

        # 3. Check personal identity & memory commands
        mem_reply = self._try_memory_command(raw, lowered, resolved_lang, user_name)
        if mem_reply is not None:
            if not mem_reply.requires_confirmation:
                self.memory.add_message("assistant", mem_reply.text, language=resolved_lang)
            return mem_reply

        # 4. Check Windows / web / automation commands
        auto_result = self._try_automation_command(raw, lowered, resolved_lang)
        if auto_result is not None:
            if auto_result.requires_confirmation and auto_result.pending_action is not None:
                self._pending_action = auto_result.pending_action
                self.memory.add_message("assistant", auto_result.confirmation_prompt, language=resolved_lang)
                return CommandResponse(
                    text=auto_result.confirmation_prompt,
                    language=resolved_lang,
                    requires_confirmation=True,
                    confirmation_prompt=auto_result.confirmation_prompt,
                )
            self.memory.add_message("assistant", auto_result.message, language=resolved_lang)
            return CommandResponse(text=auto_result.message, language=resolved_lang)

        # 4b. Offline Calculator & Mathematics (works in all modes without burning AI quota)
        math_reply = LocalKnowledgeEngine.try_math(raw)
        if math_reply is not None:
            self.memory.add_message("assistant", math_reply, language=resolved_lang)
            return CommandResponse(text=math_reply, language=resolved_lang)

        # 5. Route through 3-mode AI Brain (ONLINE AI -> BACKUP AI -> LOCAL MODE)
        ai_reply = self.brain.think(raw, language=resolved_lang)
        self.memory.add_message("assistant", ai_reply, language=resolved_lang)
        return CommandResponse(text=ai_reply, language=resolved_lang)

    # ------------------------------------------------------------------
    # Identity & Memory Commands
    # ------------------------------------------------------------------

    def _try_memory_command(self, raw: str, lowered: str, lang: str, current_name: str) -> CommandResponse | None:
        # Assistant's own identity
        if any(
            p in lowered
            for p in (
                "tumhara naam kya hai",
                "aapka naam kya hai",
                "what is your name",
                "who are you",
                "tum kaun ho",
                "तुम्हारा नाम क्या है",
                "आपका नाम क्या है",
            )
        ):
            if lang in ("hi", "hinglish"):
                return CommandResponse(
                    f"My name is JARVIS, aapka personal AI assistant, {current_name} sir!",
                    language=lang,
                )
            return CommandResponse("My name is JARVIS, your personal AI assistant.", language=lang)

        # Ask user's name (exact/standalone queries; longer profile questions go to Gemini)
        if lowered in (
            "what is my name",
            "who am i",
            "do you know my name",
            "mera naam kya hai",
            "mera naam batao",
            "main kaun hoon",
            "मेरा नाम क्या है",
        ):
            if lang in ("hi", "hinglish"):
                return CommandResponse(f"Sir, aapka naam {current_name} hai!", language=lang)
            return CommandResponse(f"Your name is {current_name}, Sir!", language=lang)

        # Update user name: "my name is ..." / "call me ..."
        name_match = re.match(r"^(?:my name is|call me|i am)\s+([a-zA-Z\u0900-\u097F\s]{2,40})$", raw, re.IGNORECASE)
        if name_match and not lowered.startswith("i am asking") and "question" not in lowered:
            candidate = name_match.group(1).strip()
            stop_words = {"fine", "good", "okay", "ok", "tired", "happy", "sad", "ready", "confused", "here"}
            if candidate.lower() not in stop_words and len(candidate.split()) <= 3:
                self.memory.set_user_name(candidate)
                msg = f"Nice to meet you, {candidate}! I'll permanently remember your name."
                return CommandResponse(text=msg, language=lang)

        # Hindi name setting: "मेरा नाम ... है"
        hi_name = re.match(r"^मेरा नाम\s+(.+?)\s+है$", raw.strip())
        if hi_name:
            candidate = hi_name.group(1).strip()
            self.memory.set_user_name(candidate)
            return CommandResponse(text=f"Bahut badhiya {candidate} sir, maine aapka naam yaad rakh liya hai.", language="hinglish")

        # Add task/reminder
        task_match = re.match(
            r"^(?:remind me to|add task|add a task|add reminder|create task|remember to)\s+(.+)$",
            raw,
            re.IGNORECASE,
        )
        if task_match:
            task_text = task_match.group(1).strip()
            task_id = self.memory.add_task(task_text)
            return CommandResponse(
                text=f"Added task #{task_id}, {current_name}: '{task_text}'.",
                language=lang,
            )

        # List tasks
        if any(p in lowered for p in ("show my tasks", "list tasks", "what are my tasks", "my reminders", "pending tasks", "mere tasks")):
            tasks = self.memory.get_tasks(status="pending")
            if not tasks:
                return CommandResponse(f"{current_name}, you have no pending tasks right now.", language=lang)
            lines = [
                f"- #{t['id']}: {t['title']}" + (f" (Due: {t['due_time']})" if t["due_time"] else "")
                for t in tasks[:12]
            ]
            return CommandResponse("Your pending tasks:\n" + "\n".join(lines), language=lang)

        # Complete task by ID
        done_match = re.match(r"^(?:complete|finish|done|mark done)\s+task\s+#?(\d+)$", lowered)
        if done_match:
            tid = int(done_match.group(1))
            if self.memory.update_task(tid, status="completed"):
                return CommandResponse(f"Marked task #{tid} as completed, {current_name}.", language=lang)
            return CommandResponse(f"Could not find task #{tid}.", language=lang)

        # Add note or preference
        note_match = re.match(r"^(?:take a note|note down|save note|add note|remember that)\s+(.+)$", raw, re.IGNORECASE)
        if note_match:
            content = note_match.group(1).strip()
            pref_match = re.match(r"^(?:my\s+)?([a-zA-Z\s]{2,30})\s+is\s+(.+)$", content, re.IGNORECASE)
            if pref_match and raw.lower().startswith("remember that"):
                pkey = pref_match.group(1).strip()
                pval = pref_match.group(2).strip()
                self.memory.set_preference(pkey, pval)
                return CommandResponse(f"Got it {current_name}! I'll remember that your {pkey} is {pval}.", language=lang)
            title = " ".join(content.split()[:5])
            nid = self.memory.add_note(title=title, content=content)
            return CommandResponse(f"Saved note #{nid}: '{content}'.", language=lang)

        # Show notes
        if lowered in ("show my notes", "list notes", "what are my notes"):
            notes = self.memory.get_notes()
            if not notes:
                return CommandResponse("You don't have any saved notes yet.", language=lang)
            lines = [f"- #{n['id']} [{n['title']}]: {n['content']}" for n in notes[:10]]
            return CommandResponse("Your saved notes:\n" + "\n".join(lines), language=lang)

        # Clear history (sensitive -> confirm)
        if lowered in ("clear conversation history", "clear chat history", "forget our conversation"):
            def _do_clear() -> AutomationResult:
                count = self.memory.clear_conversations()
                return AutomationResult(True, f"Cleared {count} conversation message(s) from memory.")

            self._pending_action = _do_clear
            prompt = "Are you sure you want to permanently clear all conversation history? Say 'yes' or click Confirm."
            return CommandResponse(
                text=prompt,
                language=lang,
                requires_confirmation=True,
                confirmation_prompt=prompt,
            )

        return None

    # ------------------------------------------------------------------
    # Automation Commands
    # ------------------------------------------------------------------

    def _try_automation_command(self, raw: str, lowered: str, lang: str) -> AutomationResult | None:
        # Date & Time (English, Hindi, Hinglish)
        if any(
            phrase in lowered
            for phrase in (
                "what time is it", "current time", "tell me the time", "time now", "abhi time kya", "kitne baje",
                "what is the date", "today's date", "todays date", "date today", "aaj ka date", "aaj ki date",
                "aaj ki tarikh", "aaj ka din", "date kya hai", "date and time", "समय क्या", "आज की तारीख",
            )
        ):
            return self.automation.get_current_datetime(language=lang)

        # System status
        if any(phrase in lowered for phrase in ("system status", "cpu usage", "ram usage", "battery status", "battery level")):
            return self.automation.get_system_status()

        # Screenshot & Show desktop
        if "screenshot" in lowered:
            return self.automation.take_screenshot()
        if lowered in ("show desktop", "minimize all", "minimize all windows"):
            return self.automation.show_desktop()

        # Sensitive power actions
        if lowered in ("lock screen", "lock computer", "lock laptop", "lock my laptop", "lock windows"):
            return self.automation.request_power_action("lock")
        if lowered in ("sleep computer", "put laptop to sleep", "sleep windows"):
            return self.automation.request_power_action("sleep")
        if lowered in ("restart computer", "restart laptop", "restart windows"):
            return self.automation.request_power_action("restart")
        if lowered in ("shutdown computer", "shut down computer", "shutdown laptop", "shut down laptop"):
            return self.automation.request_power_action("shutdown")

        # Volume control
        vol_set = re.search(r"(?:set\s+)?volume\s+(?:to\s+)?(\d{1,3})\s*%?", lowered)
        if vol_set:
            return self.automation.control_volume("set", level=int(vol_set.group(1)))
        if any(p in lowered for p in ("volume up", "increase volume", "turn up volume", "louder", "awaz badhao")):
            return self.automation.control_volume("up")
        if any(p in lowered for p in ("volume down", "decrease volume", "lower volume", "quieter", "awaz kam")):
            return self.automation.control_volume("down")
        if lowered in ("mute", "mute volume", "mute audio", "mute sound"):
            return self.automation.control_volume("mute")
        if lowered in ("unmute", "unmute volume", "unmute audio", "unmute sound"):
            return self.automation.control_volume("unmute")

        # Approved Python script commands
        if lowered in ("list scripts", "show scripts", "approved scripts"):
            scripts = self.automation.list_approved_scripts()
            if not scripts:
                return AutomationResult(True, f"No Python scripts found in {self.automation.approved_scripts_dir}.")
            names = ", ".join(s.name for s in scripts)
            return AutomationResult(True, f"Approved scripts in `scripts/`: {names}")

        script_match = re.match(r"^(?:run|execute)\s+(?:python\s+)?script\s+(.+)$", raw, re.IGNORECASE)
        if script_match:
            return self.automation.request_run_script(script_match.group(1).strip())

        # Search files/folders
        file_match = re.match(
            r"^(?:search|find)\s+(?:for\s+)?(?:files?|folders?)\s+(?:named\s+|called\s+|for\s+)?(.+)$",
            raw,
            re.IGNORECASE,
        )
        if file_match:
            return self.automation.search_files(file_match.group(1).strip())

        # Search Google / YouTube
        yt_match = re.match(r"^(?:search\s+youtube\s+for|play\s+on\s+youtube|youtube\s+search)\s+(.+)$", raw, re.IGNORECASE)
        if yt_match:
            return self.automation.search_web(yt_match.group(1).strip(), engine="youtube")

        google_match = re.match(r"^(?:search\s+google\s+for|google\s+search|search\s+web\s+for)\s+(.+)$", raw, re.IGNORECASE)
        if google_match:
            return self.automation.search_web(google_match.group(1).strip(), engine="google")

        # Open website or application
        open_match = re.match(r"^(?:open|launch|start)\s+(.+)$", raw, re.IGNORECASE)
        if open_match:
            target = open_match.group(1).strip().strip(".")
            target_lower = target.lower()
            if target_lower in self.automation.WEBSITES or ("." in target and " " not in target) or target_lower.startswith("website "):
                clean_site = re.sub(r"^website\s+", "", target, flags=re.IGNORECASE).strip()
                return self.automation.open_website(clean_site)
            return self.automation.open_application(target)

        # Close application (asks confirmation)
        close_match = re.match(r"^(?:close|quit|exit|kill)\s+(.+)$", raw, re.IGNORECASE)
        if close_match:
            target = close_match.group(1).strip().strip(".")
            if target.lower() not in ("jarvis", "yourself", "assistant"):
                return self.automation.request_close_application(target)

        return None

    @staticmethod
    def _detect_language(text: str, preferred: str) -> str:
        if preferred in ("en", "hi"):
            return preferred
        return VoiceListener.detect_spoken_language(text)
