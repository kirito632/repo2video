"""AST 单向分层架构门禁测试：确保 `infra -> contracts -> tts -> stages -> orchestrator -> evals -> cli` 零反向依赖。"""

from __future__ import annotations

import ast
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent.parent / "repo2video"

LAYER_RANKS: dict[str, int] = {
    "infra": 0,
    "contracts": 1,
    "tts": 2,
    "stages": 3,
    "orchestrator": 4,
    "evals": 5,
    "cli": 6,
}


def _resolve_target_layer(current_parts: tuple[str, ...], module: str | None, level: int) -> str | None:
    if level == 0:
        if not module or not module.startswith("repo2video."):
            return None
        segs = module.split(".")
        return segs[1] if len(segs) >= 2 else None

    anchor = list(current_parts[:-level])
    if module:
        anchor.extend(module.split("."))
    if len(anchor) >= 2 and anchor[0] == "repo2video":
        return anchor[1]
    return None


def test_strict_unidirectional_layering() -> None:
    violations: list[str] = []

    for py_file in sorted(PACKAGE_ROOT.rglob("*.py")):
        rel_parts = ("repo2video", *py_file.relative_to(PACKAGE_ROOT).parts)
        if len(rel_parts) < 3:
            continue
        source_layer = rel_parts[1]
        if source_layer not in LAYER_RANKS:
            continue

        source_rank = LAYER_RANKS[source_layer]
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    target_layer = _resolve_target_layer(rel_parts, alias.name, 0)
                    if target_layer in LAYER_RANKS and LAYER_RANKS[target_layer] > source_rank:
                        violations.append(
                            f"{py_file.relative_to(PACKAGE_ROOT.parent).as_posix()}:{node.lineno} "
                            f"layer {source_layer!r} imports higher layer {target_layer!r} ({alias.name})"
                        )
            elif isinstance(node, ast.ImportFrom):
                target_layer = _resolve_target_layer(rel_parts, node.module, node.level)
                if target_layer in LAYER_RANKS and LAYER_RANKS[target_layer] > source_rank:
                    violations.append(
                        f"{py_file.relative_to(PACKAGE_ROOT.parent).as_posix()}:{node.lineno} "
                        f"layer {source_layer!r} imports higher layer {target_layer!r}"
                    )

    assert not violations, "Unidirectional layering violations detected:\n" + "\n".join(violations)
