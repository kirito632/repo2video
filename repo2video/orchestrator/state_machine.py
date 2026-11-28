"""7 阶段可恢复状态机调度器（支持 `--until-stage`、`--from-stage` 失效重算与优雅取消收尾）。"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from repo2video.contracts import (
    STAGE_ORDER,
    FactStore,
    GateVerificationLedger,
    NarrativeBeatScript,
    RenderBundle,
    RepoManifest,
    StageId,
    StoryboardDSL,
    TimelineContract,
)
from repo2video.infra.atomic_io import atomic_write_json
from repo2video.infra.cancellation import (
    CancellationToken,
    GracefulInterruptHandler,
    reset_current_token,
    set_current_token,
)
from repo2video.infra.llm import LLMClientProtocol
from repo2video.infra.tracing import TraceWriter
from repo2video.orchestrator.run_workspace import RunWorkspace
from repo2video.stages.s1_ingest import run_s1_ingest
from repo2video.stages.s2_explore_facts import S2Mode, run_s2_explore_facts
from repo2video.stages.s3_plan_script import run_s3_plan_script
from repo2video.stages.s4_synth_timeline import run_s4_synth_timeline
from repo2video.stages.s5_compile_dsl import run_s5_compile_dsl
from repo2video.stages.s6_verify_repair import (
    GateARunnerProtocol,
    RemotionPlaywrightGateARunner,
    run_s6_verify_repair,
)
from repo2video.stages.s7_render_bundle import (
    RemotionMP4Renderer,
    VideoRendererProtocol,
    run_s7_render_bundle,
)
from repo2video.tts import TTSProvider


@dataclass(frozen=True)
class PipelineExecutionResult:
    """单次状态机运行汇总结果。"""

    run_id: str
    status: str
    completed_until: StageId
    manifest: RepoManifest | None = None
    fact_store: FactStore | None = None
    beat_script: NarrativeBeatScript | None = None
    timeline: TimelineContract | None = None
    storyboard: StoryboardDSL | None = None
    gate_ledger: GateVerificationLedger | None = None
    render_bundle: RenderBundle | None = None
    video_path: Path | None = None
    showroom_dir: Path | None = None
    duration_seconds: float = 0.0


class OrchestratorStateMachine:
    """驱动 S1->S7 阶段推进、StageFingerprint 缓存复用、断点恢复与优雅中断。"""

    def __init__(
        self,
        workspace: RunWorkspace,
        *,
        llm: LLMClientProtocol,
        tts_provider: TTSProvider,
        gate_a_runner: GateARunnerProtocol | None = None,
        video_renderer: VideoRendererProtocol | None = None,
        showroom_dist_dir: Path | None = None,
    ) -> None:
        self.workspace = workspace
        self.llm = llm
        self.tts_provider = tts_provider
        self.gate_a_runner = gate_a_runner or RemotionPlaywrightGateARunner()
        self.video_renderer = video_renderer or RemotionMP4Renderer()
        self.showroom_dist_dir = showroom_dist_dir

    def run(
        self,
        target_input: str,
        *,
        until_stage: StageId = "s7_render_bundle",
        from_stage: StageId | None = None,
        max_explore_steps: int = 25,
        skip_gate_b: bool = False,
        language: Literal["zh", "en"] = "zh",
        s2_compaction: bool = True,
        s2_mode: S2Mode = "auto",
        install_signal_handlers: bool = True,
    ) -> PipelineExecutionResult:
        state, _ = self.workspace.initialize()
        if from_stage is not None:
            self.workspace.invalidate_from_stage(from_stage)
            state, _ = self.workspace.initialize()

        target_rank = STAGE_ORDER.index(until_stage)
        token = CancellationToken()
        token_handle = set_current_token(token)
        sig_handler = GracefulInterruptHandler() if install_signal_handlers else None
        if sig_handler is not None:
            sig_handler.install()
        started = time.monotonic()

        manifest: RepoManifest | None = None
        fact_store: FactStore | None = None
        script: NarrativeBeatScript | None = None
        timeline: TimelineContract | None = None
        storyboard: StoryboardDSL | None = None
        gate_ledger: GateVerificationLedger | None = None
        render_bundle: RenderBundle | None = None
        video_path: Path | None = None
        showroom_dir: Path | None = None
        verified_dsl_sha = ""
        last_completed: StageId = "s1_ingest"

        try:
            with TraceWriter(self.workspace.trace_path, run_id=self.workspace.run_id) as trace:
                trace.start_run(
                    target_input,
                    metadata={
                        "until_stage": until_stage,
                        "from_stage": from_stage,
                        "language": language,
                        "s2_compaction": s2_compaction,
                        "s2_mode": s2_mode,
                    },
                )
                try:
                    if target_rank >= STAGE_ORDER.index("s1_ingest"):
                        manifest, manifest_sha = run_s1_ingest(
                            target_input, self.workspace, trace=trace
                        )
                        last_completed = "s1_ingest"

                    if target_rank >= STAGE_ORDER.index("s2_explore_facts"):
                        assert manifest is not None
                        fact_store, fact_sha = run_s2_explore_facts(
                            manifest,
                            manifest_sha,
                            self.workspace,
                            self.llm,
                            trace=trace,
                            max_steps=max_explore_steps,
                            enable_compaction=s2_compaction,
                            s2_mode=s2_mode,
                        )
                        last_completed = "s2_explore_facts"

                    if target_rank >= STAGE_ORDER.index("s3_plan_script"):
                        assert fact_store is not None
                        script, script_sha = run_s3_plan_script(
                            fact_store,
                            fact_sha,
                            self.workspace,
                            self.llm,
                            trace=trace,
                            language=language,
                        )
                        last_completed = "s3_plan_script"

                    if target_rank >= STAGE_ORDER.index("s4_synth_timeline"):
                        assert script is not None
                        timeline, timeline_sha = run_s4_synth_timeline(
                            script,
                            script_sha,
                            self.workspace,
                            self.tts_provider,
                            trace=trace,
                        )
                        last_completed = "s4_synth_timeline"

                    if target_rank >= STAGE_ORDER.index("s5_compile_dsl"):
                        assert fact_store is not None
                        assert script is not None
                        assert timeline is not None
                        storyboard, storyboard_sha = run_s5_compile_dsl(
                            fact_store,
                            fact_sha,
                            script,
                            script_sha,
                            timeline,
                            timeline_sha,
                            self.workspace,
                            self.llm,
                            trace=trace,
                            language=language,
                        )
                        last_completed = "s5_compile_dsl"

                    if target_rank >= STAGE_ORDER.index("s6_verify_repair"):
                        assert manifest is not None
                        assert fact_store is not None
                        assert script is not None
                        assert timeline is not None
                        assert storyboard is not None
                        storyboard, gate_ledger, verified_dsl_sha = run_s6_verify_repair(
                            manifest,
                            fact_store,
                            script,
                            timeline,
                            storyboard,
                            storyboard_sha,
                            self.workspace,
                            self.llm,
                            self.gate_a_runner,
                            trace=trace,
                            skip_gate_b=skip_gate_b,
                        )
                        last_completed = "s6_verify_repair"

                    if target_rank >= STAGE_ORDER.index("s7_render_bundle"):
                        assert manifest is not None
                        assert fact_store is not None
                        assert timeline is not None
                        assert storyboard is not None
                        assert gate_ledger is not None
                        render_bundle, video_path, showroom_dir, _ = run_s7_render_bundle(
                            manifest,
                            fact_store,
                            timeline,
                            storyboard,
                            gate_ledger,
                            verified_dsl_sha,
                            self.workspace,
                            self.video_renderer,
                            showroom_dist_dir=self.showroom_dist_dir,
                            trace=trace,
                        )
                        last_completed = "s7_render_bundle"

                    duration = time.monotonic() - started
                    state, _ = self.workspace.initialize()
                    state.status = "completed"
                    state.failure_reason = ""
                    atomic_write_json(self.workspace.state_path, state.model_dump(mode="json"))
                    trace.finish_run(
                        status="completed",
                        duration_seconds=duration,
                        summary={"completed_until": last_completed},
                    )
                    return PipelineExecutionResult(
                        run_id=self.workspace.run_id,
                        status="completed",
                        completed_until=last_completed,
                        manifest=manifest,
                        fact_store=fact_store,
                        beat_script=script,
                        timeline=timeline,
                        storyboard=storyboard,
                        gate_ledger=gate_ledger,
                        render_bundle=render_bundle,
                        video_path=video_path,
                        showroom_dir=showroom_dir,
                        duration_seconds=duration,
                    )
                except Exception as exc:
                    duration = time.monotonic() - started
                    status: Literal["cancelled", "failed"] = (
                        "cancelled" if token.is_cancelled else "failed"
                    )
                    state, _ = self.workspace.initialize()
                    state.status = status
                    state.failure_reason = str(exc)
                    atomic_write_json(self.workspace.state_path, state.model_dump(mode="json"))
                    trace.finish_run(
                        status=status,
                        duration_seconds=duration,
                        summary={"error": str(exc)},
                    )
                    raise
        finally:
            if sig_handler is not None:
                sig_handler.restore()
            reset_current_token(token_handle)
