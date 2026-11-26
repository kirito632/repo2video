import { useEffect, useRef, useState } from "react";
import type { BeatTiming, RenderBundle, SceneTiming } from "@repo2video/schema";
import type { ActiveAuditContext } from "../index";

interface SyncedPlayerProps {
  readonly bundle: RenderBundle;
  readonly videoSrc: string;
  readonly currentFrame: number;
  readonly auditContext: ActiveAuditContext;
  readonly onFrameChange: (frame: number) => void;
}

function formatTimecode(frame: number, fps: number): string {
  const totalSeconds = Math.max(0, frame / fps);
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = Math.floor(totalSeconds % 60);
  return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

export function SyncedPlayer({
  bundle,
  videoSrc,
  currentFrame,
  auditContext,
  onFrameChange,
}: SyncedPlayerProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [videoError, setVideoError] = useState<string | null>(null);
  const fps = bundle.timeline.fps;
  const totalFrames = bundle.timeline.total_duration_in_frames;

  useEffect(() => {
    setVideoError(null);
  }, [videoSrc]);

  const syncFromVideo = () => {
    const video = videoRef.current;
    if (!video) {
      return;
    }
    const nextFrame = Math.min(
      Math.max(0, Math.round(video.currentTime * fps)),
      Math.max(0, totalFrames - 1),
    );
    onFrameChange(nextFrame);
  };

  const seekToFrame = (frame: number) => {
    const clamped = Math.min(Math.max(0, frame), Math.max(0, totalFrames - 1));
    const video = videoRef.current;
    if (video && Number.isFinite(video.duration)) {
      video.currentTime = clamped / fps;
    }
    onFrameChange(clamped);
  };

  const archetypeBySceneId = new Map(
    bundle.storyboard.scenes.map((scene) => [scene.scene_id, scene.archetype]),
  );

  const degradedSet = new Set(bundle.gate_ledger.degraded_scene_ids ?? []);

  const renderSceneChip = (scene: SceneTiming) => {
    const isActive = auditContext.scene?.scene_id === scene.scene_id;
    const isDegraded = degradedSet.has(scene.scene_id);
    const archetype = archetypeBySceneId.get(scene.scene_id) ?? "scene";
    return (
      <button
        key={scene.scene_id}
        type="button"
        className={`scene-chip${isActive ? " active" : ""}`}
        onClick={() => seekToFrame(scene.global_start_frame)}
      >
        <span className="scene-chip-id">
          {scene.scene_id} · {archetype}
          {isDegraded ? " [DEGRADED]" : ""}
        </span>
        <span className="scene-chip-sub">
          {formatTimecode(scene.global_start_frame, fps)} –{" "}
          {formatTimecode(scene.global_end_frame, fps)}
        </span>
      </button>
    );
  };

  const renderBeatPill = (beat: BeatTiming) => {
    const isActive = auditContext.beat?.beat_id === beat.beat_id;
    return (
      <button
        key={beat.beat_id}
        type="button"
        className={`beat-pill${isActive ? " active" : ""}`}
        onClick={() => seekToFrame(beat.visual_start_frame)}
        title={beat.display_text}
      >
        {beat.beat_id} ({formatTimecode(beat.visual_start_frame, fps)})
      </button>
    );
  };

  return (
    <section className="card" aria-label="Synced Video Player">
      <div className="card-header">
        <h2 className="card-title">Synced Engineering Video</h2>
        <div className="header-actions">
          <span className="mono-pill">
            Frame {currentFrame} / {totalFrames}
          </span>
          <span className="mono-pill">
            {formatTimecode(currentFrame, fps)} / {formatTimecode(totalFrames, fps)} @ {fps}fps
          </span>
        </div>
      </div>

      {videoError ? (
        <div className="video-error-banner" role="alert">
          {videoError}（仍可通过下方 Scene/Beat 时间轴手动步进审计证据）
        </div>
      ) : null}

      <div className="video-stage">
        <video
          ref={videoRef}
          className="video-element"
          src={videoSrc}
          controls
          preload="metadata"
          onTimeUpdate={syncFromVideo}
          onSeeked={syncFromVideo}
          onError={() => setVideoError(`未找到或无法播放静态视频文件：${videoSrc}`)}
        />
      </div>

      <div className="active-beat-bar">
        <div className="active-beat-meta">
          <span className="badge badge-neutral">
            {auditContext.scene ? auditContext.scene.scene_id : "NO SCENE"}
          </span>
          {auditContext.beat ? (
            <>
              <span className="mono-pill">{auditContext.beat.beat_id}</span>
              <span className="mono-pill">
                sync Δ {auditContext.beat.sync_quantization_ms.toFixed(2)} ms
              </span>
            </>
          ) : null}
        </div>
        <p className="active-beat-caption">
          {auditContext.beat?.display_text ?? "播放视频或点击下方 Scene / Beat 跳转到对应证据帧。"}
        </p>
      </div>

      <div className="scene-strip" aria-label="Scene Timeline">
        {bundle.timeline.scenes.map(renderSceneChip)}
      </div>

      {auditContext.scene ? (
        <div className="beat-list" aria-label="Active Scene Beats">
          {auditContext.scene.beats.map(renderBeatPill)}
        </div>
      ) : null}
    </section>
  );
}
