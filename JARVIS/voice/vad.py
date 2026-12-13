"""Voice Activity Detection with pre-roll support and adaptive RMS energy tracking."""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass


@dataclass
class VADState:
    speech_active: bool = False
    speech_frames: int = 0
    silence_frames: int = 0
    noise_floor: float = 0.004


class VoiceActivityDetector:
    """Lightweight streaming VAD tuned for 16 kHz mono PCM16 frames."""

    def __init__(
        self,
        threshold: float = 0.008,
        min_speech_frames: int = 2,
        end_silence_frames: int = 26,
    ) -> None:
        self.threshold = threshold
        self.min_speech_frames = min_speech_frames
        self.end_silence_frames = end_silence_frames
        self.state = VADState()

    def reset(self) -> None:
        self.state = VADState()

    @staticmethod
    def compute_rms_pcm16(pcm_bytes: bytes) -> float:
        if not pcm_bytes:
            return 0.0
        sample_count = len(pcm_bytes) // 2
        if sample_count == 0:
            return 0.0
        samples = struct.unpack(f"<{sample_count}h", pcm_bytes[: sample_count * 2])
        sq_sum = sum((s / 32768.0) ** 2 for s in samples)
        return math.sqrt(sq_sum / sample_count)

    def process_frame(self, pcm_bytes: bytes) -> tuple[bool, bool, float]:
        """Process one audio frame.

        Returns (is_speech_now, utterance_finished, rms_level).
        """
        rms = self.compute_rms_pcm16(pcm_bytes)
        effective_threshold = max(self.threshold, self.state.noise_floor * 2.0)

        if rms >= effective_threshold:
            self.state.speech_frames += 1
            self.state.silence_frames = 0
            if self.state.speech_frames >= self.min_speech_frames:
                self.state.speech_active = True
            return True, False, rms

        # Adapt noise floor slowly during silence
        self.state.noise_floor = (self.state.noise_floor * 0.95) + (rms * 0.05)

        if self.state.speech_active:
            self.state.silence_frames += 1
            if self.state.silence_frames >= self.end_silence_frames:
                self.state.speech_active = False
                self.state.speech_frames = 0
                self.state.silence_frames = 0
                return False, True, rms
            return True, False, rms

        self.state.speech_frames = max(0, self.state.speech_frames - 1)
        return False, False, rms
