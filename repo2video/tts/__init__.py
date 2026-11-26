"""Sentence-level TTS synthesis, per-beat metadata caching, and PCM master mixing."""

from __future__ import annotations

from .base import (
    TTSProvider,
    TTSProviderKind,
    probe_wav_pcm_info,
    synthesize_or_load_beat_audio,
    write_pcm16_mono_wav,
)
from .edge_provider import EdgeTTSProvider
from .mixer import mix_master_audio_wav
from .mock_provider import MockSineTTSProvider
from .normalizer import NORMALIZER_VERSION, normalize_spoken_text
from .openai_provider import OpenAITTSProvider

__all__ = [
    "NORMALIZER_VERSION",
    "EdgeTTSProvider",
    "MockSineTTSProvider",
    "OpenAITTSProvider",
    "TTSProvider",
    "TTSProviderKind",
    "mix_master_audio_wav",
    "normalize_spoken_text",
    "probe_wav_pcm_info",
    "synthesize_or_load_beat_audio",
    "write_pcm16_mono_wav",
]
