"""Real-time interruptible Female Text-to-Speech (TTS) engine for JARVIS.

Provides a clear, soft, natural-sounding female voice supporting English,
Hindi, and Hinglish:
- Neural Female Voices via free `edge-tts` (`en-IN-NeerjaNeural` for
  English/Hinglish, `hi-IN-SwaraNeural` for Hindi, `en-US-AriaNeural` for US
  English) decoded in-memory to 44.1kHz PCM via `miniaudio`.
- Automatic offline fallback to Windows Female SAPI5 (`Microsoft Zira Desktop`)
  or direct selection of offline Windows Female mode in Settings.
- Callback-based `sounddevice.RawOutputStream` for <25ms barge-in interruption,
  sentence chunking with natural pauses, speaker selection, and speaking RMS.
"""

from __future__ import annotations

import asyncio
try:
    import audioop
except ImportError:  # pragma: no cover
    audioop = None
import queue
import re
import threading
import time
from dataclasses import dataclass
from typing import Callable

try:
    import sounddevice as sd
except ImportError:  # pragma: no cover
    sd = None

try:
    import edge_tts
except ImportError:  # pragma: no cover
    edge_tts = None

try:
    import miniaudio
except ImportError:  # pragma: no cover
    miniaudio = None

try:
    import comtypes
    import comtypes.client
except ImportError:  # pragma: no cover
    comtypes = None

try:
    import pyttsx3
except ImportError:  # pragma: no cover
    pyttsx3 = None


TTS_SAMPLE_RATE = 44100
TTS_SAMPLE_WIDTH = 2
TTS_CHUNK_SAMPLES = 1024  # ~23ms low-latency chunks at native 44.1kHz
SAFT_44KHZ_16BIT_MONO = 34


VOICE_PROFILES: dict[str, str] = {
    "auto": "Auto Female (Neerja/Swara Neural + Offline Zira)",
    "neerja": "Neerja Female (Indian English / Hinglish)",
    "swara": "Swara Female (Hindi / Hinglish)",
    "aria": "Aria Female (Soft US English)",
    "zira": "Microsoft Zira (Offline Windows Female)",
}


_DEVANAGARI_VOWELS = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo",
    "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au",
    "अं": "an", "अः": "ah",
}
_DEVANAGARI_MATRAS = {
    "ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo",
    "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
    "ं": "n", "ँ": "n", "ः": "h", "्": "",
}
_DEVANAGARI_CONSONANTS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "ng",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "ny",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "व": "v", "श": "sh",
    "ष": "sh", "स": "s", "ह": "h",
    "क़": "q", "ख़": "kh", "ग़": "g", "ज़": "z", "ड़": "r", "ढ़": "rh", "फ़": "f",
    "।": ".", "॥": ".",
}


@dataclass
class SpeechJob:
    """Queued speech item tied to an interruption generation."""

    text: str
    language: str
    generation: int


def list_output_devices() -> list[tuple[int | None, str]]:
    """Return selectable speaker/headphone output devices as (device_index, label)."""
    devices: list[tuple[int | None, str]] = [(None, "System Default Speaker")]
    if sd is None:
        return devices
    try:
        hostapis = sd.query_hostapis()
        all_devs = sd.query_devices()
        seen_names: set[str] = set()
        for idx, dev in enumerate(all_devs):
            if dev.get("max_output_channels", 0) <= 0:
                continue
            api_name = hostapis[dev["hostapi"]]["name"]
            if "WDM-KS" in api_name:
                continue
            raw_name = str(dev.get("name", f"Speaker {idx}")).replace("\r", " ").replace("\n", " ").strip()
            if "Sound Mapper" in raw_name or "Primary Sound Driver" in raw_name:
                continue
            label = f"{raw_name} ({api_name})"
            if label not in seen_names:
                seen_names.add(label)
                devices.append((idx, label))
    except Exception:
        pass
    return devices


class VoiceEngine:
    """Thread-safe, chunked, instantly interruptible female TTS engine."""

    def __init__(
        self,
        rate: int = 175,
        volume: float = 1.0,
        voice_profile: str = "auto",
        output_device_index: int | None = None,
        on_speaking_change: Callable[[bool], None] | None = None,
        on_speaking_level: Callable[[float], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        self.rate = rate
        self.volume = max(0.0, min(1.0, volume))
        self.voice_profile = voice_profile if voice_profile in VOICE_PROFILES else "auto"
        self.output_device_index = output_device_index
        self.on_speaking_change = on_speaking_change
        self.on_speaking_level = on_speaking_level
        self.on_error = on_error
        self.muted: bool = False

        self._lock = threading.Lock()
        self._generation: int = 0
        self._queue: queue.Queue[SpeechJob | None] = queue.Queue()
        self._stop_worker_event = threading.Event()
        self._speaking = False
        self._speaking_started_at: float = 0.0
        self._last_speech_ended_at: float = 0.0
        self._last_spoken_text: str = ""

        self._sp_voice = None
        self._female_english_token = None
        self._female_hindi_token = None
        self._pyttsx_engine = None
        self._backend_status: str = "Initializing female voice..."
        self._active_voice_label: str = VOICE_PROFILES.get(self.voice_profile, "Female Voice")

        self._worker = threading.Thread(
            target=self._run_worker,
            name="JarvisTTSWorker",
            daemon=True,
        )
        self._worker.start()

    @staticmethod
    def is_available() -> bool:
        return (
            (edge_tts is not None and miniaudio is not None and sd is not None)
            or (comtypes is not None and sd is not None)
            or (pyttsx3 is not None)
        )

    def get_status(self) -> tuple[bool, str]:
        """Return (is_ready, human_readable_speaker_status)."""
        if sd is None and pyttsx3 is None:
            return False, "No TTS/speaker backend installed"
        if sd is not None:
            try:
                devs = [d for d in sd.query_devices() if d.get("max_output_channels", 0) > 0]
                if not devs:
                    return False, "No speaker output device detected"
            except Exception as exc:
                return False, f"Speaker error: {exc}"
        return True, self._backend_status

    def set_output_device(self, device_index: int | None) -> None:
        self.output_device_index = device_index

    def set_voice_profile(self, profile: str) -> None:
        """Select female voice profile ('auto', 'neerja', 'swara', 'aria', 'zira')."""
        key = profile.strip().lower()
        if key in VOICE_PROFILES:
            self.voice_profile = key
            self._active_voice_label = VOICE_PROFILES[key]

    def is_speaking(self) -> bool:
        return self._speaking

    def speaking_elapsed(self) -> float:
        if not self._speaking:
            return 0.0
        return max(0.0, time.monotonic() - self._speaking_started_at)

    def time_since_last_speech(self) -> float:
        if self._speaking:
            return 0.0
        if self._last_speech_ended_at == 0.0:
            return 999.0
        return max(0.0, time.monotonic() - self._last_speech_ended_at)

    def get_last_spoken_text(self) -> str:
        """Return the most recently spoken cleaned text (used for echo suppression)."""
        return self._last_spoken_text

    def speak(self, text: str, language: str = "auto", interrupt_previous: bool = False) -> None:
        """Queue text to be spoken aloud in a natural female voice."""
        cleaned = self._clean_for_speech(text)
        if not cleaned or self.muted:
            return
        self._last_spoken_text = cleaned
        with self._lock:
            if interrupt_previous:
                self._generation += 1
                self._drain_queue_locked()
            gen = self._generation
        self._queue.put(SpeechJob(text=cleaned, language=language, generation=gen))

    def stop_speaking(self) -> None:
        """Immediately silence current speaker playback and cancel queued speech."""
        with self._lock:
            self._generation += 1
            self._drain_queue_locked()
        self._set_speaking(False)

    def _drain_queue_locked(self) -> None:
        while not self._queue.empty():
            try:
                item = self._queue.get_nowait()
                self._queue.task_done()
                if item is None:
                    self._queue.put(None)
                    break
            except queue.Empty:
                break

    def set_muted(self, muted: bool) -> None:
        self.muted = muted
        if muted:
            self.stop_speaking()

    def set_rate(self, rate: int) -> None:
        self.rate = max(100, min(280, int(rate)))

    def set_volume(self, volume: float) -> None:
        self.volume = max(0.0, min(1.0, float(volume)))

    def shutdown(self) -> None:
        self.stop_speaking()
        self._stop_worker_event.set()
        self._queue.put(None)

    # ------------------------------------------------------------------
    # Dedicated Worker Thread
    # ------------------------------------------------------------------

    def _run_worker(self) -> None:
        if comtypes is not None:
            try:
                comtypes.CoInitialize()
            except Exception:
                pass

        has_sapi = False
        if comtypes is not None and sd is not None:
            try:
                self._sp_voice = comtypes.client.CreateObject("SAPI.SpVoice")
                self._discover_sapi_female_voices(self._sp_voice)
                has_sapi = True
            except Exception as exc:
                self._sp_voice = None
                self._backend_status = f"SAPI5 init failed ({exc})"

        has_neural = edge_tts is not None and miniaudio is not None and sd is not None
        if has_neural and has_sapi:
            self._backend_status = "Female TTS ready (Neerja/Swara + Offline Zira)"
        elif has_neural:
            self._backend_status = "Female TTS ready (Neerja/Swara Neural)"
        elif has_sapi:
            self._backend_status = "Female TTS ready (Offline Microsoft Zira)"
        elif pyttsx3 is not None:
            try:
                self._pyttsx_engine = pyttsx3.init()
                self._select_pyttsx_female_voice(self._pyttsx_engine)
                self._backend_status = "Female TTS ready (pyttsx3)"
            except Exception as exc:
                self._pyttsx_engine = None
                self._backend_status = f"TTS init error: {exc}"
                if self.on_error:
                    self.on_error(f"Could not initialize speaker TTS: {exc}")
                return

        try:
            while not self._stop_worker_event.is_set():
                try:
                    job = self._queue.get(timeout=0.25)
                except queue.Empty:
                    continue

                if job is None:
                    self._queue.task_done()
                    break

                if self.muted or job.generation != self._generation:
                    self._queue.task_done()
                    continue

                try:
                    if sd is not None and (has_neural or has_sapi):
                        self._speak_chunked_female(job)
                    else:
                        self._speak_pyttsx_fallback(job)
                except Exception as exc:
                    if self.on_error:
                        self.on_error(f"Speaker playback error: {exc}")
                finally:
                    self._set_speaking(False)
                    self._queue.task_done()
        finally:
            if comtypes is not None:
                try:
                    comtypes.CoUninitialize()
                except Exception:
                    pass

    def _select_neural_voice_name(self, text: str, language: str) -> str:
        """Choose the most natural female neural voice for English, Hindi, or Hinglish."""
        if self.voice_profile == "neerja":
            return "en-IN-NeerjaNeural"
        if self.voice_profile == "swara":
            return "hi-IN-SwaraNeural"
        if self.voice_profile == "aria":
            return "en-US-AriaNeural"

        resolved = self._resolve_language(text, language)
        if resolved == "hi" or any("\u0900" <= ch <= "\u097F" for ch in text):
            return "hi-IN-SwaraNeural"
        # Neerja speaks both English and Hinglish softly and naturally
        return "en-IN-NeerjaNeural"

    def _edge_rate_string(self) -> str:
        pct = round(((self.rate - 175) / 175.0) * 65.0)
        pct = max(-35, min(45, pct))
        return f"+{pct}%" if pct >= 0 else f"{pct}%"

    def _synth_neural_pcm(self, sentence: str, voice_name: str) -> bytes | None:
        """Synthesize one sentence via free edge-tts neural female voice and decode to 44.1kHz PCM."""
        if edge_tts is None or miniaudio is None:
            return None
        rate_str = self._edge_rate_string()

        async def _fetch_mp3() -> bytes:
            comm = edge_tts.Communicate(sentence, voice=voice_name, rate=rate_str)
            mp3_buf = bytearray()
            async for chunk in comm.stream():
                if chunk.get("type") == "audio":
                    mp3_buf.extend(chunk["data"])
            return bytes(mp3_buf)

        try:
            mp3_bytes = asyncio.run(_fetch_mp3())
            if not mp3_bytes:
                return None
            decoded = miniaudio.decode(
                mp3_bytes,
                output_format=miniaudio.SampleFormat.SIGNED16,
                nchannels=1,
                sample_rate=TTS_SAMPLE_RATE,
            )
            pcm = bytes(decoded.samples)
            if self.volume < 0.99:
                pcm = audioop.mul(pcm, TTS_SAMPLE_WIDTH, self.volume)
            return pcm
        except Exception:
            return None

    def _synth_sapi_female_pcm(self, sentence: str, lang: str) -> bytes:
        """Offline Windows SAPI5 female voice synthesis (Microsoft Zira)."""
        if self._sp_voice is None or comtypes is None:
            return b""

        if lang == "hi" and self._female_hindi_token is not None:
            self._sp_voice.Voice = self._female_hindi_token
            spoken_text = sentence
        else:
            if self._female_english_token is not None:
                self._sp_voice.Voice = self._female_english_token
            spoken_text = (
                self._transliterate_devanagari(sentence)
                if any("\u0900" <= ch <= "\u097F" for ch in sentence)
                else sentence
            )

        sapi_rate = max(-6, min(6, round((self.rate - 175) / 16)))
        self._sp_voice.Rate = sapi_rate
        self._sp_voice.Volume = max(0, min(100, round(self.volume * 100)))

        ms = comtypes.client.CreateObject("SAPI.SpMemoryStream")
        ms.Format.Type = SAFT_44KHZ_16BIT_MONO
        self._sp_voice.AudioOutputStream = ms
        self._sp_voice.Speak(spoken_text, 0)
        return bytes(ms.GetData())

    def _synth_sentence(self, sentence: str, language: str, job_generation: int) -> bytes:
        """Synthesize a sentence using selected female voice (neural or offline Zira fallback)."""
        if self._is_cancelled(job_generation):
            return b""

        use_offline_only = self.voice_profile == "zira"
        if not use_offline_only and edge_tts is not None and miniaudio is not None:
            neural_voice = self._select_neural_voice_name(sentence, language)
            pcm = self._synth_neural_pcm(sentence, neural_voice)
            if pcm:
                self._backend_status = f"Female TTS ({neural_voice})"
                return pcm

        # Offline Windows female voice fallback (Microsoft Zira Desktop)
        resolved = self._resolve_language(sentence, language)
        pcm = self._synth_sapi_female_pcm(sentence, resolved)
        if pcm:
            self._backend_status = "Female TTS (Offline Microsoft Zira)"
        return pcm

    def _speak_chunked_female(self, job: SpeechJob) -> None:
        """Stream synthesized female PCM chunks through sounddevice with <25ms barge-in."""
        if sd is None:
            return

        sentences = self.split_sentences(job.text)
        if not sentences:
            return

        chunk_bytes = TTS_CHUNK_SAMPLES * TTS_SAMPLE_WIDTH
        done_event = threading.Event()
        state_lock = threading.Lock()
        buf = bytearray()
        pos = 0
        synth_done = threading.Event()

        first_pcm = self._synth_sentence(sentences[0], job.language, job.generation)
        if not first_pcm or self._is_cancelled(job.generation):
            return
        buf.extend(first_pcm)
        if len(sentences) == 1:
            synth_done.set()

        def _stream_cb(outdata, frames, _time_info, _status):
            nonlocal pos
            needed = frames * TTS_SAMPLE_WIDTH
            if self._is_cancelled(job.generation):
                outdata[:] = b"\x00" * needed
                done_event.set()
                raise sd.CallbackStop()
            with state_lock:
                avail = len(buf) - pos
                if avail <= 0:
                    outdata[:] = b"\x00" * needed
                    if synth_done.is_set():
                        done_event.set()
                        raise sd.CallbackStop()
                    return
                take = min(needed, avail)
                piece = bytes(buf[pos : pos + take])
                pos += take
            if len(piece) < needed:
                piece = piece + b"\x00" * (needed - len(piece))
            outdata[:] = piece
            if self.on_speaking_level:
                rms = float(audioop.rms(piece, TTS_SAMPLE_WIDTH))
                self.on_speaking_level(min(1.0, rms / 5000.0))

        out_stream = None
        try:
            self._speaking_started_at = time.monotonic()
            self._set_speaking(True)

            out_stream = sd.RawOutputStream(
                samplerate=TTS_SAMPLE_RATE,
                blocksize=TTS_CHUNK_SAMPLES,
                device=self.output_device_index,
                channels=1,
                dtype="int16",
                latency="low",
                callback=_stream_cb,
                finished_callback=done_event.set,
            )
            out_stream.start()

            for sent in sentences[1:]:
                if self._is_cancelled(job.generation):
                    break
                data = self._synth_sentence(sent, job.language, job.generation)
                if data and not self._is_cancelled(job.generation):
                    with state_lock:
                        # ~140ms natural pause between sentences
                        buf.extend(b"\x00" * (chunk_bytes * 6))
                        buf.extend(data)
            synth_done.set()

            while not done_event.is_set():
                if self._is_cancelled(job.generation):
                    break
                done_event.wait(timeout=0.02)
        except Exception as exc:
            if not self._is_cancelled(job.generation) and self.on_error:
                self.on_error(f"Speaker output error: {exc}")
        finally:
            if out_stream is not None:
                try:
                    out_stream.abort()
                    out_stream.close()
                except Exception:
                    pass

    def _speak_pyttsx_fallback(self, job: SpeechJob) -> None:
        if self._pyttsx_engine is None:
            return
        text = job.text
        if any("\u0900" <= ch <= "\u097F" for ch in text):
            text = self._transliterate_devanagari(text)
        self._speaking_started_at = time.monotonic()
        self._set_speaking(True)
        self._pyttsx_engine.setProperty("rate", self.rate)
        self._pyttsx_engine.setProperty("volume", self.volume)
        self._pyttsx_engine.say(text)
        self._pyttsx_engine.runAndWait()

    def _is_cancelled(self, job_generation: int) -> bool:
        return (
            self.muted
            or self._stop_worker_event.is_set()
            or job_generation != self._generation
        )

    def _discover_sapi_female_voices(self, sp_voice) -> None:
        """Strictly prefer Windows Female SAPI5 voices (Zira, Heera, Kalpana, Hazel)."""
        try:
            tokens = sp_voice.GetVoices()
        except Exception:
            return

        female_en: list[tuple[int, object]] = []
        fallback_en: list[object] = []

        for i in range(tokens.Count):
            tok = tokens.Item(i)
            desc = (tok.GetDescription() or "").lower()
            try:
                gender = (tok.GetAttribute("Gender") or "").lower()
            except Exception:
                gender = ""

            is_female = gender == "female" or any(
                name in desc for name in ("zira", "heera", "kalpana", "hazel", "susan", "aria", "jenny", "neerja", "swara")
            )
            if "hindi" in desc or "kalpana" in desc or "swara" in desc:
                if is_female and self._female_hindi_token is None:
                    self._female_hindi_token = tok
                continue

            if is_female:
                prio = 0 if ("heera" in desc or "neerja" in desc) else (1 if "zira" in desc else 2)
                female_en.append((prio, tok))
            else:
                fallback_en.append(tok)

        if female_en:
            female_en.sort(key=lambda item: item[0])
            self._female_english_token = female_en[0][1]
        elif fallback_en:
            self._female_english_token = fallback_en[0]

    @staticmethod
    def _select_pyttsx_female_voice(engine) -> None:
        try:
            for v in engine.getProperty("voices") or []:
                name = (getattr(v, "name", "") or "").lower()
                if any(f in name for f in ("zira", "heera", "kalpana", "female")):
                    engine.setProperty("voice", v.id)
                    break
        except Exception:
            pass

    def _set_speaking(self, speaking: bool) -> None:
        if self._speaking != speaking:
            self._speaking = speaking
            if not speaking:
                self._last_speech_ended_at = time.monotonic()
            if self.on_speaking_change:
                self.on_speaking_change(speaking)

    @staticmethod
    def split_sentences(text: str, max_chunk_chars: int = 220) -> list[str]:
        raw_parts = [p.strip() for p in re.split(r"(?<=[.!?।])\s+|\n+", text) if p.strip()]
        chunks: list[str] = []
        for part in raw_parts:
            if len(part) <= max_chunk_chars:
                chunks.append(part)
            else:
                sub_parts = [s.strip() for s in re.split(r"(?<=[,;:])\s+", part) if s.strip()]
                buf = ""
                for sub in sub_parts:
                    if buf and len(buf) + len(sub) + 1 > max_chunk_chars:
                        chunks.append(buf)
                        buf = sub
                    else:
                        buf = f"{buf} {sub}".strip() if buf else sub
                if buf:
                    chunks.append(buf)
        return chunks

    @staticmethod
    def _resolve_language(text: str, requested: str) -> str:
        if requested in ("en", "hi"):
            return requested
        if any("\u0900" <= ch <= "\u097F" for ch in text):
            return "hi"
        return "en"

    @staticmethod
    def _transliterate_devanagari(text: str) -> str:
        out: list[str] = []
        n = len(text)
        i = 0
        while i < n:
            ch = text[i]
            if ch in _DEVANAGARI_VOWELS:
                out.append(_DEVANAGARI_VOWELS[ch])
                i += 1
                continue
            if ch in _DEVANAGARI_CONSONANTS:
                if i + 1 < n and text[i + 1] == "़" and (ch + "़") in _DEVANAGARI_CONSONANTS:
                    cons = _DEVANAGARI_CONSONANTS[ch + "़"]
                    i += 2
                else:
                    cons = _DEVANAGARI_CONSONANTS[ch]
                    i += 1
                if i < n and text[i] in _DEVANAGARI_MATRAS:
                    out.append(cons + _DEVANAGARI_MATRAS[text[i]])
                    i += 1
                else:
                    next_ch = text[i] if i < n else " "
                    if next_ch.isspace() or next_ch in ".,!?;:|।॥":
                        out.append(cons)
                    else:
                        out.append(cons + "a")
                continue
            if ch in _DEVANAGARI_MATRAS:
                out.append(_DEVANAGARI_MATRAS[ch])
                i += 1
                continue
            out.append(ch)
            i += 1
        return "".join(out)

    @staticmethod
    def _clean_for_speech(text: str) -> str:
        cleaned = re.sub(r"```[\s\S]*?```", " Check the code example on your screen. ", text)
        cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
        cleaned = re.sub(r"\*\*([^*]+)\*\*", r"\1", cleaned)
        cleaned = re.sub(r"\*([^*]+)\*", r"\1", cleaned)
        cleaned = re.sub(r"#+\s*", "", cleaned)
        cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned
