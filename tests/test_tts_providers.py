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


def test_edge_tts_retries_transient_errors_and_fast_fails_on_auth_error(
    tmp_path: Path, monkeypatch: object
) -> None:
    import asyncio
    import sys
    import types

    import pytest

    from repo2video.infra.process_control import ManagedProcessResult
    from repo2video.tts import edge_provider as ep

    mp = pytest.MonkeyPatch() if not hasattr(monkeypatch, "setattr") else monkeypatch
    assert isinstance(mp, pytest.MonkeyPatch)

    attempts = 0
    mode = "transient_then_ok"

    class _FakeCommunicate:
        def __init__(self, text: str, voice: str, rate: str = "+0%") -> None:
            del text, voice, rate

        async def save(self, out_path: str) -> None:
            nonlocal attempts
            attempts += 1
            if mode == "transient_then_ok" and attempts <= 2:
                raise ConnectionResetError("websocket reset")
            if mode == "always_timeout":
                raise TimeoutError("timed out")
            if mode == "auth_error":
                raise RuntimeError("401 Unauthorized")
            Path(out_path).write_bytes(b"FAKE_MP3")

    fake_mod = types.SimpleNamespace(Communicate=_FakeCommunicate)
    mp.setitem(sys.modules, "edge_tts", fake_mod)
    mp.setattr(ep, "_resolve_ffmpeg_bin", lambda: "ffmpeg")

    def _drive_coro(coro: object) -> None:
        try:
            while True:
                coro.send(None)  # type: ignore[attr-defined]
        except StopIteration:
            return

    mp.setattr(asyncio, "run", _drive_coro)

    def _fake_ffmpeg(args: list[str], **_kwargs: object) -> ManagedProcessResult:
        Path(args[-1]).write_bytes(b"RIFFFAKEWAV")
        return ManagedProcessResult(
            args=tuple(args),
            returncode=0,
            stdout="",
            stderr="",
            duration_seconds=0.01,
        )

    mp.setattr(ep, "run_managed_command", _fake_ffmpeg)

    provider = ep.EdgeTTSProvider(max_retries=2, backoff_base_seconds=0.001)

    # 1. Succeeds on 3rd attempt after 2 transient errors
    out1 = tmp_path / "ok.wav"
    provider.synthesize_wav("hello", out1)
    assert attempts == 3
    assert out1.exists()

    # 2. Exhausts 2 retries (3 total attempts) on persistent timeout
    attempts = 0
    mode = "always_timeout"
    with pytest.raises(TimeoutError):
        provider.synthesize_wav("hello", tmp_path / "fail_timeout.wav")
    assert attempts == 3

    # 3. Fast-fails on 401 auth error with 0 retries (1 total attempt)
    attempts = 0
    mode = "auth_error"
    with pytest.raises(RuntimeError, match="401"):
        provider.synthesize_wav("hello", tmp_path / "fail_auth.wav")
    assert attempts == 1
