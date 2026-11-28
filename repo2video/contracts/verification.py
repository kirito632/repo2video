"""Stage 6 契约：支持 `audit_group`/`overlap_policy`/双模式帧抽样的 Gate A，以及融合视觉质量与语义对齐的 Gate B 账本。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .beat_script import SceneArchetypeId

AuditGroup = Literal[
    "background",
    "decorative",
    "content_card",
    "code_block",
    "diagram_node",
    "connector",
    "caption",
]

OverlapPolicy = Literal[
    "strict_no_overlap",
    "allow_connector_touch",
    "overlay_exempt",
]

SamplingMode = Literal[
    "steady_state",
    "motion_sweep",
    "vlm_review",
]

GateIssueKind = Literal[
    "safe_zone_breach",
    "text_overflow",
    "sibling_overlap",
    "motion_viewport_clip",
    "runtime_error",
    "blank_frame",
    "vlm_visual_crowding",
    "vlm_contrast_issue",
    "narrative_semantic_mismatch",
]


class BoundingBox(BaseModel):
    """1920x1080 视口坐标系下的实际渲染外接矩形。"""

    model_config = ConfigDict(extra="forbid")

    x: float
    y: float
    width: float
    height: float


class GateDiagnostic(BaseModel):
    """单条确定性几何/运动违规或 VLM 视觉/语义对齐诊断。"""

    model_config = ConfigDict(extra="forbid")

    kind: GateIssueKind
    sampling_mode: SamplingMode = "steady_state"
    audit_group: AuditGroup | None = None
    frame: int = Field(ge=0)
    beat_id: str
    selector_or_id: str
    message: str = Field(min_length=2, max_length=300)
    bbox: BoundingBox | None = None


class GateACheckOutput(BaseModel):
    """由前端 `remotion-studio verify` CLI 输出的单场景静态稳态 + 运动中间帧检测结果。"""

    model_config = ConfigDict(extra="forbid")

    scene_id: str
    passed: bool
    steady_state_frames: list[int]
    motion_sweep_frames: list[int] = Field(default_factory=list)
    contact_sheet_rel_path: str | None = None
    diagnostics: list[GateDiagnostic] = Field(default_factory=list)


class VLMReviewVerdict(BaseModel):
    """Gate B 单次多模态审查同时输出的【视觉排版质量】与【旁白-画面语义对齐】双维结构化裁决。

    注意：技术事实真伪（Technical Correctness）绝不依赖 VLM 裁决，严格由 FactStore 确定性规则负责。
    """

    model_config = ConfigDict(extra="forbid")

    passed: bool
    visual_quality_score: int = Field(ge=1, le=10)
    narrative_alignment_score: int = Field(ge=1, le=10)
    missing_expected_entities: list[str] = Field(default_factory=list)
    issues: list[GateDiagnostic] = Field(default_factory=list)
    repair_guidance: str = Field(default="", max_length=400)


class GateSceneAttempt(BaseModel):
    """单镜在一次 Gate A 或 Gate B 检验中的完整快照与前后 DSL Diff。"""

    model_config = ConfigDict(extra="forbid")

    attempt_index: int = Field(ge=0)
    gate: Literal["gate_a", "gate_b"]
    passed: bool
    visual_quality_score: int | None = None
    narrative_alignment_score: int | None = None
    contact_sheet_rel_path: str | None = None
    diagnostics: list[GateDiagnostic] = Field(default_factory=list)
    patch_summary: str = ""
    unified_dsl_diff: str = ""
    before_dsl_sha256: str = ""
    after_dsl_sha256: str = ""


class SceneVerificationRecord(BaseModel):
    """单个场景在 S6 阶段的完整验证、局部修复与降级汇总。"""

    model_config = ConfigDict(extra="forbid")

    scene_id: str
    initial_archetype: SceneArchetypeId
    final_archetype: SceneArchetypeId
    degraded: bool = False
    degrade_reason: str = ""
    attempts: list[GateSceneAttempt] = Field(default_factory=list)


class ThreeAxisQualitySummary(BaseModel):
    """三维质量评估面板指标（Technical Correctness + Visual Quality + Narrative Alignment）。"""

    model_config = ConfigDict(extra="forbid")

    # 维度 1：Technical Correctness（100% 确定性计算，不依赖 VLM）
    verified_fact_count: int = Field(ge=0)
    author_claimed_fact_count: int = Field(ge=0)
    fact_citation_coverage_ratio: float = Field(ge=0.0, le=1.0)
    max_audio_sync_error_ms: float = Field(ge=0.0)

    # 维度 2：Visual Quality（Gate A DOM + Gate B Visual）
    gate_a_first_pass_rate: float = Field(ge=0.0, le=1.0)
    mean_visual_quality_score: float | None = Field(default=None, ge=0.0, le=10.0)
    degraded_scene_count: int = Field(ge=0)

    # 维度 3：Narrative Alignment（DSL 前置实体核验 + Gate B Semantic）
    deterministic_entity_coverage_ratio: float = Field(ge=0.0, le=1.0)
    mean_narrative_alignment_score: float | None = Field(default=None, ge=0.0, le=10.0)


class GateVerificationLedger(BaseModel):
    """写入 `06_gate_ledger.json` 并同步嵌入静态可审计展厅的验证与三维质量总账本。"""

    model_config = ConfigDict(extra="forbid")

    all_passed_or_degraded: bool
    total_gate_a_runs: int = Field(ge=0)
    total_gate_b_runs: int = Field(ge=0)
    degraded_scene_ids: list[str] = Field(default_factory=list)
    quality_summary: ThreeAxisQualitySummary
    scenes: list[SceneVerificationRecord] = Field(default_factory=list)
