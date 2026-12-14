"""Windows computer automation module for JARVIS.

Provides safe wrappers for opening/closing applications, launching websites,
searching files and folders, reporting date/time and system stats, controlling
volume, performing Windows actions, and running approved Python scripts.
Sensitive actions return a confirmation prompt before execution.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import webbrowser
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None

try:
    import pyautogui
    pyautogui.FAILSAFE = True
except Exception:  # pragma: no cover
    pyautogui = None


@dataclass
class AutomationResult:
    """Outcome of an automation action, with optional confirmation request."""

    success: bool
    message: str
    requires_confirmation: bool = False
    confirmation_prompt: str = ""
    pending_action: Callable[[], "AutomationResult"] | None = None


class WindowsAutomation:
    """Executes Windows desktop, web, file, volume, and script automation."""

    APP_LAUNCHERS: dict[str, list[str]] = {
        "notepad": ["notepad.exe"],
        "calculator": ["calc.exe"],
        "calc": ["calc.exe"],
        "vs code": ["code"],
        "vscode": ["code"],
        "visual studio code": ["code"],
        "chrome": ["chrome"],
        "google chrome": ["chrome"],
        "edge": ["msedge"],
        "microsoft edge": ["msedge"],
        "explorer": ["explorer.exe"],
        "file explorer": ["explorer.exe"],
        "cmd": ["cmd.exe"],
        "command prompt": ["cmd.exe"],
        "powershell": ["powershell.exe"],
        "terminal": ["wt.exe"],
        "windows terminal": ["wt.exe"],
        "task manager": ["taskmgr.exe"],
        "paint": ["mspaint.exe"],
        "settings": ["ms-settings:"],
        "word": ["winword"],
        "excel": ["excel"],
    }

    APP_PROCESS_NAMES: dict[str, tuple[str, ...]] = {
        "notepad": ("notepad.exe",),
        "calculator": ("CalculatorApp.exe", "calc.exe"),
        "calc": ("CalculatorApp.exe", "calc.exe"),
        "vs code": ("Code.exe",),
        "vscode": ("Code.exe",),
        "visual studio code": ("Code.exe",),
        "chrome": ("chrome.exe",),
        "google chrome": ("chrome.exe",),
        "edge": ("msedge.exe",),
        "microsoft edge": ("msedge.exe",),
        "paint": ("mspaint.exe",),
        "task manager": ("Taskmgr.exe",),
        "word": ("WINWORD.EXE",),
        "excel": ("EXCEL.EXE",),
    }

    WEBSITES: dict[str, str] = {
        "google": "https://www.google.com",
        "youtube": "https://www.youtube.com",
        "gmail": "https://mail.google.com",
        "github": "https://github.com",
        "stackoverflow": "https://stackoverflow.com",
        "stack overflow": "https://stackoverflow.com",
        "wikipedia": "https://www.wikipedia.org",
        "chatgpt": "https://chatgpt.com",
    }

    def __init__(self, approved_scripts_dir: Path, screenshots_dir: Path | None = None) -> None:
        self.approved_scripts_dir = Path(approved_scripts_dir).resolve()
        self.approved_scripts_dir.mkdir(parents=True, exist_ok=True)
        self.screenshots_dir = screenshots_dir or (Path.home() / "Pictures" / "JARVIS_Screenshots")

    # ------------------------------------------------------------------
    # Date, Time, System Status
    # ------------------------------------------------------------------

    def get_current_datetime(self, language: str = "en") -> AutomationResult:
        """Return formatted current date and time in English, Hindi, or Hinglish."""
        now = datetime.now()
        if language == "hi":
            formatted = now.strftime("आज की तारीख %d %B %Y है और अभी समय %I:%M %p है।")
        elif language == "hinglish":
            formatted = f"Sir, aaj {now.day} {now.strftime('%B %Y')} hai, aur abhi time {now.strftime('%I:%M %p')} ho raha hai."
        else:
            formatted = now.strftime("Today is %A, %B %d, %Y, and the current time is %I:%M %p.")
        return AutomationResult(True, formatted)

    def get_system_status(self) -> AutomationResult:
        """Report CPU, RAM, and battery usage if psutil is installed."""
        if psutil is None:
            return AutomationResult(False, "System metrics require `psutil`.")
        cpu = psutil.cpu_percent(interval=0.3)
        mem = psutil.virtual_memory()
        parts = [f"CPU usage is {cpu:.0f}%", f"RAM usage is {mem.percent:.0f}%"]
        battery = psutil.sensors_battery()
        if battery is not None:
            plug_state = "plugged in" if battery.power_plugged else "on battery"
            parts.append(f"Battery is at {battery.percent:.0f}% ({plug_state})")
        return AutomationResult(True, ", ".join(parts) + ".")

    # ------------------------------------------------------------------
    # Applications (Open / Close)
    # ------------------------------------------------------------------

    def open_application(self, app_name: str) -> AutomationResult:
        """Launch a known Windows application by friendly name."""
        key = app_name.strip().lower()
        candidates = self.APP_LAUNCHERS.get(key)

        # Special fallback for VS Code default Windows path if `code` is not on PATH
        if key in ("vs code", "vscode", "visual studio code") and shutil.which("code") is None:
            local_vscode = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Microsoft VS Code" / "Code.exe"
            if local_vscode.exists():
                candidates = [str(local_vscode)]

        if candidates:
            target = candidates[0]
            try:
                if target.endswith(":"):
                    os.startfile(target)  # e.g., ms-settings:
                elif shutil.which(target) or Path(target).exists():
                    subprocess.Popen([target], shell=False)
                else:
                    os.startfile(target)
                return AutomationResult(True, f"Opening {app_name.strip().title()}.")
            except Exception as exc:
                return AutomationResult(False, f"Could not open {app_name}: {exc}")

        # Generic Windows Start / PATH launch attempt
        exe_match = shutil.which(key) or shutil.which(f"{key}.exe")
        if exe_match:
            try:
                subprocess.Popen([exe_match], shell=False)
                return AutomationResult(True, f"Opening {app_name.strip()}.")
            except Exception as exc:
                return AutomationResult(False, f"Failed to start {app_name}: {exc}")

        try:
            os.startfile(key)
            return AutomationResult(True, f"Opening {app_name.strip()}.")
        except Exception:
            return AutomationResult(
                False,
                f"I couldn't find an application named '{app_name}'. Try Notepad, Calculator, VS Code, Chrome, or Edge.",
            )

    def request_close_application(self, app_name: str) -> AutomationResult:
        """Ask confirmation before terminating a running application."""
        clean = app_name.strip()
        return AutomationResult(
            success=True,
            message="",
            requires_confirmation=True,
            confirmation_prompt=f"Are you sure you want me to close {clean}? Unsaved work might be lost. Say 'yes' or click Confirm.",
            pending_action=lambda: self.close_application(clean),
        )

    def close_application(self, app_name: str) -> AutomationResult:
        """Close all matching processes for an application."""
        key = app_name.strip().lower()
        targets = self.APP_PROCESS_NAMES.get(key, (f"{key}.exe", key))

        if psutil is not None:
            terminated = 0
            target_lower = {t.lower() for t in targets}
            for proc in psutil.process_iter(["name"]):
                try:
                    pname = (proc.info.get("name") or "").lower()
                    if pname in target_lower or pname.replace(".exe", "") == key:
                        proc.terminate()
                        terminated += 1
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
            if terminated > 0:
                return AutomationResult(True, f"Closed {app_name.strip()} ({terminated} process(es)).")
            return AutomationResult(False, f"{app_name.strip()} does not appear to be running.")

        # Fallback to taskkill
        for image_name in targets:
            res = subprocess.run(
                ["taskkill", "/IM", image_name, "/F"],
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode == 0:
                return AutomationResult(True, f"Closed {app_name.strip()}.")
        return AutomationResult(False, f"Could not close {app_name.strip()} (not running or access denied).")

    # ------------------------------------------------------------------
    # Websites & Web Search
    # ------------------------------------------------------------------

    def open_website(self, site_or_url: str) -> AutomationResult:
        """Open a named site or arbitrary URL in the default browser."""
        raw = site_or_url.strip()
        lowered = raw.lower()

        if lowered in self.WEBSITES:
            url = self.WEBSITES[lowered]
            webbrowser.open(url)
            return AutomationResult(True, f"Opening {raw.title()}.")

        url = raw
        if not url.startswith(("http://", "https://")):
            if "." in url and " " not in url:
                url = f"https://{url}"
            else:
                return self.search_web(raw)

        webbrowser.open(url)
        return AutomationResult(True, f"Opening {url}.")

    def search_web(self, query: str, engine: str = "google") -> AutomationResult:
        """Open a browser search on Google or YouTube."""
        from urllib.parse import quote_plus

        encoded = quote_plus(query.strip())
        if engine.lower() == "youtube":
            url = f"https://www.youtube.com/results?search_query={encoded}"
            webbrowser.open(url)
            return AutomationResult(True, f"Searching YouTube for '{query.strip()}'.")
        url = f"https://www.google.com/search?q={encoded}"
        webbrowser.open(url)
        return AutomationResult(True, f"Searching Google for '{query.strip()}'.")

    # ------------------------------------------------------------------
    # File & Folder Search
    # ------------------------------------------------------------------

    def search_files(self, query: str, max_results: int = 12) -> AutomationResult:
        """Search common user folders (Desktop, Documents, Downloads, workspace) for matching names."""
        needle = query.strip().lower()
        if not needle:
            return AutomationResult(False, "Please tell me what file or folder name to search for.")

        home = Path.home()
        search_roots = [
            home / "Desktop",
            home / "Documents",
            home / "Downloads",
            self.approved_scripts_dir.parent,
        ]
        matches: list[str] = []

        for root in search_roots:
            if not root.exists():
                continue
            for dirpath, dirnames, filenames in os.walk(root):
                # Skip noisy virtual environments and hidden folders
                dirnames[:] = [
                    d for d in dirnames
                    if not d.startswith(".") and d.lower() not in ("node_modules", "__pycache__", ".venv", "venv")
                ]
                for dname in dirnames:
                    if needle in dname.lower():
                        matches.append(str(Path(dirpath) / dname))
                        if len(matches) >= max_results:
                            break
                for fname in filenames:
                    if needle in fname.lower():
                        matches.append(str(Path(dirpath) / fname))
                        if len(matches) >= max_results:
                            break
                if len(matches) >= max_results:
                    break
            if len(matches) >= max_results:
                break

        if not matches:
            return AutomationResult(False, f"No files or folders matching '{query.strip()}' were found in your user folders.")

        formatted = "\n".join(f"- {m}" for m in matches)
        return AutomationResult(True, f"Found {len(matches)} match(es) for '{query.strip()}':\n{formatted}")

    # ------------------------------------------------------------------
    # Volume Control
    # ------------------------------------------------------------------

    def control_volume(self, action: str, level: int | None = None) -> AutomationResult:
        """Control Windows master audio volume ('up', 'down', 'mute', 'unmute', 'set')."""
        action = action.lower().strip()

        # Try exact Core Audio control via pycaw first
        endpoint = self._get_pycaw_volume_interface()
        if endpoint is not None:
            try:
                if action == "mute":
                    endpoint.SetMute(1, None)
                    return AutomationResult(True, "System volume muted.")
                if action == "unmute":
                    endpoint.SetMute(0, None)
                    return AutomationResult(True, "System volume unmuted.")
                if action == "set" and level is not None:
                    clamped = max(0, min(100, level))
                    endpoint.SetMasterVolumeLevelScalar(clamped / 100.0, None)
                    endpoint.SetMute(0, None)
                    return AutomationResult(True, f"System volume set to {clamped}%.")
                if action == "up":
                    current = endpoint.GetMasterVolumeLevelScalar()
                    new_val = min(1.0, current + 0.1)
                    endpoint.SetMasterVolumeLevelScalar(new_val, None)
                    endpoint.SetMute(0, None)
                    return AutomationResult(True, f"Volume increased to {round(new_val * 100)}%.")
                if action == "down":
                    current = endpoint.GetMasterVolumeLevelScalar()
                    new_val = max(0.0, current - 0.1)
                    endpoint.SetMasterVolumeLevelScalar(new_val, None)
                    return AutomationResult(True, f"Volume decreased to {round(new_val * 100)}%.")
            except Exception:
                pass

        # Fallback via PyAutoGUI media keys
        if pyautogui is not None:
            if action == "mute":
                pyautogui.press("volumemute")
                return AutomationResult(True, "Toggled system mute.")
            if action == "unmute":
                pyautogui.press("volumemute")
                return AutomationResult(True, "Toggled system mute.")
            if action == "up":
                for _ in range(5):
                    pyautogui.press("volumeup")
                return AutomationResult(True, "Increased system volume.")
            if action == "down":
                for _ in range(5):
                    pyautogui.press("volumedown")
                return AutomationResult(True, "Decreased system volume.")

        return AutomationResult(False, "Volume control requires `pycaw` or `pyautogui` on Windows.")

    @staticmethod
    def _get_pycaw_volume_interface():
        """Return IAudioEndpointVolume interface if pycaw/comtypes are installed."""
        try:
            from ctypes import POINTER, cast
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            return cast(interface, POINTER(IAudioEndpointVolume))
        except Exception:
            return None

    # ------------------------------------------------------------------
    # Windows Operations & Screenshots
    # ------------------------------------------------------------------

    def take_screenshot(self) -> AutomationResult:
        """Capture the screen and save a timestamped PNG."""
        if pyautogui is None:
            return AutomationResult(False, "Screenshot requires `pyautogui` and `Pillow`.")
        try:
            self.screenshots_dir.mkdir(parents=True, exist_ok=True)
            filename = f"jarvis_screenshot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
            out_path = self.screenshots_dir / filename
            img = pyautogui.screenshot()
            img.save(out_path)
            return AutomationResult(True, f"Screenshot saved to {out_path}")
        except Exception as exc:
            return AutomationResult(False, f"Could not take screenshot: {exc}")

    def show_desktop(self) -> AutomationResult:
        """Minimize all windows using Win+D."""
        if pyautogui is None:
            return AutomationResult(False, "Window control requires `pyautogui`.")
        pyautogui.hotkey("win", "d")
        return AutomationResult(True, "Minimized windows to show desktop.")

    def request_power_action(self, action: str) -> AutomationResult:
        """Request confirmation before lock, sleep, restart, or shutdown."""
        clean = action.lower().strip()
        prompts = {
            "lock": "Confirm locking your Windows screen?",
            "sleep": "Confirm putting your laptop to sleep?",
            "restart": "Confirm restarting your Windows laptop? Unsaved work will be lost.",
            "shutdown": "Confirm shutting down your Windows laptop? Unsaved work will be lost.",
        }
        return AutomationResult(
            success=True,
            message="",
            requires_confirmation=True,
            confirmation_prompt=f"{prompts.get(clean, 'Confirm system power action?')} Say 'yes' or click Confirm.",
            pending_action=lambda: self.execute_power_action(clean),
        )

    def execute_power_action(self, action: str) -> AutomationResult:
        """Execute a confirmed Windows power/session operation."""
        clean = action.lower().strip()
        try:
            if clean == "lock":
                ctypes.windll.user32.LockWorkStation()
                return AutomationResult(True, "Locking your Windows workstation.")
            if clean == "sleep":
                subprocess.run(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"], check=False)
                return AutomationResult(True, "Putting the system to sleep.")
            if clean == "restart":
                subprocess.run(["shutdown", "/r", "/t", "5"], check=False)
                return AutomationResult(True, "Restarting Windows in 5 seconds.")
            if clean == "shutdown":
                subprocess.run(["shutdown", "/s", "/t", "5"], check=False)
                return AutomationResult(True, "Shutting down Windows in 5 seconds.")
        except Exception as exc:
            return AutomationResult(False, f"Power action '{clean}' failed: {exc}")
        return AutomationResult(False, f"Unsupported power action: {action}")

    # ------------------------------------------------------------------
    # Approved Python Script Execution
    # ------------------------------------------------------------------

    def list_approved_scripts(self) -> list[Path]:
        """List Python scripts located inside the approved scripts directory."""
        return sorted(self.approved_scripts_dir.glob("*.py"))

    def request_run_script(self, script_name_or_path: str) -> AutomationResult:
        """Validate a script is inside the approved folder and ask confirmation."""
        resolved = self._resolve_approved_script(script_name_or_path)
        if resolved is None:
            available = [p.name for p in self.list_approved_scripts()]
            hint = f" Available scripts: {', '.join(available)}" if available else " No scripts found in scripts/."
            return AutomationResult(
                False,
                f"Script '{script_name_or_path}' was not found inside the approved scripts folder ({self.approved_scripts_dir}).{hint}",
            )

        return AutomationResult(
            success=True,
            message="",
            requires_confirmation=True,
            confirmation_prompt=f"Confirm executing approved Python script `{resolved.name}`? Say 'yes' or click Confirm.",
            pending_action=lambda: self.run_approved_script(resolved),
        )

    def _resolve_approved_script(self, script_name_or_path: str) -> Path | None:
        raw = script_name_or_path.strip().strip('"').strip("'")
        if not raw:
            return None
        if not raw.endswith(".py"):
            raw = f"{raw}.py"
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = self.approved_scripts_dir / candidate
        try:
            resolved = candidate.resolve()
        except OSError:
            return None

        # Enforce allowlist boundary: script must live inside approved_scripts_dir
        if resolved.parent != self.approved_scripts_dir and self.approved_scripts_dir not in resolved.parents:
            return None
        if not resolved.is_file():
            return None
        return resolved

    def run_approved_script(self, script_path: Path) -> AutomationResult:
        """Execute an approved Python script with a timeout and capture output."""
        try:
            proc = subprocess.run(
                [sys.executable, str(script_path)],
                cwd=str(self.approved_scripts_dir),
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            output = (proc.stdout or "").strip()
            err = (proc.stderr or "").strip()
            if proc.returncode == 0:
                msg = f"Executed `{script_path.name}` successfully."
                if output:
                    msg += f"\nOutput:\n{output[:800]}"
                return AutomationResult(True, msg)
            return AutomationResult(
                False,
                f"`{script_path.name}` exited with code {proc.returncode}.\n{err[:600] or output[:600]}",
            )
        except subprocess.TimeoutExpired:
            return AutomationResult(False, f"`{script_path.name}` timed out after 30 seconds.")
        except Exception as exc:
            return AutomationResult(False, f"Error running `{script_path.name}`: {exc}")
