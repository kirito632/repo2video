"""Stage 5 契约：强约束 Remotion 分镜 DSL（4 个 P0 重型模板 + 1 个轻量收尾卡 + 双层布局 `DiagramSlot`）。

架构升级（M0.1）：
1. **双层机制画布 (`DiagramSlot`)**：
   - 第一层为标准布局容器（`FlowLayout` 有向流/循环、`TreeLayout` 父子层级树、`GridLayout` 12x8 卡片网格）；
   - 第二层为受控图元（`service_node`、`queue_track`、`stack_frames`、`data_packet`、`highlight_region` + `DiagramEdge`）；
   - 在 `flow` 与 `tree` 模式下，LLM 只需声明拓扑关系，具体像素坐标与端口避让由前端确定性布局算法计算。
2. **代码聚光灯证据类型硬门禁**：禁止把 `documentation`（如 `README.md`）塞进 `CodeSpotlightScene` / `SplitMechanismScene` 冒充源码实现。
3. **语义对齐前置核验**：校验每个 Beat 的 `expected_visual_entities` 在当前场景 `represented_entities` 中有显式映射。
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .beat_script import NarrativeBeatScript
from .fact_store import EvidenceType, FactStore
from .timeline import SceneTiming, TimelineContract

GRID_COLS: Literal[12] = 12
GRID_ROWS: Literal[8] = 8
BEAT_STEPPING_THRESHOLD_FRAMES = 180  # > 6.0s @ 30fps 强制至少 2 次内部状态步进

CODE_SPOTLIGHT_ALLOWED_EVIDENCE: frozenset[EvidenceType] = frozenset(
    {"source_code", "test_case", "benchmark", "config"}
)

ControlledPrimitiveKind = Literal[
    "service_node",
    "queue_track",
    "stack_frames",
    "data_packet",
    "highlight_region",
]
BeatVisualEffect = Literal["appear", "highlight", "pulse", "move_token", "dim"]


class GridBox(BaseModel):
    """仅当容器选择 `GridLayout` 时使用的 12×8 逻辑网格区域。"""

    model_config = ConfigDict(extra="forbid")

    col: int = Field(ge=1, le=GRID_COLS)
    row: int = Field(ge=1, le=GRID_ROWS)
    col_span: int = Field(ge=1, le=6)
    row_span: int = Field(ge=1, le=4)

    @model_validator(mode="after")
    def _validate_inside_grid(self) -> GridBox:
        if self.col + self.col_span - 1 > GRID_COLS:
            raise ValueError(
                f"GridBox col ({self.col}) + col_span ({self.col_span}) overflows {GRID_COLS} columns."
            )
        if self.row + self.row_span - 1 > GRID_ROWS:
            raise ValueError(
                f"GridBox row ({self.row}) + row_span ({self.row_span}) overflows {GRID_ROWS} rows."
            )
        return self


class FlowLayoutSpec(BaseModel):
    """第一层容器 A：水平或垂直有向流/状态环，由前端分层布局引擎自动计算坐标与连线。"""

    model_config = ConfigDict(extra="forbid")

    layout: Literal["flow"] = "flow"
    direction: Literal["LR", "TB"] = "LR"


class TreeLayoutSpec(BaseModel):
    """第一层容器 B：父子层级树（适用于 Windows 进程作业树、AST、调用层级）。"""

    model_config = ConfigDict(extra="forbid")

    layout: Literal["tree"] = "tree"
    orientation: Literal["TB", "LR"] = "TB"
    root_id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,30}$")


class GridLayoutSpec(BaseModel):
    """第一层容器 C：12×8 归一化卡片网格（带二维静态碰撞前置过滤）。"""

    model_config = ConfigDict(extra="forbid")

    layout: Literal["grid"] = "grid"
    cols: Literal[12] = GRID_COLS
    rows: Literal[8] = GRID_ROWS


LayoutContainerSpec = Annotated[
    FlowLayoutSpec | TreeLayoutSpec | GridLayoutSpec,
    Field(discriminator="layout"),
]


class DiagramPrimitive(BaseModel):
    """第二层受控图元原语。"""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,30}$")
    kind: ControlledPrimitiveKind
    label: str = Field(min_length=1, max_length=32)
    sublabel: str = Field(default="", max_length=48)
    items: list[str] = Field(default_factory=list, max_length=5)
    parent_id: str | None = Field(
        default=None,
        description="当外层容器为 `TreeLayoutSpec` 时指定父节点 ID（根节点为 None）。",
    )
    grid_box: GridBox | None = Field(
        default=None,
        description="仅当外层容器为 `GridLayoutSpec` 时必填；`flow`/`tree` 容器严禁手填像素坐标。",
    )


class DiagramEdge(BaseModel):
    """图元间连接边（支持标注循环回边 `is_cycle_back_edge` 供前端走弧线通道）。"""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,30}$")
    from_id: str
    to_id: str
    label: str = Field(default="", max_length=24)
    is_cycle_back_edge: bool = False


class DiagramBeatAction(BaseModel):
    """绑定到 beat_id 的图元动效切换。"""

    model_config = ConfigDict(extra="forbid")

    beat_id: str = Field(pattern=r"^s\d{2}_b\d{2}$")
    target_ids: list[str] = Field(min_length=1, max_length=8)
    effect: BeatVisualEffect


class DiagramSlot(BaseModel):
    """两层受控机制可视化插槽（容器层 + 图元层）。"""

    model_config = ConfigDict(extra="forbid")

    container: LayoutContainerSpec
    primitives: list[DiagramPrimitive] = Field(min_length=1, max_length=8)
    edges: list[DiagramEdge] = Field(default_factory=list, max_length=12)
    beat_actions: list[DiagramBeatAction] = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def _validate_container_topology_and_refs(self) -> DiagramSlot:
        prim_ids: set[str] = set()
        for prim in self.primitives:
            if prim.id in prim_ids:
                raise ValueError(f"Duplicate DiagramPrimitive id: {prim.id!r}")
            prim_ids.add(prim.id)

        if isinstance(self.container, GridLayoutSpec):
            occupied: dict[tuple[int, int], str] = {}
            for prim in self.primitives:
                if prim.grid_box is None:
                    raise ValueError(
                        f"DiagramPrimitive {prim.id!r} must provide grid_box when container.layout == 'grid'."
                    )
                box = prim.grid_box
                for c in range(box.col, box.col + box.col_span):
                    for r in range(box.row, box.row + box.row_span):
                        existing = occupied.get((c, r))
                        if existing is not None:
                            raise ValueError(
                                f"Static grid pre-filter collision at (col={c}, row={r}) between {existing!r} and {prim.id!r}."
                            )
                        occupied[(c, r)] = prim.id
        elif isinstance(self.container, TreeLayoutSpec):
            if self.container.root_id not in prim_ids:
                raise ValueError(
                    f"TreeLayoutSpec root_id {self.container.root_id!r} not found in primitives."
                )
            parent_map: dict[str, str | None] = {}
            for prim in self.primitives:
                if prim.id == self.container.root_id and prim.parent_id is not None:
                    raise ValueError(f"Tree root {prim.id!r} must have parent_id=None.")
                if prim.id != self.container.root_id:
                    if prim.parent_id is None or prim.parent_id not in prim_ids:
                        raise ValueError(
                            f"Non-root tree primitive {prim.id!r} must reference an existing parent_id."
                        )
                    if prim.parent_id == prim.id:
                        raise ValueError(f"Tree primitive {prim.id!r} cannot be its own parent.")
                parent_map[prim.id] = prim.parent_id

            # 环路检测
            for node_id in prim_ids:
                visited: set[str] = set()
                cursor: str | None = node_id
                while cursor is not None:
                    if cursor in visited:
                        raise ValueError(f"Cycle detected in TreeLayoutSpec involving {cursor!r}.")
                    visited.add(cursor)
                    cursor = parent_map.get(cursor)

        edge_ids: set[str] = set()
        for edge in self.edges:
            if edge.id in edge_ids or edge.id in prim_ids:
                raise ValueError(f"Duplicate DiagramEdge id: {edge.id!r}")
            edge_ids.add(edge.id)
            if edge.from_id not in prim_ids or edge.to_id not in prim_ids:
                raise ValueError(
                    f"DiagramEdge {edge.id!r} references unknown primitive ({edge.from_id!r} -> {edge.to_id!r})."
                )

        valid_targets = prim_ids | edge_ids
        for action in self.beat_actions:
            for tid in action.target_ids:
                if tid not in valid_targets:
                    raise ValueError(
                        f"DiagramBeatAction on {action.beat_id} references unknown target_id {tid!r}."
                    )
        return self


# --- P0-1. HeroHookScene ---
class HeroBadge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=2, max_length=28)
    value: str = Field(min_length=1, max_length=28)


class HeroHookSceneSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scene_id: str = Field(pattern=r"^s\d{2}$")
    archetype: Literal["hero_hook"] = "hero_hook"
    repo_title: str = Field(min_length=1, max_length=48)
    tagline: str = Field(min_length=6, max_length=84)
    pain_points: list[str] = Field(min_length=1, max_length=3)
    badges: list[HeroBadge] = Field(min_length=1, max_length=4)
    fact_ids: list[str] = Field(default_factory=list)


# --- P0-2. TopologyFlowScene ---
class TopologyNode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,30}$")
    label: str = Field(min_length=2, max_length=28)
    subtitle: str = Field(default="", max_length=40)
    layer: int = Field(ge=0, le=3)


class TopologyEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,30}$")
    from_id: str
    to_id: str
    label: str = Field(default="", max_length=24)


class TopologyBeatHighlight(BaseModel):
    model_config = ConfigDict(extra="forbid")

    beat_id: str = Field(pattern=r"^s\d{2}_b\d{2}$")
    active_node_ids: list[str] = Field(min_length=1, max_length=5)
    pulse_edge_ids: list[str] = Field(default_factory=list, max_length=4)
    caption_note: str = Field(default="", max_length=64)


class TopologyFlowSceneSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scene_id: str = Field(pattern=r"^s\d{2}$")
    archetype: Literal["topology_flow"] = "topology_flow"
    heading: str = Field(min_length=2, max_length=48)
    fact_ids: list[str] = Field(min_length=1, max_length=6)
    represented_entities: list[str] = Field(default_factory=list, max_length=20)
    nodes: list[TopologyNode] = Field(min_length=3, max_length=7)
    edges: list[TopologyEdge] = Field(min_length=2, max_length=10)
    beat_highlights: list[TopologyBeatHighlight] = Field(min_length=1, max_length=6)

    @model_validator(mode="after")
    def _validate_topology_refs(self) -> TopologyFlowSceneSpec:
        node_ids = {n.id for n in self.nodes}
        if len(node_ids) != len(self.nodes):
            raise ValueError(f"TopologyFlowScene {self.scene_id} has duplicate node IDs.")
        edge_ids: set[str] = set()
        for e in self.edges:
            if e.id in edge_ids:
                raise ValueError(f"TopologyFlowScene {self.scene_id} has duplicate edge ID {e.id!r}.")
            edge_ids.add(e.id)
            if e.from_id not in node_ids or e.to_id not in node_ids:
                raise ValueError(
                    f"TopologyEdge {e.id!r} references unknown node ({e.from_id!r} -> {e.to_id!r})."
                )
        for hl in self.beat_highlights:
            for nid in hl.active_node_ids:
                if nid not in node_ids:
                    raise ValueError(f"Beat {hl.beat_id} references unknown node {nid!r}.")
            for eid in hl.pulse_edge_ids:
                if eid not in edge_ids:
                    raise ValueError(f"Beat {hl.beat_id} references unknown edge {eid!r}.")
        return self


# --- P0-3. CodeSpotlightScene ---
class CodeFocusStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    beat_id: str = Field(pattern=r"^s\d{2}_b\d{2}$")
    focus_start_line: int = Field(ge=1)
    focus_end_line: int = Field(ge=1)
    callout: str = Field(min_length=4, max_length=72)

    @model_validator(mode="after")
    def _check_order(self) -> CodeFocusStep:
        if self.focus_end_line < self.focus_start_line:
            raise ValueError("focus_end_line must be >= focus_start_line.")
        return self


class CodeSpotlightSceneSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scene_id: str = Field(pattern=r"^s\d{2}$")
    archetype: Literal["code_spotlight"] = "code_spotlight"
    heading: str = Field(min_length=2, max_length=48)
    primary_fact_id: str = Field(pattern=r"^fact_[a-z0-9_]{2,32}$")
    fact_ids: list[str] = Field(min_length=1, max_length=4)
    represented_entities: list[str] = Field(default_factory=list, max_length=20)
    focus_steps: list[CodeFocusStep] = Field(min_length=1, max_length=5)

    @model_validator(mode="after")
    def _ensure_primary_in_facts(self) -> CodeSpotlightSceneSpec:
        if self.primary_fact_id not in self.fact_ids:
            self.fact_ids = [self.primary_fact_id, *self.fact_ids]
        return self


# --- P0-4. SplitMechanismScene ---
class SplitMechanismSceneSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scene_id: str = Field(pattern=r"^s\d{2}$")
    archetype: Literal["split_mechanism"] = "split_mechanism"
    heading: str = Field(min_length=2, max_length=48)
    primary_fact_id: str = Field(pattern=r"^fact_[a-z0-9_]{2,32}$")
    fact_ids: list[str] = Field(min_length=1, max_length=6)
    represented_entities: list[str] = Field(default_factory=list, max_length=20)
    focus_steps: list[CodeFocusStep] = Field(min_length=1, max_length=5)
    diagram_slot: DiagramSlot

    @model_validator(mode="after")
    def _ensure_primary_in_facts(self) -> SplitMechanismSceneSpec:
        if self.primary_fact_id not in self.fact_ids:
            self.fact_ids = [self.primary_fact_id, *self.fact_ids]
        return self


# --- Lightweight Closure: OutroSummaryScene ---
class SummaryTakeaway(BaseModel):
    model_config = ConfigDict(extra="forbid")

    beat_id: str = Field(pattern=r"^s\d{2}_b\d{2}$")
    title: str = Field(min_length=2, max_length=36)
    detail: str = Field(min_length=4, max_length=76)
    fact_ids: list[str] = Field(default_factory=list, max_length=3)


class OutroSummarySceneSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scene_id: str = Field(pattern=r"^s\d{2}$")
    archetype: Literal["outro_summary"] = "outro_summary"
    heading: str = Field(min_length=2, max_length=48)
    takeaways: list[SummaryTakeaway] = Field(min_length=2, max_length=4)
    commit_sha: str = Field(min_length=7, max_length=64)
    verified_fact_count: int = Field(ge=1)
    fact_ids: list[str] = Field(default_factory=list)


SceneSpec = Annotated[
    HeroHookSceneSpec
    | TopologyFlowSceneSpec
    | CodeSpotlightSceneSpec
    | SplitMechanismSceneSpec
    | OutroSummarySceneSpec,
    Field(discriminator="archetype"),
]


class StoryboardDSL(BaseModel):
    """全片视觉分镜强约束 DSL。"""

    model_config = ConfigDict(extra="forbid")

    version: Literal["1.1"] = "1.1"
    theme: Literal["dark_engineering_v1"] = "dark_engineering_v1"
    scenes: list[SceneSpec] = Field(min_length=5, max_length=7)

    def validate_against_contracts(
        self,
        fact_store: FactStore,
        timeline: TimelineContract,
        script: NarrativeBeatScript | None = None,
    ) -> None:
        """执行跨契约硬校验：
        1. 场景顺序与 beat_id 匹配 TimelineContract；
        2. 源码聚光灯必须绑定真实代码/测试/基准文件（严禁拿 `.md` 文档冒充代码窗口）；
        3. 超 6s 多 Beat 场景必须至少触发 2 个不同 beat_id 的视觉步进；
        4. 若传入 `script`，确定性核验每个技术场景覆盖了其 Beat 声明的 `expected_visual_entities`。
        """
        facts = fact_store.fact_map()
        scene_timings = timeline.scene_map()
        script_map = {s.scene_id: s for s in script.scenes} if script is not None else {}

        if [s.scene_id for s in self.scenes] != [t.scene_id for t in timeline.scenes]:
            raise ValueError("StoryboardDSL scene_id sequence does not match TimelineContract.")

        for scene in self.scenes:
            timing = scene_timings[scene.scene_id]
            valid_beats = {b.beat_id for b in timing.beats}

            for fid in scene.fact_ids:
                if fid not in facts:
                    raise ValueError(f"Scene {scene.scene_id} references unknown fact_id {fid!r}.")

            referenced_beats: set[str] = set()
            semantic_tokens: set[str] = set()

            if isinstance(scene, TopologyFlowSceneSpec):
                semantic_tokens.update(e.lower() for e in scene.represented_entities)
                semantic_tokens.update(n.id.lower() for n in scene.nodes)
                for hl in scene.beat_highlights:
                    _require_valid_beat(scene.scene_id, hl.beat_id, valid_beats)
                    referenced_beats.add(hl.beat_id)
            elif isinstance(scene, CodeSpotlightSceneSpec):
                primary = facts[scene.primary_fact_id]
                _require_code_capable_evidence(scene.scene_id, primary.fact_id, primary.evidence.evidence_type)
                semantic_tokens.update(e.lower() for e in scene.represented_entities)
                for step in scene.focus_steps:
                    _require_valid_beat(scene.scene_id, step.beat_id, valid_beats)
                    _require_focus_within_fact(
                        scene.scene_id, step, primary.evidence.start_line, primary.evidence.end_line
                    )
                    referenced_beats.add(step.beat_id)
            elif isinstance(scene, SplitMechanismSceneSpec):
                primary = facts[scene.primary_fact_id]
                _require_code_capable_evidence(scene.scene_id, primary.fact_id, primary.evidence.evidence_type)
                semantic_tokens.update(e.lower() for e in scene.represented_entities)
                semantic_tokens.update(p.id.lower() for p in scene.diagram_slot.primitives)
                for step in scene.focus_steps:
                    _require_valid_beat(scene.scene_id, step.beat_id, valid_beats)
                    _require_focus_within_fact(
                        scene.scene_id, step, primary.evidence.start_line, primary.evidence.end_line
                    )
                    referenced_beats.add(step.beat_id)
                for action in scene.diagram_slot.beat_actions:
                    _require_valid_beat(scene.scene_id, action.beat_id, valid_beats)
                    referenced_beats.add(action.beat_id)
            elif isinstance(scene, OutroSummarySceneSpec):
                for tk in scene.takeaways:
                    _require_valid_beat(scene.scene_id, tk.beat_id, valid_beats)
                    for fid in tk.fact_ids:
                        if fid not in facts:
                            raise ValueError(f"Takeaway in {scene.scene_id} references unknown fact_id {fid!r}.")

            if (
                scene.archetype not in {"hero_hook", "outro_summary"}
                and timing.duration_in_frames > BEAT_STEPPING_THRESHOLD_FRAMES
                and len(timing.beats) >= 2
                and len(referenced_beats) < 2
            ):
                raise ValueError(
                    f"Scene {scene.scene_id} ({scene.archetype}) spans {timing.duration_in_frames} frames "
                    f"(> {BEAT_STEPPING_THRESHOLD_FRAMES}) with {len(timing.beats)} beats, so it must step "
                    "across at least 2 distinct beat_ids to prevent static PPT feel."
                )

            if scene.scene_id in script_map and scene.archetype not in {"hero_hook", "outro_summary"}:
                expected_entities = {
                    ent.strip().lower()
                    for b in script_map[scene.scene_id].beats
                    for ent in b.expected_visual_entities
                    if ent.strip()
                }
                missing_entities = expected_entities - semantic_tokens
                if missing_entities:
                    raise ValueError(
                        f"Scene {scene.scene_id} ({scene.archetype}) failed pre-render Narrative Alignment check: "
                        f"missing expected_visual_entities {sorted(missing_entities)} in represented_entities/primitives."
                    )


def degrade_scene_to_safe_archetype(
    scene: SceneSpec,
    fact_store: FactStore,
    scene_timing: SceneTiming,
) -> tuple[SceneSpec, str]:
    """当单镜经过 Gate A/B 局部修复仍超限时，确定性降级为零碰撞保底版式（保留 represented_entities 语义映射）。"""
    facts = fact_store.fact_map()
    beat_ids = [b.beat_id for b in scene_timing.beats]

    if isinstance(scene, SplitMechanismSceneSpec):
        merged_entities = list(
            dict.fromkeys(
                [*scene.represented_entities, *(p.id for p in scene.diagram_slot.primitives)]
            )
        )[:20]
        safe_steps = [
            CodeFocusStep(
                beat_id=step.beat_id,
                focus_start_line=step.focus_start_line,
                focus_end_line=step.focus_end_line,
                callout=step.callout[:56],
            )
            for step in scene.focus_steps
        ]
        if len({step.beat_id for step in safe_steps}) < 2 and len(beat_ids) >= 2:
            safe_steps = [
                CodeFocusStep(
                    beat_id=bid,
                    focus_start_line=safe_steps[min(idx, len(safe_steps) - 1)].focus_start_line,
                    focus_end_line=safe_steps[min(idx, len(safe_steps) - 1)].focus_end_line,
                    callout=safe_steps[min(idx, len(safe_steps) - 1)].callout,
                )
                for idx, bid in enumerate(beat_ids[:4])
            ]
        return (
            CodeSpotlightSceneSpec(
                scene_id=scene.scene_id,
                heading=scene.heading[:40],
                primary_fact_id=scene.primary_fact_id,
                fact_ids=list(scene.fact_ids[:4]),
                represented_entities=merged_entities,
                focus_steps=safe_steps,
            ),
            "Unmounted DiagramSlot and degraded split_mechanism -> code_spotlight.",
        )

    if isinstance(scene, TopologyFlowSceneSpec):
        trimmed_nodes = [
            TopologyNode(
                id=node.id,
                label=node.label[:20],
                subtitle="",
                layer=min(idx, 3),
            )
            for idx, node in enumerate(scene.nodes[:4])
        ]
        trimmed_edges = [
            TopologyEdge(
                id=f"safe_edge_{idx}",
                from_id=trimmed_nodes[idx].id,
                to_id=trimmed_nodes[idx + 1].id,
                label="",
            )
            for idx in range(len(trimmed_nodes) - 1)
        ]
        highlights = [
            TopologyBeatHighlight(
                beat_id=bid,
                active_node_ids=[trimmed_nodes[min(idx, len(trimmed_nodes) - 1)].id],
                pulse_edge_ids=[],
                caption_note="",
            )
            for idx, bid in enumerate(beat_ids)
        ]
        merged_entities = list(
            dict.fromkeys([*scene.represented_entities, *(n.id for n in scene.nodes)])
        )[:20]
        return (
            TopologyFlowSceneSpec(
                scene_id=scene.scene_id,
                heading=scene.heading[:40],
                fact_ids=list(scene.fact_ids[:4]),
                represented_entities=merged_entities,
                nodes=trimmed_nodes,
                edges=trimmed_edges,
                beat_highlights=highlights,
            ),
            "Simplified dense topology graph to 4-node linear horizontal trunk.",
        )

    if isinstance(scene, CodeSpotlightSceneSpec):
        primary = facts[scene.primary_fact_id]
        span_start = primary.evidence.start_line
        span_end = primary.evidence.end_line
        safe_steps = [
            CodeFocusStep(
                beat_id=bid,
                focus_start_line=span_start,
                focus_end_line=min(span_end, span_start + 5),
                callout=primary.interpretation[:56],
            )
            for bid in beat_ids
        ]
        return (
            CodeSpotlightSceneSpec(
                scene_id=scene.scene_id,
                heading=scene.heading[:40],
                primary_fact_id=scene.primary_fact_id,
                fact_ids=[scene.primary_fact_id],
                represented_entities=list(scene.represented_entities),
                focus_steps=safe_steps,
            ),
            "Normalized code_spotlight callouts and line window to safe compact bounds.",
        )

    return scene, "Retained safe baseline intro/outro layout."


def _require_valid_beat(scene_id: str, beat_id: str, valid_beats: set[str]) -> None:
    if beat_id not in valid_beats:
        raise ValueError(
            f"Scene {scene_id} visual action references beat_id={beat_id!r} not in TimelineContract {sorted(valid_beats)}."
        )


def _require_code_capable_evidence(
    scene_id: str, fact_id: str, evidence_type: EvidenceType
) -> None:
    if evidence_type not in CODE_SPOTLIGHT_ALLOWED_EVIDENCE:
        raise ValueError(
            f"Scene {scene_id} cannot spotlight primary_fact_id={fact_id!r} because its evidence_type is "
            f"{evidence_type!r} (must be one of {sorted(CODE_SPOTLIGHT_ALLOWED_EVIDENCE)})."
        )


def _require_focus_within_fact(
    scene_id: str,
    step: CodeFocusStep,
    span_start: int,
    span_end: int,
) -> None:
    if step.focus_start_line < span_start or step.focus_end_line > span_end:
        raise ValueError(
            f"Scene {scene_id} beat {step.beat_id} focus lines {step.focus_start_line}..{step.focus_end_line} "
            f"fall outside verified fact evidence lines {span_start}..{span_end}."
        )
