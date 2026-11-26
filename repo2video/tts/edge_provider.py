"""免费高可用的 Edge-TTS 语音合成器（输出经 FFmpeg 转码为统一 24kHz 16-bit mono PCM WAV）。"""

from __future__ import annotations

import asyncio
import contextlib
import shutil
from pathlib import Path

from repo2video.contracts import DEFAULT_AUDIO_SAMPLE_RATE
from repo2video.infra.process_control import run_managed_command
from repo2video.tts.base import TTSProviderKind


def _resolve_ffmpeg_bin() -> str | None:
    found = shutil.which("ffmpeg")
    if found:
        return found
    repo_root = Path(__file__).resolve().parent.parent.parent
    pnpm_dir = repo_root / "node_modules" / ".pnpm"
    if pnpm_dir.exists():
        for name in ("ffmpeg.exe", "ffmpeg"):
            for candidate in pnpm_dir.glob(
                f"@remotion+compositor-*/node_modules/@remotion/compositor-*/{name}"
            ):
                if candidate.is_file():
                    return str(candidate)
    return None


class EdgeTTSProvider:
    """使用 `edge-tts` 生成自然语音并规范化为 24kHz PCM WAV。"""

    provider_kind: TTSProviderKind = "edge"

    def __init__(
        self,
        *,
        voice: str = "zh-CN-YunxiNeural",
        speed: float = 1.0,
        model_version: str = "edge-tts-v1",
    ) -> None:
        if speed <= 0:
            raise ValueError("speed must be > 0.")
        self.voice = voice
        self.speed = speed
        self.model_version = model_version

    def _rate_str(self) -> str:
        pct = round((self.speed - 1.0) * 100)
        return f"{pct:+d}%"

    def synthesize_wav(self, text: str, dest_wav_path: Path) -> None:
        import edge_tts

        ffmpeg_bin = _resolve_ffmpeg_bin()
        if not ffmpeg_bin:
            raise RuntimeError(
                "EdgeTTSProvider requires `ffmpeg` on PATH (or bundled with Remotion compositor) "
                "to decode MP3 into 24kHz PCM WAV."
            )

        dest_wav_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_mp3 = dest_wav_path.with_suffix(".edge.mp3")
        tmp_wav = dest_wav_path.with_suffix(".edge.wav")

        async def _save_mp3() -> None:
            communicate = edge_tts.Communicate(text, self.voice, rate=self._rate_str())
            await communicate.save(str(tmp_mp3))

        try:
            asyncio.run(_save_mp3())
            res = run_managed_command(
                [
                    ffmpeg_bin,
                    "-y",
                    "-i",
                    str(tmp_mp3),
                    "-ar",
                    str(DEFAULT_AUDIO_SAMPLE_RATE),
                    "-ac",
                    "1",
                    "-sample_fmt",
                    "s16",
                    str(tmp_wav),
                ],
                timeout_seconds=30.0,
                scrub_secrets=True,
            )
            if res.returncode != 0:
                raise RuntimeError(f"ffmpeg decode failed for EdgeTTS: {res.stderr.strip()}")
            tmp_wav.replace(dest_wav_path)
        finally:
            for p in (tmp_mp3, tmp_wav):
                if p.exists():
                    with contextlib.suppress(OSError):
                        p.unlink()
