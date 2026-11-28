"""Tests for scripts/publish_showroom_demo.py static multi-repo Showroom packaging."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.publish_showroom_demo import (
    RunPublishSpec,
    collect_referenced_contact_sheets,
    main,
    publish_showroom_demos,
)


def _write_fake_run(
    run_dir: Path,
    *,
    run_id: str,
    repo_name: str,
    referenced_sheets: list[str],
    orphan_sheets: list[str],
) -> None:
    (run_dir / "artifacts").mkdir(parents=True, exist_ok=True)
    (run_dir / "dist").mkdir(parents=True, exist_ok=True)
    (run_dir / "media" / "contact_sheets").mkdir(parents=True, exist_ok=True)

    ledger = {
        "all_passed_or_degraded": True,
        "total_gate_a_runs": len(referenced_sheets),
        "total_gate_b_runs": 0,
        "degraded_scene_ids": [],
        "quality_summary": {
            "verified_fact_count": 4,
            "author_claimed_fact_count": 0,
            "fact_citation_coverage_ratio": 1.0,
            "max_audio_sync_error_ms": 5.0,
            "gate_a_first_pass_rate": 1.0,
            "mean_visual_quality_score": None,
            "degraded_scene_count": 0,
            "deterministic_entity_coverage_ratio": 1.0,
            "mean_narrative_alignment_score": None,
        },
        "scenes": [
            {
                "scene_id": f"s0{idx + 1}",
                "initial_archetype": "TitleHookScene",
                "final_archetype": "TitleHookScene",
                "degraded": False,
                "degrade_reason": "",
                "attempts": [
                    {
                        "attempt_index": 0,
                        "gate": "gate_a",
                        "passed": True,
                        "contact_sheet_rel_path": rel_path,
                    }
                ],
            }
            for idx, rel_path in enumerate(referenced_sheets)
        ],
    }
    (run_dir / "artifacts" / "06_gate_ledger.json").write_text(
        json.dumps(ledger),
        encoding="utf-8",
    )

    bundle = {
        "bundle_version": "1.0",
        "run_id": run_id,
        "repo_manifest": {
            "repo_name": repo_name,
            "commit_sha": "a" * 40,
        },
        "fact_store": {
            "repo_one_liner": f"{repo_name} summary",
        },
        "gate_ledger": ledger,
    }
    (run_dir / "dist" / "render_bundle.json").write_text(
        json.dumps(bundle),
        encoding="utf-8",
    )
    (run_dir / "dist" / "video.mp4").write_bytes(b"fake-mp4-bytes")

    for rel_path in [*referenced_sheets, *orphan_sheets]:
        name = Path(rel_path).name
        (run_dir / "media" / "contact_sheets" / name).write_bytes(b"png:" + name.encode("ascii"))


def test_collect_referenced_contact_sheets_deduplicates_and_preserves_order() -> None:
    ledger = {
        "scenes": [
            {
                "scene_id": "s01",
                "attempts": [
                    {"contact_sheet_rel_path": "media/contact_sheets/s01_attempt_0.png"},
                    {"contact_sheet_rel_path": "./media\\contact_sheets\\s01_attempt_0.png"},
                    {"contact_sheet_rel_path": None},
                ],
            },
            {
                "scene_id": "s02",
                "attempts": [
                    {"contact_sheet_rel_path": "media/contact_sheets/s02_attempt_1.png"},
                ],
            },
        ]
    }
    assert collect_referenced_contact_sheets(ledger) == [
        "media/contact_sheets/s01_attempt_0.png",
        "media/contact_sheets/s02_attempt_1.png",
    ]


def test_publish_showroom_demos_prunes_unreferenced_contact_sheets(tmp_path: Path) -> None:
    showroom_dist = tmp_path / "showroom_dist"
    showroom_dist.mkdir()
    (showroom_dist / "index.html").write_text("<html>showroom</html>", encoding="utf-8")

    run_py = tmp_path / "runs" / "dm_run"
    _write_fake_run(
        run_py,
        run_id="dm_run",
        repo_name="DM-Code-Agent",
        referenced_sheets=["media/contact_sheets/s01_attempt_0.png"],
        orphan_sheets=[
            "media/contact_sheets/s01_attempt_999_stale.png",
            "media/contact_sheets/s99_unused.png",
        ],
    )

    run_c = tmp_path / "runs" / "esp32_run"
    _write_fake_run(
        run_c,
        run_id="esp32_run",
        repo_name="esp32-s3-edge-gateway",
        referenced_sheets=["media/contact_sheets/s01_attempt_1.png"],
        orphan_sheets=["media/contact_sheets/s01_attempt_0_discarded.png"],
    )

    out_dir = tmp_path / "published"
    result = publish_showroom_demos(
        [
            RunPublishSpec(run_dir=run_py, slug="dm-code-agent", language="Python"),
            RunPublishSpec(run_dir=run_c, slug="esp32-gateway", language="C"),
        ],
        out_dir,
        showroom_dist_dir=showroom_dist,
        default_slug="esp32-gateway",
    )

    manifest = json.loads((out_dir / "demos_manifest.json").read_text(encoding="utf-8"))
    assert manifest["default_slug"] == "esp32-gateway"
    assert [d["slug"] for d in manifest["demos"]] == ["dm-code-agent", "esp32-gateway"]
    assert manifest["demos"][0]["base_path"] == "./demos/dm-code-agent"

    dm_sheets = sorted(p.name for p in (out_dir / "demos" / "dm-code-agent" / "contact_sheets").glob("*.png"))
    esp_sheets = sorted(p.name for p in (out_dir / "demos" / "esp32-gateway" / "contact_sheets").glob("*.png"))
    assert dm_sheets == ["s01_attempt_0.png"]
    assert esp_sheets == ["s01_attempt_1.png"]
    assert result["stats"] == {
        "copied_contact_sheets": 2,
        "missing_contact_sheets": 0,
        "skipped_contact_sheets": 3,
    }


def test_publish_showroom_demo_cli_parses_slug_mapping(tmp_path: Path) -> None:
    showroom_dist = tmp_path / "showroom_dist"
    showroom_dist.mkdir()
    (showroom_dist / "index.html").write_text("<html>showroom</html>", encoding="utf-8")

    runs_dir = tmp_path / "runs"
    _write_fake_run(
        runs_dir / "run_alpha",
        run_id="run_alpha",
        repo_name="AlphaRepo",
        referenced_sheets=["media/contact_sheets/s01_attempt_0.png"],
        orphan_sheets=[],
    )

    out_dir = tmp_path / "out_site"
    rc = main(
        [
            "--runs-dir",
            str(runs_dir),
            "--run",
            "alpha=run_alpha",
            "--output-dir",
            str(out_dir),
            "--showroom-dist",
            str(showroom_dist),
        ]
    )
    assert rc == 0
    manifest = json.loads((out_dir / "demos_manifest.json").read_text(encoding="utf-8"))
    assert manifest["demos"][0]["slug"] == "alpha"
    assert (out_dir / "demos" / "alpha" / "render_bundle.json").is_file()
    assert (out_dir / "demos" / "alpha" / "video.mp4").is_file()
