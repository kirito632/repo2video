"""Stage workspace protocol decoupling `stages` from `orchestrator` to preserve unidirectional layering."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, TypeVar

from pydantic import BaseModel

from .envelope import ArtifactManifestEntry, StageFingerprint, StageId

TPayload = TypeVar("TPayload", bound=BaseModel)


class StageWorkspaceProtocol(Protocol):
    """stages 层与 orchestrator.RunWorkspace 之间的结构化契约协议。"""

    root: Path
    audio_dir: Path
    contact_sheets_dir: Path
    dist_dir: Path

    def save_stage_artifact(
        self,
        stage: StageId,
        payload: BaseModel,
        *,
        fingerprint: StageFingerprint,
    ) -> ArtifactManifestEntry: ...

    def try_load_cached_stage(
        self,
        stage: StageId,
        payload_type: type[TPayload],
        *,
        expected_fingerprint: StageFingerprint,
    ) -> tuple[TPayload, ArtifactManifestEntry] | None: ...
