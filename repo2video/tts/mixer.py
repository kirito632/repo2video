"""采样级 24kHz PCM 主音轨混音器（支持精确采样偏移拼接与余弦平滑 BGM Ducking）。"""

from __future__ import annotations

import array
import contextlib
import math
import wave
from pathlib import Path

from repo2video.contracts import TimelineContract
from repo2video.tts.base import write_pcm16_mono_wav


def _read_pcm16_samples(wav_path: Path) -> array.array[int]:
    with contextlib.closing(wave.open(str(wav_path), "rb")) as wf:
        raw = wf.readframes(wf.getnframes())
    samples = array.array("h")
    samples.frombytes(raw)
    return samples


def _build_ducking_envelope(
    total_samples: int,
    sample_rate: int,
    speech_intervals: list[tuple[int, int]],
    *,
    base_vol: float,
    ducked_vol: float,
    ramp_ms: int = 160,
) -> list[float]:
    envelope = [base_vol] * total_samples
    if base_vol <= 0.0 or not speech_intervals:
        return envelope

    ramp_samples = max(1, round((ramp_ms * sample_rate) / 1000.0))
    for start, end in speech_intervals:
        lo = max(0, start - ramp_samples)
        hi = min(total_samples, end + ramp_samples)
        for idx in range(lo, hi):
            if idx < start:
                t = (idx - lo) / max(1, start - lo)
                gain = base_vol + (ducked_vol - base_vol) * (0.5 - 0.5 * math.cos(math.pi * t))
            elif idx >= end:
                t = (idx - end) / max(1, hi - end)
                gain = ducked_vol + (base_vol - ducked_vol) * (0.5 - 0.5 * math.cos(math.pi * t))
            else:
                gain = ducked_vol
            if gain < envelope[idx]:
                envelope[idx] = gain
    return envelope


def _procedural_ambient_sample(idx: int, sample_rate: int) -> float:
    t = idx / sample_rate
    # 低频柔和极客氛围铺底（C2 + G2 + D3 轻微慢速呼吸包络）
    pad = (
        0.50 * math.sin(2.0 * math.pi * 65.41 * t)
        + 0.30 * math.sin(2.0 * math.pi * 98.00 * t)
        + 0.20 * math.sin(2.0 * math.pi * 146.83 * t)
    )
    lfo = 0.78 + 0.22 * math.sin(2.0 * math.pi * 0.12 * t)
    return 1800.0 * pad * lfo


def mix_master_audio_wav(
    timeline: TimelineContract,
    workspace_root: Path,
    dest_wav_path: Path,
) -> None:
    """按 TimelineContract 绝对采样坐标混合全部语音片段与 BGM 自动闪避包络，输出 `master_audio.wav`。"""
    total = timeline.total_audio_samples
    sr = timeline.sample_rate
    mix_buf = [0.0] * total
    speech_intervals: list[tuple[int, int]] = []

    for scene in timeline.scenes:
        for beat in scene.beats:
            seg_path = workspace_root / beat.audio_rel_path
            seg_samples = _read_pcm16_samples(seg_path)
            start = beat.audio_start_sample
            count = min(len(seg_samples), max(0, total - start))
            for offset in range(count):
                mix_buf[start + offset] += float(seg_samples[offset])
            speech_intervals.append((start, start + count))

    base_vol = timeline.audio_mix.bgm_base_volume
    if base_vol > 0.0:
        envelope = _build_ducking_envelope(
            total,
            sr,
            speech_intervals,
            base_vol=base_vol,
            ducked_vol=timeline.audio_mix.bgm_ducked_volume,
        )
        for idx in range(total):
            mix_buf[idx] += _procedural_ambient_sample(idx, sr) * envelope[idx]

    out_arr = array.array("h", (max(-32768, min(32767, round(val))) for val in mix_buf))
    write_pcm16_mono_wav(dest_wav_path, out_arr.tobytes(), sample_rate=sr)
