"""Real-time Voice Activity Detection (VAD) & speech listener for JARVIS.

Provides a streaming 30ms audio pipeline using sounddevice (or PyAudio fallback)
with dynamic noise-floor calibration, live waveform levels, start/end-of-speech
VAD, real-time barge-in interruption while JARVIS is speaking, echo-tail gating,
and asynchronous Speech-to-Text for English, Hindi, and Hinglish.
"""

from __future__ import annotations

try:
    import audioop
except ImportError:  # pragma: no cover
    audioop = None
import collections
import queue
import re
import threading
import time
from dataclasses import dataclass
from typing import Callable

try:
    import speech_recognition as sr
except ImportError:  # pragma: no cover
    sr = None

try:
    import sounddevice as sd
except ImportError:  # pragma: no cover
    sd = None


SAMPLE_RATE = 16000
SAMPLE_WIDTH = 2  # 16-bit PCM
FRAME_SAMPLES = 480  # 30ms per frame at 16kHz


class _SoundDeviceStreamWrapper:
    """Adapter exposing `.read(frames)` compatible with SpeechRecognition."""

    def __init__(self, stream: "sd.RawInputStream") -> None:
        self._stream = stream

    def read(self, size: int) -> bytes:
        data, _overflowed = self._stream.read(size)
        return bytes(data)


if sr is not None:
    class SoundDeviceMicrophone(sr.AudioSource):
        """Drop-in SpeechRecognition AudioSource backed by `sounddevice`."""

        def __init__(
            self,
            device_index: int | None = None,
            sample_rate: int = SAMPLE_RATE,
            chunk_size: int = FRAME_SAMPLES,
        ) -> None:
            self.device_index = device_index
            self.SAMPLE_RATE = sample_rate
            self.SAMPLE_WIDTH = SAMPLE_WIDTH
            self.CHUNK = chunk_size
            self._raw_stream = None
            self.stream = None

        def __enter__(self) -> "SoundDeviceMicrophone":
            if sd is None:
                raise RuntimeError("sounddevice is not installed.")
            self._raw_stream = sd.RawInputStream(
                samplerate=self.SAMPLE_RATE,
                blocksize=self.CHUNK,
                device=self.device_index,
                channels=1,
                dtype="int16",
            )
            self._raw_stream.start()
            self.stream = _SoundDeviceStreamWrapper(self._raw_stream)
            return self

        def __exit__(self, exc_type, exc_val, exc_tb) -> None:
            try:
                if self._raw_stream is not None:
                    self._raw_stream.stop()
                    self._raw_stream.close()
            finally:
                self._raw_stream = None
                self.stream = None


def list_input_devices() -> list[tuple[int | None, str]]:
    """Return selectable microphone input devices as (device_index, label)."""
    devices: list[tuple[int | None, str]] = [(None, "System Default Microphone")]
    if sd is not None:
        try:
            hostapis = sd.query_hostapis()
            all_devs = sd.query_devices()
            seen_names: set[str] = set()
            for idx, dev in enumerate(all_devs):
                if dev.get("max_input_channels", 0) <= 0:
                    continue
                api_name = hostapis[dev["hostapi"]]["name"]
                if "WDM-KS" in api_name:
                    continue
                raw_name = str(dev.get("name", f"Microphone {idx}")).replace("\r", " ").replace("\n", " ").strip()
                if "Sound Mapper" in raw_name or "Primary Sound Capture" in raw_name:
                    continue
                label = f"{raw_name} ({api_name})"
                if label not in seen_names:
                    seen_names.add(label)
                    devices.append((idx, label))
        except Exception:
            pass
    return devices


@dataclass
class ListenerCallbacks:
    """Callbacks invoked by VoiceListener on state, VAD, or transcription events."""

    on_transcript: Callable[[str, str], None] | None = None  # (text, detected_lang)
    on_status: Callable[[str, str], None] | None = None  # (state, message)
    on_audio_level: Callable[[float], None] | None = None  # 0.0 .. 1.0
    on_wake: Callable[[], None] | None = None
    on_barge_in: Callable[[], None] | None = None  # Interrupt TTS immediately
    on_error: Callable[[str], None] | None = None


class VoiceListener:
    """Real-time two-way microphone listener with VAD and barge-in interruption."""

    HINGLISH_MARKERS = {
        "aaj", "kal", "kya", "hai", "hain", "hoon", "hu", "mera", "meri", "mere",
        "naam", "tumhara", "aapka", "kaun", "kaise", "kaisa", "kaisi", "kab",
        "kahan", "kyun", "kyon", "samjhao", "batao", "bataiye", "karo", "karna",
        "ruko", "pehle", "baad", "mein", "me", "se", "ko", "ka", "ki", "ke",
        "aur", "par", "nahi", "nahin", "haan", "ha", "hanji", "bilkul", "theek",
        "thik", "chalu", "band", "kholo", "dikhao", "likho", "padho", "tarikh",
        "samay", "baje", "sir", "ji",
    }

    def __init__(
        self,
        wake_words: tuple[str, ...] = ("hey jarvis", "ok jarvis", "jarvis"),
        language: str = "auto",
        listen_timeout: float = 5.0,
        phrase_time_limit: float = 15.0,
        ambient_noise_duration: float = 0.5,
        pause_threshold: float = 0.65,
        callbacks: ListenerCallbacks | None = None,
        is_tts_speaking: Callable[[], bool] | None = None,
        tts_elapsed: Callable[[], float] | None = None,
        time_since_tts: Callable[[], float] | None = None,
        get_last_tts_text: Callable[[], str] | None = None,
    ) -> None:
        self.wake_words = tuple(w.lower().strip() for w in wake_words if w.strip())
        self.language = language  # "auto", "en", or "hi"
        self.listen_timeout = listen_timeout
        self.phrase_time_limit = phrase_time_limit
        self.ambient_noise_duration = ambient_noise_duration
        self.pause_threshold = pause_threshold
        self.callbacks = callbacks or ListenerCallbacks()

        # External TTS playback hooks for echo gating & barge-in interruption
        self._is_tts_speaking = is_tts_speaking or (lambda: False)
        self._tts_elapsed = tts_elapsed or (lambda: 0.0)
        self._time_since_tts = time_since_tts or (lambda: 999.0)
        self._get_last_tts_text = get_last_tts_text or (lambda: "")

        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._capture_thread: threading.Thread | None = None
        self._stt_thread: threading.Thread | None = None
        self._stt_queue: queue.Queue[bytes | None] = queue.Queue()
        self._lock = threading.Lock()

        self.continuous_mode: bool = True
        self.require_wake_word: bool = True
        self.input_device_index: int | None = None
        self._active_until: float = 0.0
        self._active_window_seconds: float = 180.0
        self._noise_floor: float = 350.0
        self._last_transcript_norm: str = ""
        self._last_transcript_time: float = 0.0

        self.recognizer = sr.Recognizer() if sr is not None else None
        if self.recognizer is not None:
            self.recognizer.dynamic_energy_threshold = True
            self.recognizer.pause_threshold = self.pause_threshold

    @staticmethod
    def _backend() -> str | None:
        if sr is None:
            return None
        if sd is not None:
            return "sounddevice"
        try:
            import pyaudio  # noqa: F401
            return "pyaudio"
        except ImportError:
            return None

    def _open_microphone(self):
        backend = self._backend()
        if backend == "sounddevice":
            return SoundDeviceMicrophone(device_index=self.input_device_index)
        if backend == "pyaudio":
            return sr.Microphone(device_index=self.input_device_index, sample_rate=SAMPLE_RATE, chunk_size=FRAME_SAMPLES)
        raise RuntimeError("No audio input backend (sounddevice or PyAudio) is available.")

    def set_input_device(self, device_index: int | None) -> None:
        """Select microphone input device; restarts live stream if currently running."""
        was_running = self.is_running()
        self.input_device_index = device_index
        if was_running:
            self.stop()
            time.sleep(0.15)
            self.start(start_active=True)

    def set_continuous_mode(self, enabled: bool) -> None:
        """Enable or disable continuous multi-turn voice listening."""
        self.continuous_mode = bool(enabled)
        if not self.continuous_mode and self.is_running():
            self.stop()
        elif self.continuous_mode and not self.is_running():
            self.start(start_active=True)

    @classmethod
    def is_available(cls) -> tuple[bool, str]:
        """Check whether SpeechRecognition and an audio input device are available."""
        if sr is None:
            return False, "SpeechRecognition package is not installed."
        backend = cls._backend()
        if backend is None:
            return False, "Neither sounddevice nor PyAudio is installed for microphone input."
        try:
            if backend == "sounddevice":
                devices = sd.query_devices()
                inputs = [d for d in devices if d.get("max_input_channels", 0) > 0]
                if not inputs:
                    return False, "No microphone input device was detected on this system."
            else:
                names = sr.Microphone.list_microphone_names()
                if not names:
                    return False, "No microphone device was detected on this system."
        except Exception as exc:
            return False, f"Microphone enumeration failed: {exc}"
        return True, f"Microphone ready ({backend})"

    def set_language(self, language: str) -> None:
        lang = language.lower().strip()
        if lang in ("auto", "en", "hi"):
            self.language = lang

    def set_paused(self, paused: bool) -> None:
        if paused:
            self._pause_event.set()
        else:
            self._pause_event.clear()

    def activate_conversation(self, seconds: float = 180.0) -> None:
        """Keep JARVIS in active two-way conversation mode without repeating wake word."""
        self._active_until = time.monotonic() + seconds

    def deactivate_conversation(self) -> None:
        """Return to wake-word standby mode."""
        self._active_until = 0.0

    def is_running(self) -> bool:
        return (
            self._capture_thread is not None
            and self._capture_thread.is_alive()
            and not self._stop_event.is_set()
        )

    def start(self, start_active: bool = True) -> tuple[bool, str]:
        """Start real-time VAD capture thread and asynchronous STT worker."""
        with self._lock:
            if self.is_running():
                if start_active:
                    self.activate_conversation(self._active_window_seconds)
                return True, "Real-time voice listener is already running."

            available, message = self.is_available()
            if not available:
                self._emit_error(message)
                return False, message

            self._stop_event.clear()
            self._pause_event.clear()
            if start_active:
                self.activate_conversation(self._active_window_seconds)

            self._stt_thread = threading.Thread(
                target=self._stt_worker,
                name="JarvisSTTWorker",
                daemon=True,
            )
            self._stt_thread.start()

            self._capture_thread = threading.Thread(
                target=self._vad_capture_loop,
                name="JarvisVADCapture",
                daemon=True,
            )
            self._capture_thread.start()
            return True, "Real-time two-way voice listener started."

    def stop(self) -> None:
        """Signal the capture and STT worker threads to exit cleanly."""
        self._stop_event.set()
        self._pause_event.clear()
        self._active_until = 0.0
        self._stt_queue.put(None)
        self._emit_status("idle", "Assistant stopped")

    def listen_once(self) -> tuple[str | None, str, str | None]:
        """Perform a single push-to-talk capture (call from a worker thread)."""
        available, message = self.is_available()
        if not available or self.recognizer is None:
            return None, "en", message

        try:
            with self._open_microphone() as source:
                self._emit_status("listening", "Listening... Speak now")
                self.recognizer.adjust_for_ambient_noise(source, duration=0.4)
                audio = self.recognizer.listen(
                    source,
                    timeout=self.listen_timeout,
                    phrase_time_limit=self.phrase_time_limit,
                )
            self._emit_audio_level_from_bytes(audio.get_raw_data())
            self._emit_status("processing", "Transcribing speech...")
            text, lang = self._transcribe(audio)
            if not text:
                return None, lang, "I didn't catch that. Please try speaking again."
            return text, lang, None
        except sr.WaitTimeoutError:
            return None, "en", "No speech detected before timeout."
        except sr.UnknownValueError:
            return None, "en", "Could not understand the audio."
        except sr.RequestError as exc:
            return None, "en", f"Speech recognition service error: {exc}"
        except OSError as exc:
            return None, "en", f"Microphone hardware error: {exc}"
        except Exception as exc:
            return None, "en", f"Unexpected listening error: {exc}"

    # ------------------------------------------------------------------
    # Real-Time Streaming VAD + Barge-In Loop
    # ------------------------------------------------------------------

    def _vad_capture_loop(self) -> None:
        """Continuously read 30ms frames, run VAD, detect barge-in, and queue segments."""
        if self.recognizer is None:
            self._emit_error("SpeechRecognition is unavailable.")
            return

        pre_roll_max = 10  # 300ms pre-roll buffer
        silence_frames_needed = max(12, int(self.pause_threshold / 0.03))
        max_phrase_frames = int(self.phrase_time_limit / 0.03)
        barge_frames_needed = 7  # ~210ms sustained user speech interrupts TTS

        try:
            with self._open_microphone() as source:
                self._emit_status("processing", "Calibrating microphone...")
                self._calibrate_noise_floor(source)
                self._emit_status("listening", f"Listening (mic ready, noise floor {int(self._noise_floor)})")

                pre_roll: collections.deque[bytes] = collections.deque(maxlen=pre_roll_max)
                speech_frames: list[bytes] = []
                recording = False
                speech_streak = 0
                silence_streak = 0
                barge_streak = 0
                frame_counter = 0

                while not self._stop_event.is_set():
                    if self._pause_event.is_set():
                        time.sleep(0.05)
                        continue

                    try:
                        chunk = source.stream.read(FRAME_SAMPLES)
                    except Exception as exc:
                        self._emit_error(f"Microphone stream error: {exc}")
                        break

                    if not chunk:
                        continue

                    rms = float(audioop.rms(chunk, SAMPLE_WIDTH))
                    frame_counter += 1
                    if frame_counter % 2 == 0:
                        self._emit_normalized_level(rms)

                    tts_active = self._is_tts_speaking()

                    # 1. Echo tail guard: wait 0.55s right after JARVIS finishes speaking
                    if not tts_active and not recording and self._time_since_tts() < 0.55:
                        pre_roll.clear()
                        speech_streak = 0
                        barge_streak = 0
                        continue

                    # 2. Barge-in detection while JARVIS is speaking
                    if tts_active and not recording:
                        if self._tts_elapsed() < 0.35:
                            pre_roll.clear()
                            barge_streak = 0
                            continue
                        barge_thresh = max(self._noise_floor * 5.5, self._noise_floor + 85.0)
                        pre_roll.append(chunk)
                        if rms > barge_thresh:
                            barge_streak += 1
                            if barge_streak >= barge_frames_needed:
                                # User interrupted JARVIS! Stop TTS immediately and record.
                                if self.callbacks.on_barge_in:
                                    self.callbacks.on_barge_in()
                                recording = True
                                speech_frames = list(pre_roll)
                                pre_roll.clear()
                                silence_streak = 0
                                barge_streak = 0
                                self._emit_status("listening", "Listening (interrupted)...")
                        else:
                            barge_streak = 0
                        continue

                    # 3. Normal idle/active VAD (adaptive to quiet laptop mics!)
                    speech_thresh = max(self._noise_floor * 3.0, self._noise_floor + 28.0)

                    if not recording:
                        in_active = time.monotonic() < self._active_until
                        if frame_counter % 25 == 0:
                            if self.require_wake_word and not in_active:
                                self._emit_status("standby", "Say 'Hey JARVIS' to wake me...")
                            else:
                                self._emit_status("listening", "Listening (Two-way voice active)...")

                        pre_roll.append(chunk)
                        if rms > speech_thresh:
                            speech_streak += 1
                            if speech_streak >= 3:  # 90ms speech onset
                                recording = True
                                speech_frames = list(pre_roll)
                                pre_roll.clear()
                                speech_streak = 0
                                silence_streak = 0
                                self._emit_status("listening", "Speech detected — listening...")
                        else:
                            speech_streak = 0
                            # Slowly adapt noise floor only during clean silence
                            self._noise_floor = max(5.0, min(2000.0, self._noise_floor * 0.97 + rms * 0.03))
                    else:
                        speech_frames.append(chunk)
                        if rms > speech_thresh * 0.85:
                            silence_streak = 0
                        else:
                            silence_streak += 1

                        if silence_streak >= silence_frames_needed or len(speech_frames) >= max_phrase_frames:
                            raw_pcm = b"".join(speech_frames)
                            recording = False
                            speech_frames = []
                            silence_streak = 0
                            speech_streak = 0
                            pre_roll.clear()
                            # Send ONLY finalized complete utterances (>= 0.35s) to STT
                            if len(raw_pcm) >= int(SAMPLE_RATE * SAMPLE_WIDTH * 0.35):
                                self._stt_queue.put(raw_pcm)

        except OSError as exc:
            self._emit_error(f"Microphone error: {exc}")
        except Exception as exc:
            self._emit_error(f"Voice listener stopped unexpectedly: {exc}")
        finally:
            self._emit_status("idle", "Microphone off")

    def _calibrate_noise_floor(self, source) -> None:
        samples: list[float] = []
        frames = max(6, int(self.ambient_noise_duration / 0.03))
        for _ in range(frames):
            if self._stop_event.is_set():
                break
            chunk = source.stream.read(FRAME_SAMPLES)
            if chunk:
                samples.append(float(audioop.rms(chunk, SAMPLE_WIDTH)))
        if samples:
            avg = sum(samples) / len(samples)
            self._noise_floor = max(5.0, min(2000.0, avg))

    @staticmethod
    def _boost_quiet_pcm(raw_pcm: bytes) -> bytes:
        """Trim leading/trailing silence and apply bounded auto-gain for quiet mics."""
        try:
            # Trim silent outer 30ms frames so Google STT gets crisp speech
            frame_bytes = FRAME_SAMPLES * SAMPLE_WIDTH
            if len(raw_pcm) > frame_bytes * 6:
                rms_list = [
                    audioop.rms(raw_pcm[i : i + frame_bytes], SAMPLE_WIDTH)
                    for i in range(0, len(raw_pcm) - frame_bytes + 1, frame_bytes)
                ]
                peak_rms = max(rms_list) if rms_list else 0
                gate = max(15.0, peak_rms * 0.15)
                active_indices = [idx for idx, r in enumerate(rms_list) if r >= gate]
                if active_indices:
                    start_idx = max(0, active_indices[0] - 2)
                    end_idx = min(len(rms_list), active_indices[-1] + 3)
                    trimmed = raw_pcm[start_idx * frame_bytes : end_idx * frame_bytes]
                    if len(trimmed) >= frame_bytes * 4:
                        raw_pcm = trimmed

            peak = audioop.max(raw_pcm, SAMPLE_WIDTH)
            if 50 < peak < 6000:
                factor = min(16.0, 16000.0 / float(peak))
                return audioop.mul(raw_pcm, SAMPLE_WIDTH, factor)
        except Exception:
            pass
        return raw_pcm

    @staticmethod
    def clean_transcript_stutter(text: str) -> str:
        """Collapse accidental consecutive duplicate words (e.g. 'hello hello hello' -> 'hello')."""
        cleaned = re.sub(r"\b([\w\u0900-\u097F]+)(?:\s+\1\b)+", r"\1", text.strip(), flags=re.IGNORECASE)
        return re.sub(r"\s+", " ", cleaned).strip()

    def _is_speaker_echo(self, text: str) -> bool:
        """Detect when the mic picked up JARVIS's own recent speaker output."""
        if self._time_since_tts() > 4.5:
            return False
        spoken = self._get_last_tts_text().strip()
        if not spoken:
            return False
        heard_words = re.findall(r"[\w\u0900-\u097F]+", text.lower())
        if not heard_words or len(heard_words) > 6:
            return False
        if any(w in ("jarvis", "ruko", "stop", "wait", "yes", "no", "confirm", "cancel") for w in heard_words):
            return False
        spoken_words = set(re.findall(r"[\w\u0900-\u097F]+", spoken.lower()))
        return all(w in spoken_words for w in heard_words)

    def _stt_worker(self) -> None:
        """Transcribe completed VAD audio segments without blocking mic capture."""
        while not self._stop_event.is_set():
            try:
                raw_pcm = self._stt_queue.get(timeout=0.3)
            except queue.Empty:
                continue

            if raw_pcm is None:
                self._stt_queue.task_done()
                break

            try:
                if self.recognizer is None:
                    continue
                boosted_pcm = self._boost_quiet_pcm(raw_pcm)
                audio = sr.AudioData(boosted_pcm, SAMPLE_RATE, SAMPLE_WIDTH)
                self._emit_status("processing", "Understanding speech...")
                try:
                    text, detected_lang = self._transcribe(audio)
                except sr.UnknownValueError:
                    in_active = time.monotonic() < self._active_until
                    if in_active:
                        self._emit_status("listening", "Listening (Two-way voice active)...")
                    else:
                        self._emit_status("standby", "Say 'Hey JARVIS' to wake me...")
                    continue
                except sr.RequestError as exc:
                    self._emit_error(f"Speech API unreachable: {exc}")
                    continue

                text = self.clean_transcript_stutter(text)
                if not text or self._is_speaker_echo(text):
                    continue

                in_active_window = time.monotonic() < self._active_until
                if self.require_wake_word and not in_active_window:
                    woke, remainder = self.extract_after_wake_word(text)
                    if not woke:
                        self._emit_status("standby", "Say 'Hey JARVIS' to wake me...")
                        continue
                    if self.continuous_mode:
                        self.activate_conversation(self._active_window_seconds)
                    if self.callbacks.on_wake:
                        self.callbacks.on_wake()
                    if remainder:
                        self._emit_transcript(remainder, detected_lang)
                    else:
                        self._emit_transcript("__WAKE_ONLY__", detected_lang)
                else:
                    woke, remainder = self.extract_after_wake_word(text)
                    command_text = remainder if woke and remainder else text
                    if woke and not remainder:
                        if self.continuous_mode:
                            self.activate_conversation(self._active_window_seconds)
                        self._emit_transcript("__WAKE_ONLY__", detected_lang)
                        continue
                    if self.continuous_mode:
                        self.activate_conversation(self._active_window_seconds)
                    self._emit_transcript(command_text, detected_lang)
            finally:
                self._stt_queue.task_done()

    # ------------------------------------------------------------------
    # Multilingual STT (English, Hindi & Hinglish)
    # ------------------------------------------------------------------

    def _transcribe(self, audio: "sr.AudioData") -> tuple[str, str]:
        """Recognize speech in English, Hindi, or Hinglish."""
        if self.recognizer is None:
            return "", "en"

        if self.language == "hi":
            text = self.recognizer.recognize_google(audio, language="hi-IN").strip()
            return text, "hi"

        if self.language == "en":
            text = self.recognizer.recognize_google(audio, language="en-IN").strip()
            return text, "en"

        # Auto mode: en-IN accurately captures Indian English AND Hinglish phrases
        try:
            text = self.recognizer.recognize_google(audio, language="en-IN").strip()
            return text, self.detect_spoken_language(text)
        except sr.UnknownValueError:
            text = self.recognizer.recognize_google(audio, language="hi-IN").strip()
            return text, "hi"

    @classmethod
    def detect_spoken_language(cls, text: str) -> str:
        """Detect 'hi' (Devanagari), 'hinglish' (Roman Hindi), or 'en'."""
        if cls._contains_devanagari(text):
            return "hi"
        words = set(re.findall(r"[a-zA-Z]+", text.lower()))
        matches = words & cls.HINGLISH_MARKERS
        if len(matches) >= 2 or (
            len(matches) == 1
            and bool(matches & {"kya", "samjhao", "batao", "bataiye", "ruko", "tarikh", "naam", "tumhara", "mera", "aaj", "kaise"})
        ):
            return "hinglish"
        return "en"

    def extract_after_wake_word(self, text: str) -> tuple[bool, str]:
        """Detect wake word in `text` and return (found, remaining_command)."""
        cleaned = text.strip()
        lowered = cleaned.lower()

        for wake in sorted(self.wake_words, key=len, reverse=True):
            pattern = rf"\b{re.escape(wake)}\b[,:\s-]*"
            match = re.search(pattern, lowered)
            if match:
                remainder = (cleaned[: match.start()] + " " + cleaned[match.end() :]).strip()
                remainder = re.sub(r"\s+", " ", remainder).strip(" ,.!?")
                return True, remainder
        return False, cleaned

    @staticmethod
    def _contains_devanagari(text: str) -> bool:
        return any("\u0900" <= ch <= "\u097F" for ch in text)

    def _emit_normalized_level(self, rms: float) -> None:
        if self.callbacks.on_audio_level:
            baseline = self._noise_floor * 1.2
            span = max(self._noise_floor * 12.0, 220.0)
            normalized = min(1.0, max(0.0, (rms - baseline) / span))
            self.callbacks.on_audio_level(normalized)

    def _emit_audio_level_from_bytes(self, raw: bytes) -> None:
        try:
            rms = float(audioop.rms(raw, SAMPLE_WIDTH))
            self._emit_normalized_level(rms)
        except Exception:
            pass

    def _emit_transcript(self, text: str, lang: str) -> None:
        norm = re.sub(r"\s+", " ", text.strip().lower())
        now = time.monotonic()
        if norm != "__wake_only__" and norm == self._last_transcript_norm and (now - self._last_transcript_time) < 4.0:
            return
        self._last_transcript_norm = norm
        self._last_transcript_time = now
        if self.callbacks.on_transcript:
            self.callbacks.on_transcript(text, lang)

    def _emit_status(self, state: str, message: str) -> None:
        if self.callbacks.on_status:
            self.callbacks.on_status(state, message)

    def _emit_error(self, message: str) -> None:
        if self.callbacks.on_error:
            self.callbacks.on_error(message)
