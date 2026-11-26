"""Stage state machine fingerprints, envelopes, artifact manifests, and run state contracts."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

StageId = Literal[
    "s1_ingest",
    "s2_explore_facts",
    "s3_plan_script",
    "s4_synth_timeline",
    "s5_compile_dsl",
    "s6_verify_repair",
    "s7_render_bundle",
]

STAGE_ORDER: tuple[StageId, ...] = (
    "s1_ingest",
    "s2_explore_facts",
    "s3_plan_script",
    "s4_synth_timeline",
    "s5_compile_dsl",
    "s6_verify_repair",
    "s7_render_bundle",
)

TPayload = TypeVar("TPayload", bound=BaseModel)


class StageFingerprint(BaseModel):
    """决定某阶段产物是否允许安全复用的完整四维指纹（输入哈希 + 配置哈希 + 阶段版本 + 供应商模型版本）。"""

    model_config = ConfigDict(extra="forbid")

    stage_name: StageId
    stage_version: str = Field(default="1.0", min_length=1)
    input_hashes: dict[str, str] = Field(default_factory=dict)
    config_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    provider: str | None = None
    model_version: str | None = None
    dependency_versions: dict[str, str] = Field(default_factory=dict)

    def matches_reuse_policy(self, expected: StageFingerprint) -> bool:
        """仅当输入产物哈希、执行配置哈希、阶段算法版本与外部模型/语音版本全部一致时允许命中缓存。"""
        return (
            self.stage_name == expected.stage_name
            and self.stage_version == expected.stage_version
            and self.input_hashes == expected.input_hashes
            and self.config_hash == expected.config_hash
            and self.provider == expected.provider
            and self.model_version == expected.model_version
            and self.dependency_versions == expected.dependency_versions
        )


class StageEnvelope(BaseModel, Generic[TPayload]):
    """所有落盘阶段产物的第一事实源信封（内嵌完整 StageFingerprint 以抵御部分崩溃）。"""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.1"] = "1.1"
    stage: StageId
    fingerprint: StageFingerprint
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    payload: TPayload


class ArtifactManifestEntry(BaseModel):
    """`artifact_manifest.json` 中对单个已提交阶段产物的元数据登记。"""

    model_config = ConfigDict(extra="forbid")

    stage: StageId
    rel_path: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size_bytes: int = Field(ge=1)
    fingerprint: StageFingerprint
    committed_at: str


class ArtifactManifest(BaseModel):
    """统一记录每个阶段产物路径、哈希、字节大小与指纹的清单 (`artifact_manifest.json`)。"""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.1"] = "1.1"
    run_id: str
    entries: dict[StageId, ArtifactManifestEntry] = Field(default_factory=dict)


class RunStateManifest(BaseModel):
    """单次构建运行目录的执行状态摘要 (`run_state.json`)。"""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.1"] = "1.1"
    run_id: str
    target_input: str
    status: Literal["running", "completed", "failed", "cancelled"] = "running"
    current_stage: StageId = "s1_ingest"
    completed_stages: list[StageId] = Field(default_factory=list)
    failure_reason: str = ""
