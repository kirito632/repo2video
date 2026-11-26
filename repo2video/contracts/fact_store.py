"""Stage 2 契约：严格区分客观源码证据 (`SourceEvidence`)、模型解释 (`interpretation`) 与声明状态 (`claim_status`) 的 Fact Store。"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from repo2video.infra.repo_tools import extract_verbatim_span

FactCategory = Literal[
    "pain_point",
    "architecture",
    "core_mechanism",
    "reliability_safety",
    "performance_eval",
]

EvidenceType = Literal[
    "source_code",
    "test_case",
    "benchmark",
    "documentation",
    "config",
    "external_claim",
]

ClaimStatus = Literal[
    "verified",
    "author_claimed",
    "pending_review",
    "disputed",
]


class FactDraft(BaseModel):
    """探索 Agent 提交的候选事实草稿。

    严禁包含 `verbatim_snippet` 字段（`extra='forbid'`）：真实源码字节切片与证据类型必须由宿主确定性回填。
    """

    model_config = ConfigDict(extra="forbid")

    fact_id: str = Field(pattern=r"^fact_[a-z0-9_]{2,32}$")
    category: FactCategory
    interpretation: str = Field(
        min_length=8,
        max_length=240,
        description="模型对该处源码行为或指标的工程解释（将与客观证据区分展示）。",
    )
    proposed_evidence_type: EvidenceType = "source_code"
    file_path: str = Field(min_length=1, max_length=260)
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    symbol_name: str = Field(default="", max_length=120)

    @model_validator(mode="after")
    def _validate_line_order(self) -> FactDraft:
        if self.end_line < self.start_line:
            raise ValueError(
                f"FactDraft {self.fact_id}: end_line ({self.end_line}) must be >= start_line ({self.start_line})."
            )
        if (self.end_line - self.start_line + 1) > 80:
            raise ValueError(
                f"FactDraft {self.fact_id}: line span ({self.end_line - self.start_line + 1}) exceeds 80-line maximum."
            )
        return self


class FactSubmissionBatch(BaseModel):
    """S2 探索结束时提交的整批候选事实草稿。"""

    model_config = ConfigDict(extra="forbid")

    repo_one_liner: str = Field(min_length=10, max_length=160)
    drafts: list[FactDraft] = Field(min_length=4, max_length=20)


class SourceEvidence(BaseModel):
    """可直接从锁定仓库字节验证的客观源码证据锚点。"""

    model_config = ConfigDict(extra="forbid")

    posix_path: str = Field(min_length=1)
    evidence_type: EvidenceType
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    total_lines: int = Field(ge=1)
    byte_start: int = Field(ge=0)
    byte_end: int = Field(gt=0)
    verbatim_snippet: str = Field(min_length=1)
    raw_bytes_sha256: str = Field(
        pattern=r"^[0-9a-f]{64}$",
        description="精确对应文件原始字节区间 `[byte_start:byte_end]` 的 SHA-256（不做换行转换）。",
    )
    file_blob_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    github_permalink: str | None = None

    @model_validator(mode="after")
    def _check_bounds(self) -> SourceEvidence:
        if self.end_line < self.start_line or self.end_line > self.total_lines:
            raise ValueError(
                f"Invalid SourceEvidence line bounds {self.start_line}..{self.end_line} (total {self.total_lines})."
            )
        if self.byte_end <= self.byte_start:
            raise ValueError("byte_end must be > byte_start.")
        return self


class VerifiedFact(BaseModel):
    """分离客观源码证据 (`evidence`)、技术解释 (`interpretation`) 与置信状态 (`claim_status`) 的事实条目。"""

    model_config = ConfigDict(extra="forbid")

    fact_id: str = Field(pattern=r"^fact_[a-z0-9_]{2,32}$")
    category: FactCategory
    symbol_name: str = Field(default="", max_length=120)
    evidence: SourceEvidence
    interpretation: str = Field(min_length=8, max_length=240)
    claim_status: ClaimStatus


class FactStore(BaseModel):
    """全片唯一合法的技术事实与源码证据仓库。"""

    model_config = ConfigDict(extra="forbid")

    repo_name: str = Field(min_length=1)
    repo_one_liner: str = Field(min_length=10, max_length=160)
    commit_sha: str = Field(min_length=7, max_length=64)
    facts: list[VerifiedFact] = Field(min_length=4, max_length=25)

    @model_validator(mode="after")
    def _ensure_unique_fact_ids(self) -> FactStore:
        seen: set[str] = set()
        for item in self.facts:
            if item.fact_id in seen:
                raise ValueError(f"Duplicate fact_id in FactStore: {item.fact_id!r}")
            seen.add(item.fact_id)
        return self

    def fact_map(self) -> dict[str, VerifiedFact]:
        return {item.fact_id: item for item in self.facts}


def compile_verified_fact(
    repo_root: str | Path,
    draft: FactDraft,
    *,
    commit_sha: str,
    github_repo_slug: str | None = None,
) -> VerifiedFact:
    """宿主确定性编译器：
    1. 读取目标仓真实字节切片并计算原始字节 SHA-256；
    2. 按路径规则强校验 `evidence_type`（例如 `.md` 绝不允许伪装成 `source_code`）；
    3. 自动核定 `claim_status`：来自文档或无基准测试支撑的性能宣称自动降级标记为 `author_claimed`。
    """
    span = extract_verbatim_span(
        repo_root,
        draft.file_path,
        draft.start_line,
        draft.end_line,
        max_span_lines=80,
    )

    if span.inferred_evidence_type == "documentation":
        resolved_type: EvidenceType = (
            "external_claim" if draft.proposed_evidence_type == "external_claim" else "documentation"
        )
    elif draft.proposed_evidence_type == "external_claim":
        resolved_type = "external_claim"
    else:
        resolved_type = span.inferred_evidence_type

    if resolved_type in {"documentation", "external_claim"} or (
        draft.category == "performance_eval" and resolved_type not in {"benchmark", "test_case"}
    ):
        status: ClaimStatus = "author_claimed"
    else:
        status = "verified"

    permalink: str | None = None
    if github_repo_slug and len(commit_sha) == 40:
        permalink = (
            f"https://github.com/{github_repo_slug}/blob/{commit_sha}/"
            f"{span.posix_path}#L{span.start_line}-L{span.end_line}"
        )

    return VerifiedFact(
        fact_id=draft.fact_id,
        category=draft.category,
        symbol_name=draft.symbol_name,
        evidence=SourceEvidence(
            posix_path=span.posix_path,
            evidence_type=resolved_type,
            start_line=span.start_line,
            end_line=span.end_line,
            total_lines=span.total_lines,
            byte_start=span.byte_start,
            byte_end=span.byte_end,
            verbatim_snippet=span.verbatim_snippet,
            raw_bytes_sha256=span.raw_bytes_sha256,
            file_blob_sha256=span.file_blob_sha256,
            github_permalink=permalink,
        ),
        interpretation=draft.interpretation,
        claim_status=status,
    )
