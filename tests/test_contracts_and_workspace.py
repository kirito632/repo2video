"""单元测试：验证 M0.1 契约升级（Evidence/Interpretation 分离、采样级主时钟、双层 DiagramSlot、前置语义核验、StageFingerprint 与崩溃恢复）。"""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from repo2video.contracts import (
    DEFAULT_AUDIO_SAMPLE_RATE,
    MAX_THEORETICAL_SYNC_ERROR_MS,
    AudioSegmentMeta,
    BeatScriptItem,
    CodeFocusStep,
    CodeSpotlightSceneSpec,
    DiagramBeatAction,
    DiagramEdge,
    DiagramPrimitive,
    DiagramSlot,
    FactDraft,
    FactStore,
    GridBox,
    GridLayoutSpec,
    HeroBadge,
    HeroHookSceneSpec,
    NarrativeBeatScript,
    OutroSummarySceneSpec,
    RepoManifest,
    SceneScriptItem,
    SplitMechanismSceneSpec,
    StageFingerprint,
    StoryboardDSL,
    SummaryTakeaway,
    TopologyBeatHighlight,
    TopologyEdge,
    TopologyFlowSceneSpec,
    TopologyNode,
    TreeLayoutSpec,
    build_timeline_contract,
    compile_verified_fact,
    degrade_scene_to_safe_archetype,
)
from repo2video.infra.atomic_io import canonical_json_sha256, sha256_text
from repo2video.orchestrator import RunWorkspace
from scripts.export_schemas import export_all


def _build_fixture_fact_store(tmp_path: Path) -> FactStore:
    repo = tmp_path / "target"
    (repo / "benchmarks").mkdir(parents=True)
    code_lines = [f"line_{i} = {i}" for i in range(1, 31)]
    (repo / "kernel.py").write_bytes(("\n".join(code_lines) + "\n").encode("utf-8"))
    (repo / "README.md").write_bytes(b"# Kernel\nClaims 20M QPS in marketing copy.\n")
    (repo / "benchmarks" / "bench_qps.py").write_bytes(b"def test_throughput():\n    assert run() > 10000\n")

    commit = "a" * 40
    drafts = [
        FactDraft(
            fact_id="fact_arch",
            category="architecture",
            interpretation="Kernel schedules stages deterministically.",
            file_path="kernel.py",
            start_line=1,
            end_line=6,
        ),
        FactDraft(
            fact_id="fact_mech_job",
            category="core_mechanism",
            interpretation="Job object binds subprocess tree lifecycle.",
            file_path="kernel.py",
            start_line=8,
            end_line=16,
        ),
        FactDraft(
            fact_id="fact_atomic",
            category="reliability_safety",
            interpretation="Atomic temp-replace avoids partial JSON corruption.",
            file_path="kernel.py",
            start_line=18,
            end_line=24,
        ),
        FactDraft(
            fact_id="fact_bench",
            category="performance_eval",
            interpretation="Throughput verified by automated benchmark harness.",
            file_path="benchmarks/bench_qps.py",
            start_line=1,
            end_line=2,
        ),
        FactDraft(
            fact_id="fact_readme_claim",
            category="performance_eval",
            interpretation="Author claims 20M QPS in README.",
            proposed_evidence_type="source_code",  # 故意企图伪装成 source_code
            file_path="README.md",
            start_line=1,
            end_line=2,
        ),
    ]
    verified = [
        compile_verified_fact(repo, d, commit_sha=commit, github_repo_slug="acme/kernel")
        for d in drafts
    ]

    by_id = {f.fact_id: f for f in verified}
    # 宿主强制将 README.md 识别为 documentation 且降级状态为 author_claimed！
    assert by_id["fact_readme_claim"].evidence.evidence_type == "documentation"
    assert by_id["fact_readme_claim"].claim_status == "author_claimed"
    # 真正的基准脚本则通过验证
    assert by_id["fact_bench"].evidence.evidence_type == "benchmark"
    assert by_id["fact_bench"].claim_status == "verified"

    return FactStore(
        repo_name="kernel",
        repo_one_liner="Deterministic stage state machine compiler.",
        commit_sha=commit,
        facts=verified,
    )


def _build_fixture_script() -> NarrativeBeatScript:
    return NarrativeBeatScript(
        video_title="Inside Kernel: Zero-Hallucination Architecture",
        scenes=[
            SceneScriptItem(
                scene_id="s01",
                section="hook",
                planned_archetype="hero_hook",
                title="Why Compilers Beat Raw Prompts",
                beats=[
                    BeatScriptItem(
                        beat_id="s01_b01",
                        display_text="告别自由生成 TSX 的崩溃与幻觉",
                        spoken_text="告别自由生成前端代码的崩溃与幻觉",
                        narration_intent="Introduce core reliability thesis",
                        visual_intent="Display bold title and pain point pills",
                    )
                ],
            ),
            SceneScriptItem(
                scene_id="s02",
                section="architecture",
                planned_archetype="topology_flow",
                title="End-to-End Pipeline",
                beats=[
                    BeatScriptItem(
                        beat_id="s02_b01",
                        display_text="第一级：只读探索锁定原始字节 SHA-256 证据",
                        spoken_text="第一级，只读探索锁定原始字节哈希证据",
                        narration_intent="Explain ingestion and fact verification",
                        visual_intent="Highlight ingest and fact_store nodes",
                        expected_visual_entities=["n_ingest", "n_facts"],
                        fact_ids=["fact_arch"],
                    ),
                    BeatScriptItem(
                        beat_id="s02_b02",
                        display_text="第二级：采样级主音轨投影最近整数帧",
                        spoken_text="第二级，采样级主音轨投影最近整数帧",
                        narration_intent="Explain sample-accurate master timeline",
                        visual_intent="Pulse transition into storyboard compiler",
                        expected_visual_entities=["n_dsl"],
                        fact_ids=["fact_bench"],
                    ),
                ],
            ),
            SceneScriptItem(
                scene_id="s03",
                section="mechanism_deep_dive",
                planned_archetype="split_mechanism",
                title="Process Tree & Job Object",
                beats=[
                    BeatScriptItem(
                        beat_id="s03_b01",
                        display_text="绑定 _win_job 作业句柄管理子进程层级树",
                        spoken_text="绑定作业句柄管理子进程层级树",
                        narration_intent="Show parent-child process tree attachment",
                        visual_intent="Highlight root job object in tree diagram",
                        expected_visual_entities=["job_root"],
                        fact_ids=["fact_mech_job"],
                    ),
                    BeatScriptItem(
                        beat_id="s03_b02",
                        display_text="超时或取消时由内核同步回收孙进程",
                        spoken_text="超时或取消时由内核同步回收孙进程",
                        narration_intent="Explain kernel-guaranteed grandchild reaping",
                        visual_intent="Pulse child_node and grandchild_chromium in tree",
                        expected_visual_entities=["child_node", "grandchild_chromium"],
                        fact_ids=["fact_mech_job"],
                    ),
                ],
            ),
            SceneScriptItem(
                scene_id="s04",
                section="mechanism_deep_dive",
                planned_archetype="code_spotlight",
                title="Atomic Envelope Persistence",
                beats=[
                    BeatScriptItem(
                        beat_id="s04_b01",
                        display_text="先写同目录临时文件再执行原子替换",
                        spoken_text="先写同目录临时文件再执行原子替换",
                        narration_intent="Explain temp write before os.replace",
                        visual_intent="Spotlight lines 18-21 of kernel.py",
                        expected_visual_entities=["atomic_temp_write"],
                        fact_ids=["fact_atomic"],
                    ),
                    BeatScriptItem(
                        beat_id="s04_b02",
                        display_text="崩溃重启时扫描信封自动对齐 Manifest",
                        spoken_text="崩溃重启时扫描信封自动对齐清单",
                        narration_intent="Explain crash-consistent manifest reconciliation",
                        visual_intent="Pan spotlight to lines 22-24",
                        expected_visual_entities=["manifest_reconcile"],
                        fact_ids=["fact_atomic"],
                    ),
                ],
            ),
            SceneScriptItem(
                scene_id="s05",
                section="summary",
                planned_archetype="outro_summary",
                title="Auditable Engineering Takeaways",
                beats=[
                    BeatScriptItem(
                        beat_id="s05_b01",
                        display_text="每一处结论均可追溯至原始字节哈希与验证账本",
                        spoken_text="每一处结论均可追溯至原始字节哈希与验证账本",
                        narration_intent="Summarize verifiable guarantees",
                        visual_intent="Present verified takeaway cards",
                        fact_ids=["fact_arch", "fact_bench"],
                    )
                ],
            ),
        ],
    )


def _make_segment(beat_id: str, duration_ms: int) -> AudioSegmentMeta:
    samples = round((duration_ms * DEFAULT_AUDIO_SAMPLE_RATE) / 1000.0)
    dummy_hash = sha256_text(beat_id)
    return AudioSegmentMeta(
        beat_id=beat_id,
        provider="mock",
        model_version="mock-v1",
        voice="zh-CN-MockNeural",
        spoken_text_sha256=dummy_hash,
        audio_rel_path=f"media/audio/{beat_id}.wav",
        audio_sha256=dummy_hash,
        sample_rate=DEFAULT_AUDIO_SAMPLE_RATE,
        duration_samples=samples,
    )


def test_fact_draft_forbids_llm_supplied_snippet() -> None:
    with pytest.raises(ValidationError):
        FactDraft.model_validate(
            {
                "fact_id": "fact_fake",
                "category": "architecture",
                "interpretation": "Attempted to smuggle fake code.",
                "file_path": "kernel.py",
                "start_line": 1,
                "end_line": 5,
                "verbatim_snippet": "fake()",
            }
        )


def test_diagram_slot_supports_tree_and_grid_pre_validation() -> None:
    # 1. Grid 模式仍保留二维碰撞前置拦截
    with pytest.raises(ValidationError, match="Static grid pre-filter collision"):
        DiagramSlot(
            container=GridLayoutSpec(),
            primitives=[
                DiagramPrimitive(
                    id="node_a",
                    kind="service_node",
                    label="A",
                    grid_box=GridBox(col=1, row=1, col_span=4, row_span=3),
                ),
                DiagramPrimitive(
                    id="node_b",
                    kind="queue_track",
                    label="B",
                    grid_box=GridBox(col=4, row=2, col_span=3, row_span=2),
                ),
            ],
            beat_actions=[DiagramBeatAction(beat_id="s03_b01", target_ids=["node_a"], effect="appear")],
        )

    # 2. Tree 模式无需 grid_box，且自动拦截父子环路
    with pytest.raises(ValidationError, match="Cycle detected in TreeLayoutSpec"):
        DiagramSlot(
            container=TreeLayoutSpec(root_id="root_node"),
            primitives=[
                DiagramPrimitive(id="root_node", kind="service_node", label="Root", parent_id=None),
                DiagramPrimitive(id="child_a", kind="service_node", label="A", parent_id="child_b"),
                DiagramPrimitive(id="child_b", kind="service_node", label="B", parent_id="child_a"),
            ],
            beat_actions=[DiagramBeatAction(beat_id="s03_b01", target_ids=["root_node"], effect="appear")],
        )


def test_sample_accurate_timeline_semantic_alignment_and_fallback(tmp_path: Path) -> None:
    fact_store = _build_fixture_fact_store(tmp_path)
    script = _build_fixture_script()
    script.validate_against_fact_store(fact_store)

    # 故意选用无法被 33.333ms 整除的非整数帧音频毫秒数（如 1510ms、3713ms），验证零累积漂移与 <=16.67ms 量化误差！
    raw_ms = {
        "s01_b01": 3110,
        "s02_b01": 3510,
        "s02_b02": 3617,
        "s03_b01": 4013,
        "s03_b02": 4129,
        "s04_b01": 3411,
        "s04_b02": 3519,
        "s05_b01": 3307,
    }
    segments = {bid: _make_segment(bid, ms) for bid, ms in raw_ms.items()}
    timeline = build_timeline_contract(script, segments)

    assert timeline.max_abs_sync_error_ms <= MAX_THEORETICAL_SYNC_ERROR_MS + 0.01

    split_scene = SplitMechanismSceneSpec(
        scene_id="s03",
        heading="Windows Job Object Tree",
        primary_fact_id="fact_mech_job",
        fact_ids=["fact_mech_job"],
        represented_entities=["job_root", "child_node", "grandchild_chromium"],
        focus_steps=[
            CodeFocusStep(
                beat_id="s03_b01",
                focus_start_line=8,
                focus_end_line=12,
                callout="Attach process handle to KILL_ON_JOB_CLOSE",
            ),
            CodeFocusStep(
                beat_id="s03_b02",
                focus_start_line=13,
                focus_end_line=16,
                callout="Kernel terminates entire child/grandchild subtree",
            ),
        ],
        diagram_slot=DiagramSlot(
            container=TreeLayoutSpec(root_id="job_root"),
            primitives=[
                DiagramPrimitive(id="job_root", kind="service_node", label="Win32 Job Object"),
                DiagramPrimitive(
                    id="child_node", kind="service_node", label="Node CLI", parent_id="job_root"
                ),
                DiagramPrimitive(
                    id="grandchild_chromium",
                    kind="service_node",
                    label="Headless Chromium",
                    parent_id="child_node",
                ),
            ],
            edges=[
                DiagramEdge(id="e_1", from_id="job_root", to_id="child_node"),
                DiagramEdge(id="e_2", from_id="child_node", to_id="grandchild_chromium"),
            ],
            beat_actions=[
                DiagramBeatAction(beat_id="s03_b01", target_ids=["job_root"], effect="appear"),
                DiagramBeatAction(
                    beat_id="s03_b02",
                    target_ids=["child_node", "grandchild_chromium"],
                    effect="pulse",
                ),
            ],
        ),
    )

    storyboard = StoryboardDSL(
        scenes=[
            HeroHookSceneSpec(
                scene_id="s01",
                repo_title="kernel",
                tagline="Auditable repository-to-video compiler",
                pain_points=["Zero hallucinated snippets", "Sample-accurate sync"],
                badges=[HeroBadge(label="Sync Bound", value="<=16.7ms")],
            ),
            TopologyFlowSceneSpec(
                scene_id="s02",
                heading="Compiler Pipeline",
                fact_ids=["fact_arch", "fact_bench"],
                represented_entities=["n_ingest", "n_facts", "n_dsl"],
                nodes=[
                    TopologyNode(id="n_ingest", label="Ingest", layer=0),
                    TopologyNode(id="n_facts", label="FactStore", layer=1),
                    TopologyNode(id="n_dsl", label="Storyboard DSL", layer=2),
                ],
                edges=[
                    TopologyEdge(id="e1", from_id="n_ingest", to_id="n_facts"),
                    TopologyEdge(id="e2", from_id="n_facts", to_id="n_dsl"),
                ],
                beat_highlights=[
                    TopologyBeatHighlight(beat_id="s02_b01", active_node_ids=["n_ingest", "n_facts"]),
                    TopologyBeatHighlight(beat_id="s02_b02", active_node_ids=["n_dsl"], pulse_edge_ids=["e2"]),
                ],
            ),
            split_scene,
            CodeSpotlightSceneSpec(
                scene_id="s04",
                heading="Atomic Persistence",
                primary_fact_id="fact_atomic",
                fact_ids=["fact_atomic"],
                represented_entities=["atomic_temp_write", "manifest_reconcile"],
                focus_steps=[
                    CodeFocusStep(
                        beat_id="s04_b01",
                        focus_start_line=18,
                        focus_end_line=21,
                        callout="Write complete JSON to sibling temp file",
                    ),
                    CodeFocusStep(
                        beat_id="s04_b02",
                        focus_start_line=22,
                        focus_end_line=24,
                        callout="Atomic os.replace + manifest reconciliation",
                    ),
                ],
            ),
            OutroSummarySceneSpec(
                scene_id="s05",
                heading="Verified Architecture",
                takeaways=[
                    SummaryTakeaway(
                        beat_id="s05_b01",
                        title="Raw Byte Citations",
                        detail="Exact slice SHA-256 + evidence_type classification",
                        fact_ids=["fact_arch"],
                    ),
                    SummaryTakeaway(
                        beat_id="s05_b01",
                        title="Benchmark Backed",
                        detail="Distinguishes verified benchmarks from README claims",
                        fact_ids=["fact_bench"],
                    ),
                ],
                commit_sha=fact_store.commit_sha,
                verified_fact_count=4,
            ),
        ]
    )

    storyboard.validate_against_contracts(fact_store, timeline, script=script)

    # 1. 验证禁止把 README.md (documentation) 当作 CodeSpotlight 源码窗口展示
    doc_misuse = storyboard.model_copy(deep=True)
    s04 = doc_misuse.scenes[3]
    assert isinstance(s04, CodeSpotlightSceneSpec)
    s04.primary_fact_id = "fact_readme_claim"
    s04.fact_ids = ["fact_readme_claim"]
    with pytest.raises(ValueError, match="evidence_type is 'documentation'"):
        doc_misuse.validate_against_contracts(fact_store, timeline, script=script)

    # 2. 验证前置 Narrative Alignment 拦截漏画的 expected_visual_entities
    semantic_miss = storyboard.model_copy(deep=True)
    s04_sem = semantic_miss.scenes[3]
    assert isinstance(s04_sem, CodeSpotlightSceneSpec)
    s04_sem.represented_entities = ["atomic_temp_write"]  # 漏掉了 manifest_reconcile
    with pytest.raises(ValueError, match="failed pre-render Narrative Alignment check"):
        semantic_miss.validate_against_contracts(fact_store, timeline, script=script)

    # 3. 验证 SplitMechanism 降级为 CodeSpotlight 后依然保留 represented_entities 并通过全套校验
    degraded_scene, reason = degrade_scene_to_safe_archetype(
        split_scene, fact_store, timeline.scene_map()["s03"]
    )
    assert isinstance(degraded_scene, CodeSpotlightSceneSpec)
    assert "split_mechanism -> code_spotlight" in reason
    storyboard.scenes[2] = degraded_scene
    storyboard.validate_against_contracts(fact_store, timeline, script=script)


def test_stage_fingerprint_invalidation_and_crash_reconciliation(tmp_path: Path) -> None:
    ws = RunWorkspace(tmp_path / "runs" / "run_001", run_id="run_001", target_input="local/repo")
    ws.initialize()

    manifest_payload = RepoManifest(
        repo_name="demo",
        origin_kind="local_path",
        source_url_or_path="local/repo",
        locked_workspace_path=str(tmp_path),
        commit_sha="1234567890abcdef",
        scanned_file_count=12,
        languages_by_file_count={"Python": 12},
    )

    fp_v1 = StageFingerprint(
        stage_name="s1_ingest",
        stage_version="1.0",
        input_hashes={"target": sha256_text("local/repo")},
        config_hash=canonical_json_sha256({"max_files": 2000}),
    )
    entry = ws.save_stage_artifact("s1_ingest", manifest_payload, fingerprint=fp_v1)
    assert entry.size_bytes > 50

    # 完全一致命中缓存
    assert (
        ws.try_load_cached_stage("s1_ingest", RepoManifest, expected_fingerprint=fp_v1) is not None
    )

    # 上游输入没变，但配置哈希变了 -> 必须未命中缓存！
    fp_cfg_changed = fp_v1.model_copy(
        update={"config_hash": canonical_json_sha256({"max_files": 500})}
    )
    assert (
        ws.try_load_cached_stage("s1_ingest", RepoManifest, expected_fingerprint=fp_cfg_changed)
        is None
    )

    # 模拟崩溃断层：删除 run_state.json 与 artifact_manifest.json，仅保留磁盘上的 01_repo_manifest.json 信封
    ws.manifest_path.unlink()
    ws.state_path.unlink()

    ws_recovered = RunWorkspace(
        tmp_path / "runs" / "run_001", run_id="run_001", target_input="local/repo"
    )
    recovered_state, recovered_manifest = ws_recovered.initialize()
    assert "s1_ingest" in recovered_state.completed_stages
    assert "s1_ingest" in recovered_manifest.entries
    assert (
        ws_recovered.try_load_cached_stage("s1_ingest", RepoManifest, expected_fingerprint=fp_v1)
        is not None
    )


def test_exported_schemas_and_typescript_are_in_sync() -> None:
    assert export_all(check_only=True) == 0
