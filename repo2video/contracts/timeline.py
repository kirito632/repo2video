"""Stage 4 契约：采样级绝对主时钟音频 (`audio_start_sample`) + 30fps 最近帧视觉投影 (`visual_start_frame`)。

物理同步保证：
- 音频在统一 `sample_rate`（默认 24000 Hz）的绝对主音轨 (`master_audio.wav`) 上做采样级无缝混音，消除 MP3 切片头部填充延迟；
- 视觉事件统一用 `round(sample * fps / sample_rate)` 投影至整数帧，全局零累积漂移，任意单点量化偏差有界 `<= 16.67ms`（0.5 帧）。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .beat_script import NarrativeBeatScript

VIDEO_FPS: Literal[30] = 30
VIDEO_WIDTH: Literal[1920] = 1920
VIDEO_HEIGHT: Literal[1080] = 1080
DEFAULT_AUDIO_SAMPLE_RATE = 24_000
MAX_THEORETICAL_SYNC_ERROR_MS = 1000.0 / (2 * VIDEO_FPS)  # 16.6667 ms

DEFAULT_LEAD_IN_MS = 320
DEFAULT_INTER_BEAT_GAP_MS = 240
DEFAULT_TAIL_MS = 440
DEFAULT_TRANSITION_OVERLAP_FRAMES = 12


class AudioMixSpec(BaseModel):
    """BGM 自动闪避（Ducking）与节拍轻音效混音配置。"""

    model_config = ConfigDict(extra="forbid")

    bgm_track_id: str = "ambient_tech_dark_01"
    bgm_base_volume: float = Field(default=0.14, ge=0.0, le=0.5)
    bgm_ducked_volume: float = Field(default=0.05, ge=0.0, le=0.3)
    enable_beat_sfx: bool = True


class AudioSegmentMeta(BaseModel):
    """单句 TTS 产物的完整可复现与缓存失效元数据。"""

    model_config = ConfigDict(extra="forbid")

    beat_id: str = Field(pattern=r"^s\d{2}_b\d{2}$")
    provider: Literal["mock", "edge", "commercial"]
    model_version: str = Field(min_length=1)
    voice: str = Field(min_length=1)
    speed: float = Field(default=1.0, gt=0.25, le=3.0)
    normalizer_version: str = Field(default="1.0", min_length=1)
    spoken_text_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    audio_rel_path: str = Field(min_length=1)
    audio_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    sample_rate: int = Field(ge=8000, le=96000)
    duration_samples: int = Field(ge=800)


class BeatTiming(BaseModel):
    """单个 Beat 在绝对音频采样轴与 30fps 视频整数帧轴上的双轨精确映射。"""

    model_config = ConfigDict(extra="forbid")

    beat_id: str = Field(pattern=r"^s\d{2}_b\d{2}$")
    audio_rel_path: str = Field(min_length=1)
    sample_rate: int = Field(ge=8000)
    audio_start_sample: int = Field(ge=0)
    audio_end_sample: int = Field(gt=0)
    visual_start_frame: int = Field(ge=0)
    visual_end_frame: int = Field(gt=0)
    local_start_frame: int = Field(ge=0)
    local_end_frame: int = Field(gt=0)
    sync_quantization_ms: float = Field(
        description="视觉起始帧相对真实音频起始采样的离散化偏差毫秒数（有界于 [-16.7, +16.7] ms）。"
    )
    display_text: str
    emphasis_tokens: list[str] = Field(default_factory=list)
    fact_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_bounds(self) -> BeatTiming:
        if self.audio_end_sample <= self.audio_start_sample:
            raise ValueError(f"Beat {self.beat_id} audio_end_sample must be > audio_start_sample.")
        if self.visual_end_frame <= self.visual_start_frame:
            raise ValueError(f"Beat {self.beat_id} visual_end_frame must be > visual_start_frame.")
        if self.local_end_frame <= self.local_start_frame:
            raise ValueError(f"Beat {self.beat_id} local_end_frame must be > local_start_frame.")
        if abs(self.sync_quantization_ms) > (MAX_THEORETICAL_SYNC_ERROR_MS + 0.5):
            raise ValueError(
                f"Beat {self.beat_id} sync_quantization_ms ({self.sync_quantization_ms:.2f}ms) "
                f"exceeds half-frame quantization bound ({MAX_THEORETICAL_SYNC_ERROR_MS:.2f}ms)."
            )
        return self


class SceneTiming(BaseModel):
    """单个场景在全局时间轴与 Remotion TransitionSeries 中的精确帧区间。"""

    model_config = ConfigDict(extra="forbid")

    scene_id: str = Field(pattern=r"^s\d{2}$")
    duration_in_frames: int = Field(ge=30)
    global_start_frame: int = Field(ge=0)
    global_end_frame: int = Field(gt=0)
    transition_out_frames: int = Field(ge=0, le=30)
    beats: list[BeatTiming] = Field(min_length=1)

    @model_validator(mode="after")
    def _check_scene_bounds(self) -> SceneTiming:
        if self.global_end_frame - self.global_start_frame != self.duration_in_frames:
            raise ValueError(f"Scene {self.scene_id} global span must match duration_in_frames.")
        if self.beats[-1].local_end_frame > self.duration_in_frames:
            raise ValueError(f"Scene {self.scene_id} last beat overflows duration_in_frames.")
        return self


class TimelineContract(BaseModel):
    """全片声画同步的唯一时间权威契约。"""

    model_config = ConfigDict(extra="forbid")

    fps: Literal[30] = VIDEO_FPS
    width: Literal[1920] = VIDEO_WIDTH
    height: Literal[1080] = VIDEO_HEIGHT
    sample_rate: int = Field(default=DEFAULT_AUDIO_SAMPLE_RATE, ge=8000)
    master_audio_rel_path: str = "media/master_audio.wav"
    total_audio_samples: int = Field(ge=8000)
    total_duration_in_frames: int = Field(ge=90)
    total_duration_seconds: float = Field(gt=0.0)
    max_abs_sync_error_ms: float = Field(ge=0.0, le=17.5)
    audio_mix: AudioMixSpec = Field(default_factory=AudioMixSpec)
    segments_meta: list[AudioSegmentMeta] = Field(min_length=1)
    scenes: list[SceneTiming] = Field(min_length=1)

    def scene_map(self) -> dict[str, SceneTiming]:
        return {scene.scene_id: scene for scene in self.scenes}


def _sample_to_nearest_frame(sample_index: int, sample_rate: int, fps: int = VIDEO_FPS) -> int:
    return round((sample_index * fps) / sample_rate)


def build_timeline_contract(
    script: NarrativeBeatScript,
    segments_by_beat: Mapping[str, AudioSegmentMeta],
    *,
    sample_rate: int = DEFAULT_AUDIO_SAMPLE_RATE,
    lead_in_ms: int = DEFAULT_LEAD_IN_MS,
    inter_beat_gap_ms: int = DEFAULT_INTER_BEAT_GAP_MS,
    tail_ms: int = DEFAULT_TAIL_MS,
    transition_overlap_frames: int = DEFAULT_TRANSITION_OVERLAP_FRAMES,
    master_audio_rel_path: str = "media/master_audio.wav",
    audio_mix: AudioMixSpec | None = None,
) -> TimelineContract:
    """在单一全局绝对采样时钟上排布音频并投影最近整数帧，彻底消除逐句向上取整带来的累积漂移。"""
    lead_samples = round((lead_in_ms * sample_rate) / 1000.0)
    gap_samples = round((inter_beat_gap_ms * sample_rate) / 1000.0)
    tail_samples = round((tail_ms * sample_rate) / 1000.0)
    samples_per_frame = sample_rate / VIDEO_FPS

    global_sample_cursor = 0
    scene_timings: list[SceneTiming] = []
    ordered_segments: list[AudioSegmentMeta] = []
    max_abs_err_ms = 0.0
    total_scenes = len(script.scenes)

    for scene_idx, scene_script in enumerate(script.scenes):
        is_last = scene_idx == total_scenes - 1
        trans_out_frames = 0 if is_last else transition_overlap_frames

        scene_start_sample = global_sample_cursor
        scene_global_start_frame = _sample_to_nearest_frame(scene_start_sample, sample_rate)

        beat_sample_cursor = scene_start_sample + lead_samples
        beat_timings: list[BeatTiming] = []

        for beat_idx, beat in enumerate(scene_script.beats):
            if beat.beat_id not in segments_by_beat:
                raise KeyError(f"Missing AudioSegmentMeta for beat_id={beat.beat_id!r}")
            seg = segments_by_beat[beat.beat_id]
            if seg.sample_rate != sample_rate:
                raise ValueError(
                    f"Segment {beat.beat_id} sample_rate ({seg.sample_rate}) != timeline sample_rate ({sample_rate})."
                )
            ordered_segments.append(seg)

            audio_start = beat_sample_cursor
            audio_end = audio_start + seg.duration_samples

            vis_start = _sample_to_nearest_frame(audio_start, sample_rate)
            vis_end = max(vis_start + 3, _sample_to_nearest_frame(audio_end, sample_rate))

            local_start = max(0, vis_start - scene_global_start_frame)
            local_end = local_start + (vis_end - vis_start)

            audio_start_ms = (audio_start * 1000.0) / sample_rate
            vis_start_ms = (vis_start * 1000.0) / VIDEO_FPS
            quant_err_ms = round(vis_start_ms - audio_start_ms, 3)
            max_abs_err_ms = max(max_abs_err_ms, abs(quant_err_ms))

            beat_timings.append(
                BeatTiming(
                    beat_id=beat.beat_id,
                    audio_rel_path=seg.audio_rel_path,
                    sample_rate=sample_rate,
                    audio_start_sample=audio_start,
                    audio_end_sample=audio_end,
                    visual_start_frame=vis_start,
                    visual_end_frame=vis_end,
                    local_start_frame=local_start,
                    local_end_frame=local_end,
                    sync_quantization_ms=quant_err_ms,
                    display_text=beat.display_text,
                    emphasis_tokens=list(beat.emphasis_tokens),
                    fact_ids=list(beat.fact_ids),
                )
            )
            beat_sample_cursor = audio_end
            if beat_idx < len(scene_script.beats) - 1:
                beat_sample_cursor += gap_samples

        scene_end_sample_no_overlap = beat_sample_cursor + tail_samples
        min_end_frame = scene_global_start_frame + beat_timings[-1].local_end_frame + 6 + trans_out_frames
        projected_end_frame = max(
            min_end_frame,
            _sample_to_nearest_frame(scene_end_sample_no_overlap, sample_rate) + trans_out_frames,
        )
        duration_in_frames = max(30, projected_end_frame - scene_global_start_frame)

        scene_timings.append(
            SceneTiming(
                scene_id=scene_script.scene_id,
                duration_in_frames=duration_in_frames,
                global_start_frame=scene_global_start_frame,
                global_end_frame=scene_global_start_frame + duration_in_frames,
                transition_out_frames=trans_out_frames,
                beats=beat_timings,
            )
        )

        effective_advance_frames = duration_in_frames - trans_out_frames
        global_sample_cursor = round(
            (scene_global_start_frame + effective_advance_frames) * samples_per_frame
        )

    total_frames = scene_timings[-1].global_end_frame
    total_samples = max(global_sample_cursor, round(total_frames * samples_per_frame))
    return TimelineContract(
        sample_rate=sample_rate,
        master_audio_rel_path=master_audio_rel_path,
        total_audio_samples=total_samples,
        total_duration_in_frames=total_frames,
        total_duration_seconds=round(total_frames / VIDEO_FPS, 3),
        max_abs_sync_error_ms=round(max_abs_err_ms, 3),
        audio_mix=audio_mix or AudioMixSpec(),
        segments_meta=ordered_segments,
        scenes=scene_timings,
    )
