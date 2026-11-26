"""TTSProvider 抽象协议、WAV PCM 采样探测与单句 `.meta.json` 缓存复用逻辑。"""

from __future__ import annotations

import contextlib
import wave
from pathlib import Path
from typing import Literal, Protocol, runtime_checkable

from pydantic import ValidationError

from repo2video.contracts import DEFAULT_AUDIO_SAMPLE_RATE, AudioSegmentMeta
from repo2video.infra.atomic_io import atomic_write_json, read_json, sha256_file, sha256_text
from repo2video.tts.normalizer import NORMALIZER_VERSION

TTSProviderKind = Literal["mock", "edge", "commercial"]


@runtime_checkable
class TTSProvider(Protocol):
    """统一可插拔语音合成协议（所有实现均输出 24kHz 16-bit mono PCM `.wav`）。"""

    provider_kind: TTSProviderKind
    model_version: str
    voice: str
    speed: float

    def synthesize_wav(self, text: str, dest_wav_path: Path) -> None: ...


def probe_wav_pcm_info(wav_path: Path) -> tuple[int, int]:
    """读取标准 PCM WAV 文件的 `(sample_rate, duration_samples)`。"""
    with contextlib.closing(wave.open(str(wav_path), "rb")) as wf:
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        sample_rate = wf.getframerate()
        nframes = wf.getnframes()
        if channels != 1 or sampwidth != 2:
            raise ValueError(
                f"Expected mono 16-bit PCM WAV at {wav_path}, got channels={channels}, sampwidth={sampwidth}."
            )
        if sample_rate != DEFAULT_AUDIO_SAMPLE_RATE:
            raise ValueError(
                f"Expected {DEFAULT_AUDIO_SAMPLE_RATE} Hz WAV at {wav_path}, got {sample_rate} Hz."
            )
        return sample_rate, nframes


def write_pcm16_mono_wav(wav_path: Path, pcm_bytes: bytes, *, sample_rate: int = DEFAULT_AUDIO_SAMPLE_RATE) -> None:
    """将 16-bit little-endian mono PCM 字节流原子写入标准 WAV 文件。"""
    wav_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = wav_path.with_suffix(".wav.tmp")
    try:
        with contextlib.closing(wave.open(str(tmp_path), "wb")) as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm_bytes)
        tmp_path.replace(wav_path)
    finally:
        if tmp_path.exists():
            with contextlib.suppress(OSError):
                tmp_path.unlink()


def synthesize_or_load_beat_audio(
    provider: TTSProvider,
    *,
    beat_id: str,
    spoken_text: str,
    audio_dir: Path,
    audio_rel_prefix: str = "media/audio",
) -> tuple[AudioSegmentMeta, bool]:
    """合成或复用单句 WAV 音频。

    只有当 `provider` / `model_version` / `voice` / `speed` / `normalizer_version` / `spoken_text_sha256`
    以及磁盘 WAV 字节 SHA-256 全部一致时才命中单句缓存。返回 `(AudioSegmentMeta, cache_hit)`。
    """
    wav_path = audio_dir / f"{beat_id}.wav"
    meta_path = audio_dir / f"{beat_id}.meta.json"
    spoken_hash = sha256_text(spoken_text)

    if wav_path.exists() and meta_path.exists():
        try:
            cached = AudioSegmentMeta.model_validate(read_json(meta_path))
            if (
                cached.beat_id == beat_id
                and cached.provider == provider.provider_kind
                and cached.model_version == provider.model_version
                and cached.voice == provider.voice
                and cached.speed == provider.speed
                and cached.normalizer_version == NORMALIZER_VERSION
                and cached.spoken_text_sha256 == spoken_hash
                and cached.audio_sha256 == sha256_file(wav_path)
            ):
                return cached, True
        except (OSError, ValueError, ValidationError):
            pass

    provider.synthesize_wav(spoken_text, wav_path)
    sample_rate, duration_samples = probe_wav_pcm_info(wav_path)
    audio_hash = sha256_file(wav_path)

    meta = AudioSegmentMeta(
        beat_id=beat_id,
        provider=provider.provider_kind,
        model_version=provider.model_version,
        voice=provider.voice,
        speed=provider.speed,
        normalizer_version=NORMALIZER_VERSION,
        spoken_text_sha256=spoken_hash,
        audio_rel_path=f"{audio_rel_prefix}/{beat_id}.wav",
        audio_sha256=audio_hash,
        sample_rate=sample_rate,
        duration_samples=duration_samples,
    )
    atomic_write_json(meta_path, meta.model_dump(mode="json"))
    return meta, False
