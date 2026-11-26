"""商业级 TTS 适配器（OpenAI Audio Speech API，直接请求 24kHz PCM 原生流封装 WAV）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from repo2video.contracts import DEFAULT_AUDIO_SAMPLE_RATE
from repo2video.tts.base import TTSProviderKind, write_pcm16_mono_wav


class OpenAITTSProvider:
    """OpenAI TTS 适配器：直接输出 24kHz 16-bit mono PCM WAV，无 MP3 编码延迟。"""

    provider_kind: TTSProviderKind = "commercial"

    def __init__(
        self,
        api_key: str,
        *,
        model_version: str = "gpt-4o-mini-tts",
        voice: str = "onyx",
        speed: float = 1.0,
        base_url: str = "",
    ) -> None:
        if not api_key:
            raise ValueError("OpenAITTSProvider requires a non-empty api_key.")
        if speed < 0.25 or speed > 4.0:
            raise ValueError("speed must be within [0.25, 4.0].")
        from openai import OpenAI

        self.model_version = model_version
        self.voice = voice
        self.speed = speed
        kwargs: dict[str, Any] = {"api_key": api_key}
        if base_url:
            kwargs["base_url"] = base_url.rstrip("/")
        self._client = OpenAI(**kwargs)

    def synthesize_wav(self, text: str, dest_wav_path: Path) -> None:
        response = self._client.audio.speech.create(
            model=self.model_version,
            voice=self.voice,
            input=text,
            response_format="pcm",
            speed=self.speed,
        )
        pcm_bytes = response.read()
        write_pcm16_mono_wav(dest_wav_path, pcm_bytes, sample_rate=DEFAULT_AUDIO_SAMPLE_RATE)
