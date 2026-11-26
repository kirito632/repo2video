"""Stage 7 契约：交付给 Remotion 渲染引擎与静态可审计展厅的统一数据包 (`render_bundle.json`)。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from .fact_store import FactStore
from .repo_manifest import RepoManifest
from .storyboard_dsl import StoryboardDSL
from .timeline import TimelineContract
from .verification import GateVerificationLedger


class RenderBundle(BaseModel):
    """Python 编译器向 TypeScript 渲染层与静态审计展厅交付的单一权威契约包。"""

    model_config = ConfigDict(extra="forbid")

    bundle_version: Literal["1.0"] = "1.0"
    run_id: str
    repo_manifest: RepoManifest
    fact_store: FactStore
    timeline: TimelineContract
    storyboard: StoryboardDSL
    gate_ledger: GateVerificationLedger
