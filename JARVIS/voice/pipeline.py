"""End-to-end interruptible Siri-style voice pipeline with continuous capture, echo guard, VAD, STT, and TTS."""
from __future__ import annotations

import logging
import re
import struct
import threading
import time
from collections import deque
from typing import Callable

from config.settings import VoiceSettings
from core.events import EventBus, OrbState

from .devices import (
    check_windows_mic_permission,
    discover_input_devices,
    resolve_input_device_index,
)
from .stt import SpeechRecognizer
from .tts import SpeechSynthesizer
from .vad import VoiceActivityDetector

logger = logging.getLogger("jarvis.voice.pipeline")

_VOICE_STOP_EXEMPT_RE = re.compile(
    r"^(?:hey\s+|ok(?:ay)?\s+)?(?:jarvis[\s,]+)?(?:please\s+)?"
    r"(?:stop(?:\s+listening)?|go\s+to\s+sleep|pause\s+listening|"
    r"turn\s+off\s+(?:the\s+)?(?:mic|microphone)|exit\s+voice\s+mode|"
    r"disable\s+voice(?:\s+mode)?|sleep(?:\s+now)?|be\s+quiet|shut\s+up)[\.\!\?]*$",
    re.I,
)
_HALLUCINATED_PHRASES = {
    "thank you",
    "thank you.",
    "thanks for watching",
    "thanks for watching.",
    "you",
    "you.",
    "bye",
    "bye.",
    "...",
}


def resample_pcm16_mono(pcm_bytes: bytes, src_rate: int, dst_rate: int = 16000) -> bytes:
    """Resample mono PCM16 audio to 16 kHz using linear interpolation without extra dependencies."""
    if not pcm_bytes or src_rate == dst_rate or src_rate <= 0:
        return pcm_bytes
    count = len(pcm_bytes) // 2
    if count < 2:
        return pcm_bytes
    samples = struct.unpack(f"<{count}h", pcm_bytes[: count * 2])
    out_count = max(1, int(round(count * (dst_rate / float(src_rate)))))
    ratio = (count - 1) / float(max(1, out_count - 1)) if out_count > 1 else 0.0
    out = bytearray(out_count * 2)
    for i in range(out_count):
        pos = i * ratio
        idx = int(pos)
        frac = pos - idx
        s0 = samples[idx]
        s1 = samples[idx + 1] if idx + 1 < count else s0
        val = int(round(s0 + (s1 - s0) * frac))
        if val > 32767:
            val = 32767
        elif val < -32768:
            val = -32768
        struct.pack_into("<h", out, i * 2, val)
    return bytes(out)


class VoicePipeline:
    """Manages continuous hands-free or single-turn voice capture with echo suppression."""

    TARGET_RATE = 16000
    BLOCK_MS = 32
    TTS_ECHO_COOLDOWN_SEC = 0.45

    def __init__(
        self,
        settings: VoiceSettings,
        bus: EventBus,
        recognizer: SpeechRecognizer,
        synthesizer: SpeechSynthesizer,
        on_transcript: Callable[[str], None],
    ) -> None:
        self.settings = settings
        self.bus = bus
        self.recognizer = recognizer
        self.synthesizer = synthesizer
        self.on_transcript = on_transcript

        self.vad = VoiceActivityDetector(threshold=settings.vad_threshold)
        self._listening_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._audio_lock = threading.Lock()
        self._audio_buffer = bytearray()
        self._raw_session_buffer = bytearray()
        self._pre_roll: deque[bytes] = deque(maxlen=10)
        self._detected_speech = False
        self._peak_rms = 0.0
        self._utterance_peak_rms = 0.0
        self._frames_seen = 0
        self._zero_warned = False
        self._tts_speaking = False
        self._last_tts_end = 0.0

    def update_settings(self, settings: VoiceSettings) -> None:
        self.settings = settings
        self.vad.threshold = settings.vad_threshold
        self.synthesizer.engine_preference = settings.tts_engine
        self.synthesizer.voice_name = settings.tts_voice
        self.synthesizer.rate = settings.speech_rate

    def is_listening(self) -> bool:
        return self._listening_event.is_set()

    def interrupt_speech(self) -> None:
        self.synthesizer.interrupt()

    def on_tts_state(self, speaking: bool) -> None:
        """Notify capture loop when TTS speaker output starts or stops to suppress self-hearing."""
        with self._audio_lock:
            self._tts_speaking = speaking
            if not speaking:
                self._last_tts_end = time.monotonic()
            self._audio_buffer.clear()
            self._raw_session_buffer.clear()
            self._pre_roll.clear()
            self._detected_speech = False
            self._utterance_peak_rms = 0.0
            self.vad.reset()

    def _listening_status_text(self) -> str:
        if self.settings.continuous_listening:
            if self.settings.wake_word_required:
                wake = (self.settings.wake_word or "jarvis").capitalize()
                return f"Standby — say '{wake}' anytime (or 'stop listening')..."
            return "Listening continuously — speak anytime (say 'stop listening' to pause)..."
        return "Listening — speak now..."

    def start_listening(self) -> bool:
        if self._listening_event.is_set():
            return True

        perm_status, perm_detail = check_windows_mic_permission()
        if perm_status == "denied":
            self.bus.publish("voice.mic_blocked", reason=perm_detail)
            self.bus.publish("voice.status", status="Microphone access blocked by Windows Privacy.", hearing=False)
            self.bus.publish("orb.state_changed", state=OrbState.ERROR)
            return False

        if self.settings.interrupt_on_speech and self.synthesizer.is_speaking():
            self.synthesizer.interrupt()

        with self._audio_lock:
            self._audio_buffer.clear()
            self._raw_session_buffer.clear()
            self._pre_roll.clear()
            self._detected_speech = False
            self._peak_rms = 0.0
            self._utterance_peak_rms = 0.0
            self._frames_seen = 0
            self._zero_warned = False
            self._tts_speaking = self.synthesizer.is_speaking()
            self.vad.reset()

        self._listening_event.set()
        self.bus.publish("orb.state_changed", state=OrbState.LISTENING)
        self.bus.publish("voice.status", status=self._listening_status_text(), hearing=False)
        self._thread = threading.Thread(
            target=self._capture_loop, name="jarvis-mic-capture", daemon=True
        )
        self._thread.start()
        return True

    def stop_listening(self, process_buffer: bool = True) -> None:
        if not self._listening_event.is_set():
            return
        self._listening_event.clear()
        with self._audio_lock:
            # Use VAD utterance buffer when it holds real audio; otherwise fall back to rolling buffer.
            captured = (
                bytes(self._audio_buffer)
                if len(self._audio_buffer) >= 8000
                else bytes(self._raw_session_buffer)
            )
            peak_rms = self._utterance_peak_rms if self._utterance_peak_rms > 0 else self._peak_rms
            self._audio_buffer.clear()
            self._raw_session_buffer.clear()
            self._pre_roll.clear()
            self._detected_speech = False
            self._utterance_peak_rms = 0.0
            self.vad.reset()

        if process_buffer and len(captured) >= 8000 and peak_rms >= 0.0015:
            threading.Thread(
                target=self._transcribe_and_dispatch,
                args=(captured, peak_rms),
                name="jarvis-stt-worker",
                daemon=True,
            ).start()
        else:
            if process_buffer:
                if self._peak_rms == 0.0 and self._frames_seen >= 20:
                    self.bus.publish(
                        "voice.mic_blocked",
                        reason="Microphone captured 0% signal. Check Windows Microphone Privacy or mic mute switch.",
                    )
                self.bus.publish(
                    "voice.status",
                    status="No audible speech captured — check microphone.",
                    hearing=False,
                )
            else:
                self.bus.publish("voice.status", status="Microphone paused.", hearing=False)
            self.bus.publish("orb.state_changed", state=OrbState.IDLE)

    def _select_capture_rate(self, sd, device_idx: int | None) -> int:
        candidates = [self.TARGET_RATE]
        for dev in discover_input_devices():
            if (device_idx is None and dev.is_default) or dev.index == device_idx:
                native = int(round(dev.sample_rate))
                if native not in candidates and native > 0:
                    candidates.append(native)
                break
        for fallback in (48000, 44100):
            if fallback not in candidates:
                candidates.append(fallback)

        for rate in candidates:
            try:
                sd.check_input_settings(device=device_idx, samplerate=rate, channels=1, dtype="int16")
                return rate
            except Exception:
                continue
        return self.TARGET_RATE

    def process_pcm_frame(self, pcm_16k: bytes) -> None:
        """Process a single 16kHz mono PCM16 frame through echo-guard, VAD, and dispatch."""
        if not self._listening_event.is_set() or not pcm_16k:
            return

        utterance_to_dispatch: tuple[bytes, float] | None = None
        zero_blocked = False
        started_hearing = False
        barge_in_triggered = False

        with self._audio_lock:
            self._frames_seen += 1
            speaking_now = self._tts_speaking or self.synthesizer.is_speaking()
            in_cooldown = (not speaking_now) and ((time.monotonic() - self._last_tts_end) < self.TTS_ECHO_COOLDOWN_SEC)

            # Evaluate RMS & VAD state
            is_speech, finished, rms = self.vad.process_frame(pcm_16k)
            if rms > self._peak_rms:
                self._peak_rms = rms

            if not self._zero_warned and self._frames_seen >= 75 and self._peak_rms == 0.0:
                self._zero_warned = True
                zero_blocked = True

            # Echo / self-hearing prevention while JARVIS is speaking
            if speaking_now:
                barge_threshold = max(self.settings.vad_threshold * 4.5, 0.06)
                if self.settings.interrupt_on_speech and rms >= barge_threshold:
                    barge_in_triggered = True
                    self._tts_speaking = False
                    self._last_tts_end = 0.0
                else:
                    self._audio_buffer.clear()
                    self._pre_roll.clear()
                    self._detected_speech = False
                    self._utterance_peak_rms = 0.0
                    self.vad.reset()
                    self.bus.publish("voice.level", level=0.0)
                    return
            elif in_cooldown:
                self._audio_buffer.clear()
                self._pre_roll.clear()
                self._detected_speech = False
                self._utterance_peak_rms = 0.0
                self.vad.reset()
                self.bus.publish("voice.level", level=0.0)
                return

            # Cap rolling buffer to 20 seconds (640 KB at 16kHz PCM16)
            self._raw_session_buffer.extend(pcm_16k)
            if len(self._raw_session_buffer) > 640_000:
                del self._raw_session_buffer[: len(self._raw_session_buffer) - 640_000]

            if is_speech or barge_in_triggered:
                if rms > self._utterance_peak_rms:
                    self._utterance_peak_rms = rms
                if not self._detected_speech:
                    self._detected_speech = True
                    for pre in self._pre_roll:
                        self._audio_buffer.extend(pre)
                    self._pre_roll.clear()
                    started_hearing = True
                self._audio_buffer.extend(pcm_16k)
            else:
                self._pre_roll.append(pcm_16k)

            if finished and self._audio_buffer:
                utterance_to_dispatch = (bytes(self._audio_buffer), self._utterance_peak_rms or self._peak_rms)
                self._audio_buffer.clear()
                self._raw_session_buffer.clear()
                self._pre_roll.clear()
                self._detected_speech = False
                self._utterance_peak_rms = 0.0
                self.vad.reset()
                if not self.settings.continuous_listening:
                    self._listening_event.clear()

        if zero_blocked:
            self.bus.publish(
                "voice.mic_blocked",
                reason="Microphone is returning 0% audio. Verify Windows Privacy -> Microphone allows desktop apps.",
            )
        if barge_in_triggered:
            self.synthesizer.interrupt()

        norm_level = min(1.0, rms * 24.0)
        self.bus.publish("voice.level", level=norm_level)

        if started_hearing:
            self.bus.publish("voice.status", status="Hearing speech...", hearing=True)

        if utterance_to_dispatch is not None:
            utt_bytes, utt_peak = utterance_to_dispatch
            threading.Thread(
                target=self._transcribe_and_dispatch,
                args=(utt_bytes, utt_peak),
                name="jarvis-stt-worker",
                daemon=True,
            ).start()

    def _capture_loop(self) -> None:
        try:
            import sounddevice as sd  # type: ignore
        except ImportError:
            self._listening_event.clear()
            self.bus.publish("voice.status", status="Microphone library unavailable.", hearing=False)
            self.bus.publish(
                "notification.raised",
                level="warning",
                title="Microphone unavailable",
                message="sounddevice is not installed. Use text input or install voice dependencies.",
            )
            self.bus.publish("orb.state_changed", state=OrbState.IDLE)
            return

        devices = discover_input_devices()
        if not devices:
            self._listening_event.clear()
            self.bus.publish(
                "voice.mic_blocked",
                reason="No microphone input devices were detected on Windows.",
            )
            self.bus.publish("voice.status", status="No microphone device found.", hearing=False)
            self.bus.publish("orb.state_changed", state=OrbState.ERROR)
            return

        device_idx = resolve_input_device_index(self.settings.microphone_device)
        capture_rate = self._select_capture_rate(sd, device_idx)
        block_size = max(256, int(capture_rate * self.BLOCK_MS / 1000))

        def _callback(indata, frames, _time_info, status) -> None:
            if status:
                logger.debug("Audio input status: %s", status)
            if not self._listening_event.is_set():
                return
            raw_pcm = bytes(indata)
            pcm_16k = (
                resample_pcm16_mono(raw_pcm, capture_rate, self.TARGET_RATE)
                if capture_rate != self.TARGET_RATE
                else raw_pcm
            )
            self.process_pcm_frame(pcm_16k)

        try:
            with sd.RawInputStream(
                samplerate=capture_rate,
                blocksize=block_size,
                device=device_idx,
                dtype="int16",
                channels=1,
                callback=_callback,
            ):
                while self._listening_event.is_set():
                    threading.Event().wait(0.05)
        except Exception as exc:
            logger.error("Microphone capture error: %s", exc)
            self._listening_event.clear()
            self.bus.publish("voice.mic_blocked", reason=f"Microphone open failed: {exc}")
            self.bus.publish("voice.status", status=f"Mic error: {exc}", hearing=False)
            self.bus.publish(
                "notification.raised",
                level="error",
                title="Microphone Error",
                message=str(exc),
            )
            self.bus.publish("orb.state_changed", state=OrbState.ERROR)

    def _passes_wake_word(self, transcript: str) -> bool:
        if not self.settings.wake_word_required:
            return True
        if _VOICE_STOP_EXEMPT_RE.match(transcript.strip()):
            return True
        wake = (self.settings.wake_word or "jarvis").strip().lower()
        return bool(wake and wake in transcript.lower())

    def _restore_post_stt_state(self, message: str | None = None) -> None:
        if self._listening_event.is_set():
            self.bus.publish("voice.status", status=message or self._listening_status_text(), hearing=False)
            self.bus.publish("orb.state_changed", state=OrbState.LISTENING)
        else:
            self.bus.publish("voice.status", status=message or "No words recognized — try speaking clearly.", hearing=False)
            self.bus.publish("orb.state_changed", state=OrbState.IDLE)

    def _transcribe_and_dispatch(self, pcm_bytes: bytes, peak_rms: float = 1.0) -> None:
        if len(pcm_bytes) < 6400 or peak_rms < max(self.settings.vad_threshold * 0.9, 0.008):
            self._restore_post_stt_state()
            return

        self.bus.publish("orb.state_changed", state=OrbState.PROCESSING)
        self.bus.publish("voice.status", status="Transcribing speech...", hearing=False)
        try:
            transcript = self.recognizer.transcribe_pcm16(
                pcm_bytes,
                sample_rate=self.TARGET_RATE,
                on_status=lambda msg: self.bus.publish("voice.status", status=msg, hearing=False),
            )
            clean = (transcript or "").strip()
            if clean.lower() in _HALLUCINATED_PHRASES and len(pcm_bytes) < 32000 and peak_rms < 0.03:
                clean = ""

            if not clean:
                self._restore_post_stt_state()
                return

            if not self._passes_wake_word(clean):
                wake = (self.settings.wake_word or "jarvis").capitalize()
                self._restore_post_stt_state(
                    f"Heard '{clean[:40]}' (ignored — say '{wake}' first, or 'stop listening')."
                )
                return

            self.bus.publish("voice.transcript", text=clean)
            self.bus.publish("voice.status", status=f"Heard: {clean}", hearing=False)
            self.on_transcript(clean)
        except Exception as exc:
            logger.error("Speech recognition failed: %s", exc)
            self.bus.publish("voice.status", status=f"STT error: {exc}", hearing=False)
            self.bus.publish(
                "notification.raised",
                level="error",
                title="Speech Recognition Error",
                message=str(exc),
            )
            self.bus.publish("orb.state_changed", state=OrbState.ERROR)
