"""Stage 1 契约：锁定的目标仓库元信息清单 (`01_repo_manifest.json`)。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SourceOriginKind = Literal["local_path", "github_url"]


class RepoManifest(BaseModel):
    """输入仓库经过克隆/快照与静态扫描后的不可变基础清单。"""

    model_config = ConfigDict(extra="forbid")

    repo_name: str = Field(min_length=1, max_length=120)
    origin_kind: SourceOriginKind
    source_url_or_path: str = Field(min_length=1)
    locked_workspace_path: str = Field(min_length=1)
    commit_sha: str = Field(
        min_length=7,
        max_length=64,
        description="Git commit SHA（本地未初始化 git 仓则为确定性目录树内容指纹）。",
    )
    github_repo_slug: str | None = Field(
        default=None,
        pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$",
        description="若来自 GitHub，记录 `owner/repo` 以便生成精确到行号的 Permalink。",
    )
    scanned_file_count: int = Field(ge=1)
    languages_by_file_count: dict[str, int] = Field(default_factory=dict)
    top_directories: dict[str, int] = Field(default_factory=dict)
    entry_candidates: list[str] = Field(default_factory=list)
