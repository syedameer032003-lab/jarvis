"""Voice engine: microphone discovery, VAD, local STT, neural/SAPI TTS, and interruptible pipeline."""
from .devices import AudioDeviceInfo, discover_input_devices, resolve_input_device_index
from .pipeline import VoicePipeline
from .stt import SpeechRecognizer
from .tts import SpeechSynthesizer
from .vad import VoiceActivityDetector

__all__ = [
    "AudioDeviceInfo",
    "SpeechRecognizer",
    "SpeechSynthesizer",
    "VoiceActivityDetector",
    "VoicePipeline",
    "discover_input_devices",
    "resolve_input_device_index",
]
