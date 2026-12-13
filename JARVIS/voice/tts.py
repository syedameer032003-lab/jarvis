"""Speech synthesis queue with Windows SAPI5 COM, PowerShell fallback, Piper, and immediate interruption."""
from __future__ import annotations

import logging
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Callable

from core.paths import AppPaths

logger = logging.getLogger("jarvis.voice.tts")

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


class SpeechSynthesizer:
    """Thread-safe TTS playback queue supporting Windows SAPI5 COM, pyttsx3, Piper, and Kokoro."""

    def __init__(
        self,
        paths: AppPaths,
        engine_preference: str = "auto",
        voice_name: str = "en_US-ryan-medium",
        rate: float = 1.0,
        on_speaking_changed: Callable[[bool], None] | None = None,
    ) -> None:
        self.paths = paths
        self.engine_preference = engine_preference
        self.voice_name = voice_name
        self.rate = rate
        self.on_speaking_changed = on_speaking_changed

        self._queue: queue.Queue[str | None] = queue.Queue()
        self._interrupt_event = threading.Event()
        self._stop_event = threading.Event()
        self._speaking = False
        self._active_proc: subprocess.Popen | None = None
        self._sapi_voice = None
        self._sapi_engine = None
        self._lock = threading.RLock()
        self._worker: threading.Thread | None = None

    def start(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            return
        self._stop_event.clear()
        self._worker = threading.Thread(target=self._run_loop, name="jarvis-tts-worker", daemon=True)
        self._worker.start()

    def stop(self) -> None:
        self._stop_event.set()
        self.interrupt()
        self._queue.put(None)

    def is_speaking(self) -> bool:
        return self._speaking

    def speak(self, text: str) -> None:
        cleaned = " ".join(text.strip().split())
        if not cleaned:
            return
        self._interrupt_event.clear()
        self.start()
        # Buffer into natural phrases/clauses rather than single chopped words
        chunks = _SENTENCE_SPLIT.split(cleaned)
        for chunk in chunks:
            part = chunk.strip()
            if part:
                self._queue.put(part)

    def interrupt(self) -> None:
        """Immediately halt active speech and flush any queued utterances."""
        self._interrupt_event.set()
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
                self._queue.task_done()
            except queue.Empty:
                break

        with self._lock:
            if self._active_proc is not None and self._active_proc.poll() is None:
                try:
                    self._active_proc.terminate()
                except OSError:
                    pass
                self._active_proc = None
            if self._sapi_voice is not None:
                try:
                    # SVSFlagsAsync (1) | SVSFPurgeBeforeSpeak (2) = 3
                    self._sapi_voice.Speak("", 3)
                except Exception:
                    pass
            if self._sapi_engine is not None:
                try:
                    self._sapi_engine.stop()
                except Exception:
                    pass
        try:
            import sounddevice as sd  # type: ignore

            sd.stop()
        except Exception:
            pass
        self._set_speaking(False)

    def _set_speaking(self, state: bool) -> None:
        if self._speaking != state:
            self._speaking = state
            if self.on_speaking_changed:
                try:
                    self.on_speaking_changed(state)
                except Exception:
                    pass

    def _run_loop(self) -> None:
        com_initialized = False
        if sys.platform == "win32":
            try:
                import pythoncom  # type: ignore

                pythoncom.CoInitialize()
                com_initialized = True
            except Exception as exc:
                logger.debug("COM initialization skipped on TTS thread: %s", exc)

        try:
            while not self._stop_event.is_set():
                try:
                    item = self._queue.get(timeout=0.25)
                except queue.Empty:
                    continue
                if item is None:
                    self._queue.task_done()
                    break
                if self._interrupt_event.is_set():
                    self._queue.task_done()
                    continue

                self._set_speaking(True)
                try:
                    self._synthesize_and_play(item)
                except Exception as exc:
                    logger.warning("TTS synthesis failed: %s", exc)
                finally:
                    self._queue.task_done()
                    if self._queue.empty() or self._interrupt_event.is_set():
                        self._set_speaking(False)
        finally:
            with self._lock:
                self._sapi_voice = None
                self._sapi_engine = None
            if com_initialized:
                try:
                    import pythoncom  # type: ignore

                    pythoncom.CoUninitialize()
                except Exception:
                    pass

    def _find_piper_model(self) -> Path | None:
        piper_dir = self.paths.models / "piper"
        if not piper_dir.exists():
            return None
        preferred = piper_dir / f"{self.voice_name}.onnx"
        if preferred.exists():
            return preferred
        matches = list(piper_dir.glob("*.onnx"))
        return matches[0] if matches else None

    def _synthesize_and_play(self, text: str) -> None:
        pref = self.engine_preference.lower()

        if pref in {"auto", "piper"}:
            piper_bin = shutil.which("piper")
            piper_model = self._find_piper_model()
            if piper_bin and piper_model:
                self._play_piper(piper_bin, piper_model, text)
                return

        if pref in {"auto", "kokoro"} and self._try_kokoro(text):
            return

        # Windows native SAPI5 COM is fastest, works across repeated calls on worker thread,
        # and supports millisecond interruption. Fall back to pyttsx3 and PowerShell System.Speech.
        if sys.platform == "win32" and self._play_sapi_com(text):
            return
        if self._play_pyttsx3(text):
            return
        if sys.platform == "win32":
            self._play_powershell_tts(text)

    def _play_piper(self, piper_bin: str, model_path: Path, text: str) -> None:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
            wav_path = Path(tf.name)
        try:
            proc = subprocess.Popen(
                [piper_bin, "--model", str(model_path), "--output_file", str(wav_path)],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            with self._lock:
                self._active_proc = proc
            proc.communicate(input=text.encode("utf-8"), timeout=30)
            if self._interrupt_event.is_set():
                return
            self._play_wav_file(wav_path)
        finally:
            with self._lock:
                self._active_proc = None
            if wav_path.exists():
                try:
                    wav_path.unlink()
                except OSError:
                    pass

    def _try_kokoro(self, _text: str) -> bool:
        try:
            import kokoro  # type: ignore  # noqa: F401

            return False
        except ImportError:
            return False

    def _play_wav_file(self, wav_path: Path) -> None:
        import wave
        import numpy as np  # type: ignore
        import sounddevice as sd  # type: ignore

        with wave.open(str(wav_path), "rb") as wf:
            rate = wf.getframerate()
            frames = wf.readframes(wf.getnframes())
            audio = np.frombuffer(frames, dtype=np.int16)
        if self._interrupt_event.is_set():
            return
        sd.play(audio, samplerate=rate)
        while sd.get_stream().active:
            if self._interrupt_event.is_set():
                sd.stop()
                break
            self._stop_event.wait(0.05)

    def _play_sapi_com(self, text: str) -> bool:
        try:
            import win32com.client  # type: ignore

            with self._lock:
                if self._sapi_voice is None:
                    self._sapi_voice = win32com.client.Dispatch("SAPI.SpVoice")
                    try:
                        voices = self._sapi_voice.GetVoices()
                        for idx in range(voices.Count):
                            v = voices.Item(idx)
                            desc = str(v.GetDescription()).lower()
                            if any(tag in desc for tag in ("ryan", "david", "mark", "daniel", "george")):
                                self._sapi_voice.Voice = v
                                break
                    except Exception:
                        pass
                voice = self._sapi_voice
                # SAPI rate spans -10..10 where 0 is 1.0x
                sapi_rate = max(-10, min(10, int(round((self.rate - 1.0) * 6.0))))
                voice.Rate = sapi_rate
                voice.Volume = 100

            if self._interrupt_event.is_set():
                return True

            # SVSFlagsAsync (1) | SVSFPurgeBeforeSpeak (2) = 3
            voice.Speak(text, 3)
            while not self._interrupt_event.is_set() and not self._stop_event.is_set():
                if voice.WaitUntilDone(60):
                    break
            if self._interrupt_event.is_set() or self._stop_event.is_set():
                try:
                    voice.Speak("", 3)
                except Exception:
                    pass
            return True
        except Exception as exc:
            logger.warning("SAPI5 COM playback failed, falling back: %s", exc)
            with self._lock:
                self._sapi_voice = None
            return False

    def _play_pyttsx3(self, text: str) -> bool:
        try:
            import pyttsx3  # type: ignore

            with self._lock:
                self._sapi_engine = pyttsx3.init()
                engine = self._sapi_engine
                engine.setProperty("rate", int(175 * self.rate))
                engine.setProperty("volume", 1.0)
                voices = engine.getProperty("voices") or []
                for v in voices:
                    v_name = str(getattr(v, "name", "")).lower()
                    if any(tag in v_name for tag in ("david", "mark", "daniel", "george", "ryan")):
                        engine.setProperty("voice", v.id)
                        break

            if not self._interrupt_event.is_set():
                engine.say(text)
                engine.runAndWait()
            return True
        except Exception as exc:
            logger.warning("pyttsx3 playback failed: %s", exc)
            with self._lock:
                self._sapi_engine = None
            return False

    def _play_powershell_tts(self, text: str) -> bool:
        try:
            import base64

            safe_text = text.replace("'", "''")
            ps_rate = max(-10, min(10, int(round((self.rate - 1.0) * 6.0))))
            script = (
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                f"$s.Rate = {ps_rate}; "
                "$s.Volume = 100; "
                f"$s.Speak('{safe_text}')"
            )
            encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-EncodedCommand", encoded],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )
            with self._lock:
                self._active_proc = proc
            while proc.poll() is None:
                if self._interrupt_event.is_set() or self._stop_event.is_set():
                    proc.terminate()
                    break
                self._stop_event.wait(0.05)
            return proc.returncode == 0
        except Exception as exc:
            logger.warning("PowerShell System.Speech fallback failed: %s", exc)
            return False
