"""免费高可用的 Edge-TTS 语音合成器（输出经 FFmpeg 转码为统一 24kHz 16-bit mono PCM WAV）。"""

from __future__ import annotations

import asyncio
import contextlib
import shutil
import time
from pathlib import Path

from repo2video.contracts import DEFAULT_AUDIO_SAMPLE_RATE
from repo2video.infra.cancellation import is_cancelled
from repo2video.infra.process_control import run_managed_command
from repo2video.tts.base import TTSProviderKind

_NON_RETRYABLE_MARKERS = ("401", "403", "400", "unauthorized", "forbidden", "invalid")
_TRANSIENT_CLASS_MARKERS = (
    "websocket",
    "clienterror",
    "serverdisconnected",
    "noaudioreceived",
    "unexpectedresponse",
    "timeout",
    "connection",
)


def _is_transient_edge_error(exc: BaseException) -> bool:
    if isinstance(exc, (ValueError, TypeError, KeyError)):
        return False
    msg_lower = str(exc).lower()
    if any(marker in msg_lower for marker in _NON_RETRYABLE_MARKERS):
        return False
    if isinstance(exc, (TimeoutError, ConnectionError, OSError)):
        return True
    cls_name = type(exc).__name__.lower()
    mod_name = type(exc).__module__.lower()
    return any(
        marker in cls_name or marker in mod_name for marker in _TRANSIENT_CLASS_MARKERS
    )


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
        max_retries: int = 2,
        backoff_base_seconds: float = 0.5,
    ) -> None:
        if speed <= 0:
            raise ValueError("speed must be > 0.")
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0.")
        self.voice = voice
        self.speed = speed
        self.model_version = model_version
        self.max_retries = max_retries
        self.backoff_base_seconds = backoff_base_seconds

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
            for attempt in range(self.max_retries + 1):
                try:
                    asyncio.run(_save_mp3())
                    break
                except Exception as exc:
                    if attempt >= self.max_retries or not _is_transient_edge_error(exc):
                        raise
                    if is_cancelled():
                        raise RuntimeError("EdgeTTS synthesis cancelled during retry backoff.") from exc
                    if self.backoff_base_seconds > 0:
                        time.sleep(self.backoff_base_seconds * (2**attempt))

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
