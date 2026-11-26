"""零网络、零 API Key 的离线确定性 MockSineTTS（专供单测、CI 与故障注入回归集）。"""

from __future__ import annotations

import math
import struct
from pathlib import Path

from repo2video.contracts import DEFAULT_AUDIO_SAMPLE_RATE
from repo2video.tts.base import TTSProviderKind, write_pcm16_mono_wav


class MockSineTTSProvider:
    """按文本长度与语速确定性计算采样数，生成 24kHz 16-bit mono 柔和正弦测试音。"""

    provider_kind: TTSProviderKind = "mock"

    def __init__(
        self,
        *,
        voice: str = "mock-zh-neural",
        speed: float = 1.0,
        model_version: str = "mock-sine-v1",
        frequency_hz: float = 330.0,
    ) -> None:
        if speed <= 0:
            raise ValueError("speed must be > 0.")
        self.voice = voice
        self.speed = speed
        self.model_version = model_version
        self.frequency_hz = frequency_hz
        self.synth_call_count = 0

    def synthesize_wav(self, text: str, dest_wav_path: Path) -> None:
        self.synth_call_count += 1
        # 确定性估算时长：最少 800ms，每字符约 135ms（随语速缩放）
        duration_ms = max(800, round((len(text.strip()) * 135) / self.speed))
        total_samples = round((duration_ms * DEFAULT_AUDIO_SAMPLE_RATE) / 1000.0)

        amplitude = 4000
        fade_samples = min(400, total_samples // 10)
        frames = bytearray(total_samples * 2)

        for idx in range(total_samples):
            env = 1.0
            if fade_samples > 0:
                if idx < fade_samples:
                    env = idx / fade_samples
                elif idx >= total_samples - fade_samples:
                    env = (total_samples - idx) / fade_samples
            val = round(
                amplitude
                * env
                * math.sin(2.0 * math.pi * self.frequency_hz * idx / DEFAULT_AUDIO_SAMPLE_RATE)
            )
            struct.pack_into("<h", frames, idx * 2, val)

        write_pcm16_mono_wav(dest_wav_path, bytes(frames), sample_rate=DEFAULT_AUDIO_SAMPLE_RATE)
