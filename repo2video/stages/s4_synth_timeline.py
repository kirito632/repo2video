"""Stage 4 (S4_SYNTH_TIMELINE): 逐句 TTS 合成、24kHz PCM 绝对主音轨混音与最近帧 TimelineContract 反推。"""

from __future__ import annotations

from repo2video.contracts import (
    DEFAULT_AUDIO_SAMPLE_RATE,
    AudioMixSpec,
    AudioSegmentMeta,
    BeatScriptItem,
    NarrativeBeatScript,
    StageFingerprint,
    StageWorkspaceProtocol,
    TimelineContract,
    build_timeline_contract,
)
from repo2video.infra.atomic_io import canonical_json_sha256
from repo2video.infra.concurrency import run_bounded_parallel
from repo2video.infra.tracing import TraceWriter
from repo2video.tts import (
    NORMALIZER_VERSION,
    TTSProvider,
    mix_master_audio_wav,
    synthesize_or_load_beat_audio,
)

S4_STAGE_VERSION = "1.0"


def run_s4_synth_timeline(
    script: NarrativeBeatScript,
    script_sha256: str,
    workspace: StageWorkspaceProtocol,
    tts_provider: TTSProvider,
    *,
    trace: TraceWriter | None = None,
    audio_mix: AudioMixSpec | None = None,
) -> tuple[TimelineContract, str]:
    """合成全部 Beat 语音片段、生成采样级主音轨 `master_audio.wav` 并锁定 `04_timeline.json`。"""
    effective_mix = audio_mix or AudioMixSpec()
    fingerprint = StageFingerprint(
        stage_name="s4_synth_timeline",
        stage_version=S4_STAGE_VERSION,
        input_hashes={"03_beat_script.json": script_sha256},
        config_hash=canonical_json_sha256(
            {
                "voice": tts_provider.voice,
                "speed": tts_provider.speed,
                "normalizer_version": NORMALIZER_VERSION,
                "sample_rate": DEFAULT_AUDIO_SAMPLE_RATE,
                "audio_mix": effective_mix.model_dump(mode="json"),
            }
        ),
        provider=tts_provider.provider_kind,
        model_version=tts_provider.model_version,
    )

    cached = workspace.try_load_cached_stage(
        "s4_synth_timeline", TimelineContract, expected_fingerprint=fingerprint
    )
    if cached is not None:
        timeline, entry = cached
        master_path = workspace.root / timeline.master_audio_rel_path
        if master_path.exists():
            if trace is not None:
                trace.record_stage_transition(
                    stage="s4_synth_timeline",
                    phase="cache_hit",
                    artifact_path=entry.rel_path,
                    artifact_sha256=entry.sha256,
                    reused_cache=True,
                )
            return timeline, entry.sha256

    if trace is not None:
        trace.record_stage_transition(stage="s4_synth_timeline", phase="started")

    ordered_beats = [beat for scene in script.scenes for beat in scene.beats]

    def _synth_beat(beat: BeatScriptItem) -> tuple[str, AudioSegmentMeta, bool]:
        meta, hit = synthesize_or_load_beat_audio(
            tts_provider,
            beat_id=beat.beat_id,
            spoken_text=beat.spoken_text,
            audio_dir=workspace.audio_dir,
        )
        return beat.beat_id, meta, hit

    synth_results = run_bounded_parallel(ordered_beats, _synth_beat, max_workers=4)

    segments_by_beat: dict[str, AudioSegmentMeta] = {}
    beat_cache_hits = 0
    for beat_id, meta, hit in synth_results:
        if hit:
            beat_cache_hits += 1
        segments_by_beat[beat_id] = meta

    timeline = build_timeline_contract(
        script,
        segments_by_beat,
        sample_rate=DEFAULT_AUDIO_SAMPLE_RATE,
        audio_mix=effective_mix,
    )

    master_wav_path = workspace.root / timeline.master_audio_rel_path
    mix_master_audio_wav(timeline, workspace.root, master_wav_path)

    entry = workspace.save_stage_artifact(
        "s4_synth_timeline", timeline, fingerprint=fingerprint
    )
    if trace is not None:
        trace.record_stage_transition(
            stage="s4_synth_timeline",
            phase="completed",
            artifact_path=entry.rel_path,
            artifact_sha256=entry.sha256,
            reused_cache=False,
            detail={
                "beat_count": len(segments_by_beat),
                "beat_cache_hits": beat_cache_hits,
                "total_frames": timeline.total_duration_in_frames,
                "max_abs_sync_error_ms": timeline.max_abs_sync_error_ms,
            },
        )
    return timeline, entry.sha256
