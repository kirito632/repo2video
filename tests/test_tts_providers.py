"""单元测试：验证 MockSineTTS 24kHz PCM 采样计数、单句 .meta.json 缓存命中及配置变更失效。"""

from __future__ import annotations

from pathlib import Path

from repo2video.tts import MockSineTTSProvider, probe_wav_pcm_info, synthesize_or_load_beat_audio


def test_mock_tts_synthesizes_24khz_pcm_and_caches_per_beat(tmp_path: Path) -> None:
    audio_dir = tmp_path / "media" / "audio"
    provider = MockSineTTSProvider(voice="mock-a", speed=1.0)

    meta1, hit1 = synthesize_or_load_beat_audio(
        provider,
        beat_id="s01_b01",
        spoken_text="测试采样级主音轨合成",
        audio_dir=audio_dir,
    )
    assert hit1 is False
    assert provider.synth_call_count == 1
    sr, nframes = probe_wav_pcm_info(audio_dir / "s01_b01.wav")
    assert sr == 24_000
    assert nframes == meta1.duration_samples

    # 同文本同配置二次调用必须命中单句缓存
    meta2, hit2 = synthesize_or_load_beat_audio(
        provider,
        beat_id="s01_b01",
        spoken_text="测试采样级主音轨合成",
        audio_dir=audio_dir,
    )
    assert hit2 is True
    assert provider.synth_call_count == 1
    assert meta2 == meta1

    # 仅修改语速或音色，必须自动失效重合成
    faster_provider = MockSineTTSProvider(voice="mock-a", speed=1.5)
    meta3, hit3 = synthesize_or_load_beat_audio(
        faster_provider,
        beat_id="s01_b01",
        spoken_text="测试采样级主音轨合成",
        audio_dir=audio_dir,
    )
    assert hit3 is False
    assert faster_provider.synth_call_count == 1
    assert meta3.duration_samples < meta1.duration_samples
