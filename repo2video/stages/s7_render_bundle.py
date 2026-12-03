"""Stage 7 (S7_RENDER_BUNDLE): 组装 RenderBundle、调用 Remotion 渲染 MP4 并打包零后端静态 Showroom。"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Protocol

from repo2video.contracts import (
    FactStore,
    GateVerificationLedger,
    RenderBundle,
    RepoManifest,
    StageFingerprint,
    StageWorkspaceProtocol,
    StoryboardDSL,
    TimelineContract,
)
from repo2video.infra.atomic_io import atomic_write_json, canonical_json_sha256, sha256_file
from repo2video.infra.process_control import run_managed_command
from repo2video.infra.tracing import TraceWriter

S7_STAGE_VERSION = "1.2"
X264_PRESETS = {
    "superfast",
    "veryfast",
    "faster",
    "fast",
    "medium",
    "slow",
    "slower",
    "veryslow",
    "placebo",
}


def _resolve_render_profile() -> dict[str, str | int]:
    requested_preset = os.environ.get("REMOTION_X264_PRESET", "").strip()
    x264_preset = requested_preset if requested_preset in X264_PRESETS else "veryfast"

    requested_concurrency = os.environ.get("REMOTION_CONCURRENCY", "").strip()
    try:
        parsed_concurrency = float(requested_concurrency)
    except ValueError:
        parsed_concurrency = 0.0
    if parsed_concurrency >= 1 and parsed_concurrency.is_integer():
        concurrency = min(8, int(parsed_concurrency))
    else:
        cpu_count = max(1, os.cpu_count() or 1)
        concurrency = max(1, min(6, cpu_count // 2 or 1))

    return {
        "image_format": "jpeg",
        "jpeg_quality": 88,
        "x264_preset": x264_preset,
        "concurrency": concurrency,
    }


class VideoRendererProtocol(Protocol):
    """MP4 视频渲染器协议（支持真实 Remotion CLI 与离线测试替身）。"""

    def render_mp4(
        self,
        bundle_path: Path,
        out_mp4_path: Path,
        audio_path: Path | None,
        *,
        serve_url_dir: Path | None = None,
    ) -> None: ...


class RemotionMP4Renderer:
    """通过受控脱敏子进程调用 `@repo2video/remotion-studio` 的 `render-mp4` CLI。"""

    def __init__(self, studio_dir: Path | None = None) -> None:
        self.studio_dir = studio_dir or (
            Path(__file__).resolve().parent.parent.parent / "packages" / "remotion-studio"
        )

    def render_mp4(
        self,
        bundle_path: Path,
        out_mp4_path: Path,
        audio_path: Path | None,
        *,
        serve_url_dir: Path | None = None,
    ) -> None:
        tsx_bin = self.studio_dir / "node_modules" / ".bin" / (
            "tsx.cmd" if Path("C:/").exists() else "tsx"
        )
        cli_script = self.studio_dir / "cli" / "render-mp4.ts"
        cmd = [
            str(tsx_bin),
            str(cli_script),
            "--bundle",
            str(bundle_path),
            "--out",
            str(out_mp4_path),
        ]
        if audio_path is not None and audio_path.exists():
            cmd.extend(["--audio", str(audio_path)])
        if serve_url_dir is not None and (serve_url_dir / "index.html").exists():
            cmd.extend(["--serve-url", str(serve_url_dir)])

        res = run_managed_command(
            cmd,
            cwd=self.studio_dir,
            timeout_seconds=600.0,
            scrub_secrets=True,
        )
        if res.returncode != 0:
            raise RuntimeError(
                f"Remotion render-mp4 CLI failed (exit={res.returncode}): {res.stderr.strip()}"
            )
        if not out_mp4_path.exists():
            raise RuntimeError(f"Remotion render-mp4 succeeded but output missing: {out_mp4_path}")


def _ensure_showroom_dist(showroom_dist_dir: Path | None) -> Path:
    if showroom_dist_dir is not None:
        if not (showroom_dist_dir / "index.html").exists():
            raise FileNotFoundError(
                f"Provided showroom_dist_dir does not contain index.html: {showroom_dist_dir}"
            )
        return showroom_dist_dir

    repo_root = Path(__file__).resolve().parent.parent.parent
    showroom_pkg = repo_root / "packages" / "showroom-web"
    dist_dir = showroom_pkg / "dist"
    if (dist_dir / "index.html").exists():
        return dist_dir

    vite_bin = showroom_pkg / "node_modules" / ".bin" / (
        "vite.cmd" if Path("C:/").exists() else "vite"
    )
    res = run_managed_command(
        [str(vite_bin), "build"],
        cwd=showroom_pkg,
        timeout_seconds=120.0,
        scrub_secrets=True,
    )
    if res.returncode != 0 or not (dist_dir / "index.html").exists():
        raise RuntimeError(
            f"Failed to build showroom-web static dist (exit={res.returncode}): {res.stderr.strip()}"
        )
    return dist_dir


def _copy_static_showroom_bundle(
    *,
    showroom_dist_src: Path,
    showroom_out_dir: Path,
    bundle_json_path: Path,
    video_mp4_path: Path,
    contact_sheets_src_dir: Path,
) -> None:
    if showroom_out_dir.exists():
        shutil.rmtree(showroom_out_dir)
    shutil.copytree(showroom_dist_src, showroom_out_dir)
    shutil.copy2(bundle_json_path, showroom_out_dir / "render_bundle.json")
    shutil.copy2(video_mp4_path, showroom_out_dir / "video.mp4")

    if contact_sheets_src_dir.exists():
        target_sheets = showroom_out_dir / "contact_sheets"
        target_sheets.mkdir(parents=True, exist_ok=True)
        for png in sorted(contact_sheets_src_dir.glob("*.png")):
            shutil.copy2(png, target_sheets / png.name)


def _resolve_reusable_prebundle(
    workspace_root: Path,
    master_audio_path: Path,
    master_audio_sha: str,
) -> Path | None:
    """校验 S6 预打包 Remotion 目录是否存在且音频资产与当前主音轨一致。"""
    prebundle_dir = workspace_root / "artifacts" / ".remotion_bundle"
    if not (prebundle_dir / "index.html").is_file():
        return None
    if master_audio_path.exists():
        if not (prebundle_dir / "public" / master_audio_path.name).is_file():
            return None
        sha_marker = prebundle_dir / ".audio_sha256"
        if not sha_marker.exists() or sha_marker.read_text(encoding="utf-8").strip() != master_audio_sha:
            return None
    return prebundle_dir


def run_s7_render_bundle(
    repo_manifest: RepoManifest,
    fact_store: FactStore,
    timeline: TimelineContract,
    storyboard: StoryboardDSL,
    gate_ledger: GateVerificationLedger,
    verified_dsl_sha256: str,
    workspace: StageWorkspaceProtocol,
    renderer: VideoRendererProtocol,
    *,
    showroom_dist_dir: Path | None = None,
    trace: TraceWriter | None = None,
) -> tuple[RenderBundle, Path, Path, str]:
    """执行 Stage 7：生成 RenderBundle、渲染 `dist/video.mp4` 并打包静态 `dist/showroom/`。"""
    master_audio_path = workspace.root / timeline.master_audio_rel_path
    master_audio_sha = sha256_file(master_audio_path) if master_audio_path.exists() else ""
    ledger_path = workspace.root / "artifacts" / "06_gate_ledger.json"
    ledger_sha = (
        sha256_file(ledger_path)
        if ledger_path.exists()
        else canonical_json_sha256(gate_ledger.model_dump(mode="json"))
    )

    fingerprint = StageFingerprint(
        stage_name="s7_render_bundle",
        stage_version=S7_STAGE_VERSION,
        input_hashes={
            "06_storyboard_verified.json": verified_dsl_sha256,
            "06_gate_ledger.json": ledger_sha,
            "master_audio.wav": master_audio_sha,
        },
        config_hash=canonical_json_sha256(
            {"bundle_version": "1.0", "render_profile": _resolve_render_profile()}
        ),
        provider=type(renderer).__name__,
        model_version="remotion-h264",
    )

    dist_dir = workspace.root / "dist"
    video_mp4_path = dist_dir / "video.mp4"
    showroom_out_dir = dist_dir / "showroom"

    cached = workspace.try_load_cached_stage(
        "s7_render_bundle", RenderBundle, expected_fingerprint=fingerprint
    )
    if (
        cached is not None
        and video_mp4_path.exists()
        and (showroom_out_dir / "index.html").exists()
        and (showroom_out_dir / "render_bundle.json").exists()
    ):
        bundle, entry = cached
        if trace is not None:
            trace.record_stage_transition(
                stage="s7_render_bundle",
                phase="cache_hit",
                artifact_path=entry.rel_path,
                artifact_sha256=entry.sha256,
                reused_cache=True,
            )
        return bundle, video_mp4_path, showroom_out_dir, entry.sha256

    if trace is not None:
        trace.record_stage_transition(stage="s7_render_bundle", phase="started")

    bundle = RenderBundle(
        run_id=workspace.root.name,
        repo_manifest=repo_manifest,
        fact_store=fact_store,
        timeline=timeline,
        storyboard=storyboard,
        gate_ledger=gate_ledger,
    )

    dist_dir.mkdir(parents=True, exist_ok=True)
    raw_bundle_path = dist_dir / "render_bundle.json"
    atomic_write_json(raw_bundle_path, bundle.model_dump(mode="json"))

    prebundled_dir = _resolve_reusable_prebundle(
        workspace.root, master_audio_path, master_audio_sha
    )
    renderer.render_mp4(
        raw_bundle_path,
        video_mp4_path,
        master_audio_path if master_audio_path.exists() else None,
        serve_url_dir=prebundled_dir,
    )

    showroom_src = _ensure_showroom_dist(showroom_dist_dir)
    _copy_static_showroom_bundle(
        showroom_dist_src=showroom_src,
        showroom_out_dir=showroom_out_dir,
        bundle_json_path=raw_bundle_path,
        video_mp4_path=video_mp4_path,
        contact_sheets_src_dir=workspace.root / "media" / "contact_sheets",
    )

    entry = workspace.save_stage_artifact("s7_render_bundle", bundle, fingerprint=fingerprint)
    if trace is not None:
        trace.record_stage_transition(
            stage="s7_render_bundle",
            phase="completed",
            artifact_path=entry.rel_path,
            artifact_sha256=entry.sha256,
            reused_cache=False,
            detail={
                "video_mp4": str(video_mp4_path),
                "showroom_index": str(showroom_out_dir / "index.html"),
            },
        )
    return bundle, video_mp4_path, showroom_out_dir, entry.sha256
