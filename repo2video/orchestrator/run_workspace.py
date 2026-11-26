"""`runs/<run_id>/` 运行目录、四维 `StageFingerprint` 缓存门禁与防崩溃断层自愈恢复器。

崩溃一致性保证：
若进程在原子写完 `artifacts/04_timeline.json` 后、尚未更新 `artifact_manifest.json` 或 `run_state.json` 时崩溃，
下次启动 `initialize_and_reconcile()` 会自动扫描阶段产物信封并补齐清单与状态游标，绝不丢失已提交成果。
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from repo2video.contracts import (
    STAGE_ORDER,
    ArtifactManifest,
    ArtifactManifestEntry,
    RunStateManifest,
    StageEnvelope,
    StageFingerprint,
    StageId,
)
from repo2video.infra.atomic_io import atomic_write_json, read_json, sha256_file

TPayload = TypeVar("TPayload", bound=BaseModel)

STAGE_ARTIFACT_FILENAMES: dict[StageId, str] = {
    "s1_ingest": "01_repo_manifest.json",
    "s2_explore_facts": "02_fact_store.json",
    "s3_plan_script": "03_beat_script.json",
    "s4_synth_timeline": "04_timeline.json",
    "s5_compile_dsl": "05_storyboard_init.json",
    "s6_verify_repair": "06_storyboard_verified.json",
    "s7_render_bundle": "07_render_bundle.json",
}


class RunWorkspace:
    """管理单次构建运行目录的原子持久化、`StageFingerprint` 复用判定与崩溃自愈恢复。"""

    def __init__(self, root_dir: str | Path, *, run_id: str, target_input: str = "") -> None:
        self.root = Path(root_dir).resolve()
        self.run_id = run_id
        self.target_input = target_input
        self.artifacts_dir = self.root / "artifacts"
        self.audio_dir = self.root / "media" / "audio"
        self.contact_sheets_dir = self.root / "media" / "contact_sheets"
        self.dist_dir = self.root / "dist"
        self.manifest_path = self.root / "artifact_manifest.json"
        self.state_path = self.root / "run_state.json"
        self.trace_path = self.root / "trace.jsonl"

    def initialize(self) -> tuple[RunStateManifest, ArtifactManifest]:
        """初始化目录并执行崩溃断层自愈对齐（以真实落盘且校验合法的阶段信封为准补齐 Manifest 与状态游标）。"""
        for folder in (
            self.artifacts_dir,
            self.audio_dir,
            self.contact_sheets_dir,
            self.dist_dir,
        ):
            folder.mkdir(parents=True, exist_ok=True)

        state = (
            RunStateManifest.model_validate(read_json(self.state_path))
            if self.state_path.exists()
            else RunStateManifest(run_id=self.run_id, target_input=self.target_input)
        )
        manifest = (
            ArtifactManifest.model_validate(read_json(self.manifest_path))
            if self.manifest_path.exists()
            else ArtifactManifest(run_id=self.run_id)
        )

        reconciled_dirty = not self.state_path.exists() or not self.manifest_path.exists()

        for stage in STAGE_ORDER:
            path = self.artifact_path(stage)
            if not path.exists():
                if stage in manifest.entries:
                    manifest.entries.pop(stage, None)
                    reconciled_dirty = True
                continue

            disk_sha = sha256_file(path)
            size_bytes = path.stat().st_size
            existing_entry = manifest.entries.get(stage)
            if existing_entry is not None and existing_entry.sha256 == disk_sha:
                if stage not in state.completed_stages:
                    state.completed_stages.append(stage)
                    state.current_stage = stage
                    reconciled_dirty = True
                continue

            # 发现写完了产物文件但 manifest/run_state 尚未登记（或被更新）的崩溃断层，执行信封头校验自愈
            try:
                raw: Any = read_json(path)
                if not isinstance(raw, dict) or raw.get("stage") != stage:
                    continue
                fp = StageFingerprint.model_validate(raw.get("fingerprint"))
                created_at = str(raw.get("created_at") or datetime.now(UTC).isoformat())
            except (OSError, ValueError, ValidationError):
                continue

            manifest.entries[stage] = ArtifactManifestEntry(
                stage=stage,
                rel_path=path.relative_to(self.root).as_posix(),
                sha256=disk_sha,
                size_bytes=size_bytes,
                fingerprint=fp,
                committed_at=created_at,
            )
            if stage not in state.completed_stages:
                state.completed_stages.append(stage)
            state.current_stage = stage
            reconciled_dirty = True

        if reconciled_dirty:
            atomic_write_json(self.manifest_path, manifest.model_dump(mode="json"))
            atomic_write_json(self.state_path, state.model_dump(mode="json"))

        return state, manifest

    def artifact_path(self, stage: StageId) -> Path:
        return self.artifacts_dir / STAGE_ARTIFACT_FILENAMES[stage]

    def save_stage_artifact(
        self,
        stage: StageId,
        payload: BaseModel,
        *,
        fingerprint: StageFingerprint,
    ) -> ArtifactManifestEntry:
        """先原子落盘带 StageFingerprint 的产物信封，再更新 artifact_manifest.json 与 run_state.json。"""
        if fingerprint.stage_name != stage:
            raise ValueError(f"Fingerprint stage_name ({fingerprint.stage_name}) != stage ({stage}).")

        created_at = datetime.now(UTC).isoformat()
        envelope_dict = {
            "schema_version": "1.1",
            "stage": stage,
            "fingerprint": fingerprint.model_dump(mode="json"),
            "created_at": created_at,
            "payload": payload.model_dump(mode="json"),
        }
        target_path = self.artifact_path(stage)
        artifact_sha256, size_bytes = atomic_write_json(target_path, envelope_dict)

        state, manifest = self.initialize()
        entry = ArtifactManifestEntry(
            stage=stage,
            rel_path=target_path.relative_to(self.root).as_posix(),
            sha256=artifact_sha256,
            size_bytes=size_bytes,
            fingerprint=fingerprint,
            committed_at=created_at,
        )
        manifest.entries[stage] = entry
        if stage not in state.completed_stages:
            state.completed_stages.append(stage)
        state.current_stage = stage

        atomic_write_json(self.manifest_path, manifest.model_dump(mode="json"))
        atomic_write_json(self.state_path, state.model_dump(mode="json"))
        return entry

    def invalidate_from_stage(self, from_stage: StageId) -> list[StageId]:
        """支持 `--from-stage` 定向重跑：清除指定阶段及全部下游阶段的登记与旧产物文件。"""
        state, manifest = self.initialize()
        start_idx = STAGE_ORDER.index(from_stage)
        invalidated = list(STAGE_ORDER[start_idx:])
        for stage in invalidated:
            path = self.artifact_path(stage)
            if path.exists():
                path.unlink()
            manifest.entries.pop(stage, None)
            if stage in state.completed_stages:
                state.completed_stages.remove(stage)
        state.current_stage = from_stage
        atomic_write_json(self.manifest_path, manifest.model_dump(mode="json"))
        atomic_write_json(self.state_path, state.model_dump(mode="json"))
        return invalidated

    def try_load_cached_stage(
        self,
        stage: StageId,
        payload_type: type[TPayload],
        *,
        expected_fingerprint: StageFingerprint,
    ) -> tuple[TPayload, ArtifactManifestEntry] | None:
        """同时校验磁盘文件存在、字节 SHA-256 未损坏、Schema 合法且四维 StageFingerprint 完全匹配。"""
        _, manifest = self.initialize()
        entry = manifest.entries.get(stage)
        if entry is None:
            return None
        if not entry.fingerprint.matches_reuse_policy(expected_fingerprint):
            return None

        target_path = self.artifact_path(stage)
        if not target_path.exists() or sha256_file(target_path) != entry.sha256:
            return None

        raw = read_json(target_path)
        envelope = StageEnvelope[payload_type].model_validate(raw)  # type: ignore[valid-type]
        if not envelope.fingerprint.matches_reuse_policy(expected_fingerprint):
            return None
        return envelope.payload, entry
