"""Stage 3 契约：带读写分离与语义对齐意图锚点 (`narration_intent` / `visual_intent` / `expected_visual_entities`) 的叙事脚本。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .fact_store import FactStore

NarrativeSection = Literal["hook", "architecture", "mechanism_deep_dive", "summary"]

# MVP 第一版聚焦 4 个 P0 重型核心模板 + 1 个轻量组合收尾卡（TerminalBench 延后至 3 条真实视频验证后再独立抽象）
SceneArchetypeId = Literal[
    "hero_hook",
    "topology_flow",
    "code_spotlight",
    "split_mechanism",
    "outro_summary",
]

EVIDENCE_REQUIRED_ARCHETYPES: frozenset[SceneArchetypeId] = frozenset(
    {"topology_flow", "code_spotlight", "split_mechanism"}
)


class BeatScriptItem(BaseModel):
    """句子级时间轴与语义对齐最小单元（Beat）。"""

    model_config = ConfigDict(extra="forbid")

    beat_id: str = Field(pattern=r"^s\d{2}_b\d{2}$")
    display_text: str = Field(
        min_length=4,
        max_length=96,
        description="屏幕同步字幕文本（保留精确代码标识符）。",
    )
    spoken_text: str = Field(
        min_length=4,
        max_length=160,
        description="供 TTS 合成的自然口播转写文本。",
    )
    narration_intent: str = Field(
        min_length=4,
        max_length=140,
        description="本句旁白要讲清的技术意图（如 'Explain WAL group commit batching'）。",
    )
    visual_intent: str = Field(
        min_length=4,
        max_length=140,
        description="本句画面必须呈现的视觉对应动作（如 'Show multiple write requests merging into one flush'）。",
    )
    expected_visual_entities: list[str] = Field(
        default_factory=list,
        max_length=5,
        description="画面与 DSL 必须显式覆盖的核心概念实体标识列表（供前置静态语义核验与 Gate B 审查）。",
    )
    fact_ids: list[str] = Field(default_factory=list)
    emphasis_tokens: list[str] = Field(default_factory=list, max_length=4)


class SceneScriptItem(BaseModel):
    """单个分镜的叙事节拍规划。"""

    model_config = ConfigDict(extra="forbid")

    scene_id: str = Field(pattern=r"^s\d{2}$")
    section: NarrativeSection
    planned_archetype: SceneArchetypeId
    title: str = Field(min_length=2, max_length=56)
    beats: list[BeatScriptItem] = Field(min_length=1, max_length=5)

    @model_validator(mode="after")
    def _validate_scene_beats_and_evidence(self) -> SceneScriptItem:
        expected_prefix = f"{self.scene_id}_b"
        collected_facts: set[str] = set()
        for beat in self.beats:
            if not beat.beat_id.startswith(expected_prefix):
                raise ValueError(
                    f"Beat {beat.beat_id!r} must start with scene prefix {expected_prefix!r}."
                )
            collected_facts.update(beat.fact_ids)
            if self.planned_archetype in EVIDENCE_REQUIRED_ARCHETYPES and not beat.expected_visual_entities:
                raise ValueError(
                    f"Technical beat {beat.beat_id!r} in {self.planned_archetype} must specify at least 1 expected_visual_entity."
                )

        if self.planned_archetype in EVIDENCE_REQUIRED_ARCHETYPES and not collected_facts:
            raise ValueError(
                f"Technical scene {self.scene_id!r} ({self.planned_archetype}) must bind at least one fact_id."
            )
        return self


class NarrativeBeatScript(BaseModel):
    """MVP 默认 5–7 个场景（60–90 秒）的完整叙事节拍脚本。"""

    model_config = ConfigDict(extra="forbid")

    video_title: str = Field(min_length=4, max_length=80)
    scenes: list[SceneScriptItem] = Field(min_length=5, max_length=7)

    @model_validator(mode="after")
    def _validate_unique_ids_and_structure(self) -> NarrativeBeatScript:
        scene_ids: set[str] = set()
        beat_ids: set[str] = set()
        for scene in self.scenes:
            if scene.scene_id in scene_ids:
                raise ValueError(f"Duplicate scene_id: {scene.scene_id!r}")
            scene_ids.add(scene.scene_id)
            for beat in scene.beats:
                if beat.beat_id in beat_ids:
                    raise ValueError(f"Duplicate beat_id: {beat.beat_id!r}")
                beat_ids.add(beat.beat_id)

        sections = {s.section for s in self.scenes}
        required_sections: set[NarrativeSection] = {
            "hook",
            "architecture",
            "mechanism_deep_dive",
            "summary",
        }
        missing = required_sections - sections
        if missing:
            raise ValueError(f"NarrativeBeatScript is missing required sections: {sorted(missing)}")
        return self

    def validate_against_fact_store(self, fact_store: FactStore) -> None:
        """阻断任何引用了不存在 fact_id 的幻觉脚本。"""
        known = fact_store.fact_map()
        for scene in self.scenes:
            for beat in scene.beats:
                for fid in beat.fact_ids:
                    if fid not in known:
                        raise ValueError(
                            f"Beat {beat.beat_id} references unknown fact_id {fid!r} not in FactStore."
                        )
