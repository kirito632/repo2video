"""Package one or more completed runs into a slim multi-repo static Showroom bundle."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_SLUG_SANITIZE_RE = re.compile(r"[^a-z0-9-]+")


@dataclass(frozen=True, slots=True)
class RunPublishSpec:
    """Target run workspace specification for static multi-repo Showroom export."""

    run_dir: Path
    slug: str | None = None
    label: str | None = None
    language: str | None = None


def sanitize_slug(raw: str) -> str:
    """Normalizes a demo identifier into a URL-safe lowercase slug."""
    cleaned = _SLUG_SANITIZE_RE.sub("-", raw.strip().lower()).strip("-")
    if not cleaned:
        raise ValueError(f"Invalid demo slug derived from {raw!r}")
    return cleaned


def normalize_contact_sheet_rel_path(raw_path: str) -> str:
    """Normalizes a contact sheet relative path and blocks traversal outside the run."""
    normalized = raw_path.replace("\\", "/").strip()
    while normalized.startswith("./"):
        normalized = normalized[2:]
    if not normalized or normalized.startswith("/") or ".." in Path(normalized).parts:
        raise ValueError(f"Unsafe contact sheet relative path: {raw_path!r}")
    return normalized


def collect_referenced_contact_sheets(ledger_data: dict[str, Any]) -> list[str]:
    """Collects unique contact_sheet_rel_path values actually referenced by 06_gate_ledger.json."""
    seen: set[str] = set()
    ordered: list[str] = []
    for scene in ledger_data.get("scenes") or []:
        if not isinstance(scene, dict):
            continue
        for attempt in scene.get("attempts") or []:
            if not isinstance(attempt, dict):
                continue
            raw_path = attempt.get("contact_sheet_rel_path")
            if not isinstance(raw_path, str) or not raw_path.strip():
                continue
            normalized = normalize_contact_sheet_rel_path(raw_path)
            if normalized not in seen:
                seen.add(normalized)
                ordered.append(normalized)
    return ordered


def _resolve_contact_sheet_source(run_dir: Path, rel_path: str) -> Path | None:
    run_root = run_dir.resolve()
    candidates = [
        run_dir / rel_path,
        run_dir / "media" / "contact_sheets" / Path(rel_path).name,
        run_dir / "dist" / "showroom" / "contact_sheets" / Path(rel_path).name,
    ]
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved.is_file() and resolved.is_relative_to(run_root):
            return resolved
    return None


def _find_first_existing(paths: Sequence[Path], *, label: str) -> Path:
    for path in paths:
        if path.is_file():
            return path
    searched = ", ".join(str(p) for p in paths)
    raise FileNotFoundError(f"Missing required {label}; searched: {searched}")


def publish_single_demo(
    run_dir: Path,
    demo_out_dir: Path,
    *,
    slug: str | None = None,
    label: str | None = None,
    language: str | None = None,
) -> tuple[dict[str, Any], dict[str, int]]:
    """Exports one run's bundle, video, and referenced-only contact sheets into demo_out_dir."""
    bundle_src = _find_first_existing(
        [
            run_dir / "dist" / "render_bundle.json",
            run_dir / "dist" / "showroom" / "render_bundle.json",
            run_dir / "artifacts" / "07_render_bundle.json",
        ],
        label="render_bundle.json",
    )
    video_src = _find_first_existing(
        [
            run_dir / "dist" / "video.mp4",
            run_dir / "dist" / "showroom" / "video.mp4",
        ],
        label="video.mp4",
    )

    bundle_data = json.loads(bundle_src.read_text(encoding="utf-8"))
    ledger_path = run_dir / "artifacts" / "06_gate_ledger.json"
    if ledger_path.is_file():
        ledger_data = json.loads(ledger_path.read_text(encoding="utf-8"))
    else:
        ledger_data = bundle_data.get("gate_ledger") or {}

    repo_manifest = bundle_data.get("repo_manifest") or {}
    fact_store = bundle_data.get("fact_store") or {}
    run_id = str(bundle_data.get("run_id") or run_dir.name)
    repo_name = str(repo_manifest.get("repo_name") or run_dir.name)
    resolved_slug = sanitize_slug(slug or run_id)
    resolved_label = label or (f"{repo_name} ({language})" if language else repo_name)

    demo_out_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(bundle_src, demo_out_dir / "render_bundle.json")
    shutil.copy2(video_src, demo_out_dir / "video.mp4")

    referenced_rel_paths = collect_referenced_contact_sheets(ledger_data)
    target_sheets_dir = demo_out_dir / "contact_sheets"
    copied_names: set[str] = set()
    missing_count = 0

    for rel_path in referenced_rel_paths:
        src_png = _resolve_contact_sheet_source(run_dir, rel_path)
        if src_png is None:
            missing_count += 1
            continue
        target_sheets_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_png, target_sheets_dir / src_png.name)
        copied_names.add(src_png.name)

    media_sheets_dir = run_dir / "media" / "contact_sheets"
    total_media_pngs = len(list(media_sheets_dir.glob("*.png"))) if media_sheets_dir.is_dir() else 0
    skipped_count = max(0, total_media_pngs - len(copied_names))

    entry: dict[str, Any] = {
        "slug": resolved_slug,
        "label": resolved_label,
        "run_id": run_id,
        "repo_name": repo_name,
        "base_path": f"./demos/{resolved_slug}",
        "one_liner": str(fact_store.get("repo_one_liner") or ""),
        "commit_sha": str(repo_manifest.get("commit_sha") or ""),
    }
    if language:
        entry["language"] = language

    stats = {
        "copied_contact_sheets": len(copied_names),
        "missing_contact_sheets": missing_count,
        "skipped_contact_sheets": skipped_count,
    }
    return entry, stats


def publish_showroom_demos(
    run_specs: Sequence[RunPublishSpec],
    output_dir: Path,
    *,
    showroom_dist_dir: Path,
    default_slug: str | None = None,
) -> dict[str, Any]:
    """Builds a self-contained multi-repo static Showroom site in output_dir."""
    if not run_specs:
        raise ValueError("At least one run specification is required.")
    if not (showroom_dist_dir / "index.html").is_file():
        raise FileNotFoundError(
            f"Built showroom-web dist not found at {showroom_dist_dir}; "
            "run `npm --prefix packages/showroom-web run build` first."
        )

    if output_dir.exists():
        shutil.rmtree(output_dir)
    shutil.copytree(showroom_dist_dir, output_dir)

    demos_root = output_dir / "demos"
    demos_root.mkdir(parents=True, exist_ok=True)

    seen_slugs: set[str] = set()
    entries: list[dict[str, Any]] = []
    totals = {"copied_contact_sheets": 0, "missing_contact_sheets": 0, "skipped_contact_sheets": 0}

    for spec in run_specs:
        provisional_slug = sanitize_slug(spec.slug or spec.run_dir.name)
        if provisional_slug in seen_slugs:
            raise ValueError(f"Duplicate demo slug: {provisional_slug}")
        entry, stats = publish_single_demo(
            spec.run_dir,
            demos_root / provisional_slug,
            slug=provisional_slug,
            label=spec.label,
            language=spec.language,
        )
        seen_slugs.add(entry["slug"])
        entries.append(entry)
        for key in totals:
            totals[key] += stats[key]

    resolved_default = entries[0]["slug"]
    if default_slug:
        normalized_default = sanitize_slug(default_slug)
        if normalized_default not in seen_slugs:
            raise ValueError(
                f"--default-demo {normalized_default!r} not found in published slugs: {sorted(seen_slugs)}"
            )
        resolved_default = normalized_default

    manifest = {
        "version": "1.0",
        "default_slug": resolved_default,
        "demos": entries,
    }
    (output_dir / "demos_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {"manifest": manifest, "stats": totals}


def _parse_run_arg(raw: str, runs_dir: Path) -> RunPublishSpec:
    """Parses `[slug=]run_id_or_path` into a RunPublishSpec."""
    slug: str | None = None
    target = raw
    if "=" in raw:
        slug_part, target = raw.split("=", 1)
        slug = sanitize_slug(slug_part)
    candidate = Path(target)
    run_dir = candidate if candidate.is_dir() else (runs_dir / target)
    if not run_dir.is_dir():
        raise FileNotFoundError(f"Run directory not found: {run_dir}")
    return RunPublishSpec(run_dir=run_dir, slug=slug)


def build_parser() -> argparse.ArgumentParser:
    """Builds the CLI parser for multi-repo static Showroom packaging."""
    parser = argparse.ArgumentParser(
        prog="publish_showroom_demo",
        description="Package completed repo2video runs into a multi-repo static Showroom.",
    )
    parser.add_argument(
        "--runs-dir",
        type=Path,
        default=Path("runs"),
        help="Base runs directory when --run passes a run_id instead of a full path.",
    )
    parser.add_argument(
        "--run",
        dest="runs",
        action="append",
        required=True,
        help="Run workspace to include (`<run_id>` or `<slug>=<run_id_or_path>`). Repeatable.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        required=True,
        help="Destination directory for the packaged static Showroom site.",
    )
    parser.add_argument(
        "--default-demo",
        default=None,
        help="Optional default demo slug written to demos_manifest.json.",
    )
    parser.add_argument(
        "--showroom-dist",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "packages" / "showroom-web" / "dist",
        help="Path to built packages/showroom-web/dist.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    parser = build_parser()
    args = parser.parse_args(argv)
    specs = [_parse_run_arg(item, args.runs_dir) for item in args.runs]
    result = publish_showroom_demos(
        specs,
        args.output_dir,
        showroom_dist_dir=args.showroom_dist,
        default_slug=args.default_demo,
    )
    print(
        json.dumps(
            {
                "output_dir": str(args.output_dir),
                "demo_count": len(result["manifest"]["demos"]),
                "default_slug": result["manifest"]["default_slug"],
                "stats": result["stats"],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
