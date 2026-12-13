"""Local speech recognition powered by faster-whisper optimized for Intel Core i5-13420H CPU."""
from __future__ import annotations

import logging
import tempfile
import wave
from pathlib import Path
from typing import Callable

from core.paths import AppPaths

logger = logging.getLogger("jarvis.voice.stt")


class SpeechRecognizer:
    """Lazy-loading faster-whisper transcriber storing models in %LOCALAPPDATA%\\JARVIS\\models."""

    def __init__(self, paths: AppPaths, model_size: str = "base.en") -> None:
        self.paths = paths
        self.model_size = model_size
        self._model = None

    def is_available(self) -> bool:
        try:
            import faster_whisper  # type: ignore  # noqa: F401

            return True
        except ImportError:
            return False

    def _ensure_model(self, on_status: Callable[[str], None] | None = None):
        if self._model is not None:
            return self._model
        from faster_whisper import WhisperModel  # type: ignore

        model_dir = self.paths.models / "whisper"
        model_dir.mkdir(parents=True, exist_ok=True)
        if on_status:
            on_status(f"Loading Whisper '{self.model_size}' speech model...")
        logger.info("Loading faster-whisper model '%s' (int8, 4 threads)...", self.model_size)
        self._model = WhisperModel(
            self.model_size,
            device="cpu",
            compute_type="int8",
            cpu_threads=4,
            download_root=str(model_dir),
        )
        return self._model

    def unload(self) -> None:
        self._model = None

    def transcribe_pcm16(
        self,
        pcm_bytes: bytes,
        sample_rate: int = 16000,
        on_status: Callable[[str], None] | None = None,
    ) -> str:
        if not pcm_bytes:
            return ""
        if not self.is_available():
            raise RuntimeError("faster-whisper is not installed.")

        model = self._ensure_model(on_status=on_status)
        if on_status:
            on_status("Transcribing speech...")

        # Pass normalized float32 numpy array directly to faster-whisper to bypass PyAV
        # (`av.open(..., metadata_errors=...)` fails on older PyAV builds with TypeError).
        try:
            import numpy as np  # type: ignore

            pcm_len = (len(pcm_bytes) // 2) * 2
            if pcm_len == 0:
                return ""
            audio_f32 = np.frombuffer(pcm_bytes[:pcm_len], dtype=np.int16).astype(np.float32) / 32768.0
            if sample_rate != 16000 and sample_rate > 0 and len(audio_f32) > 1:
                new_len = max(1, int(round(len(audio_f32) * (16000.0 / float(sample_rate)))))
                x_old = np.linspace(0.0, 1.0, num=len(audio_f32), endpoint=False)
                x_new = np.linspace(0.0, 1.0, num=new_len, endpoint=False)
                audio_f32 = np.interp(x_new, x_old, audio_f32).astype(np.float32)

            segments, _info = model.transcribe(
                audio_f32,
                beam_size=1,
                vad_filter=False,
                language="en",
            )
            text = " ".join(seg.text.strip() for seg in segments if seg.text.strip())
            return text.strip()
        except ImportError:
            pass

        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                tmp_path = Path(tf.name)
            with wave.open(str(tmp_path), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sample_rate)
                wf.writeframes(pcm_bytes)

            segments, _info = model.transcribe(
                str(tmp_path),
                beam_size=1,
                vad_filter=False,
                language="en",
            )
            text = " ".join(seg.text.strip() for seg in segments if seg.text.strip())
            return text.strip()
        finally:
            if tmp_path and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
