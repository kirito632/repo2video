import React from "react";
import { Audio, Composition, Sequence, staticFile, useCurrentFrame } from "remotion";
import { TransitionSeries, linearTiming } from "@remotion/transitions";
import { fade } from "@remotion/transitions/fade";
import {
  type RenderBundle,
  type SceneSpec,
  type SceneTiming,
  VIDEO_SPEC,
  type VerifiedFact,
} from "@repo2video/schema";
import { SyncedCaptionOverlay } from "./chrome/SyncedCaptionOverlay.js";
import { VideoCanvas } from "./chrome/VideoCanvas.js";
import { CodeSpotlightScene } from "./scenes/CodeSpotlightScene.js";
import { HeroHookScene } from "./scenes/HeroHookScene.js";
import { OutroSummaryScene } from "./scenes/OutroSummaryScene.js";
import { SplitMechanismScene } from "./scenes/SplitMechanismScene.js";
import { TopologyFlowScene } from "./scenes/TopologyFlowScene.js";

export interface RepoVideoCompositionProps {
  readonly bundle?: RenderBundle;
  readonly audioSrc?: string;
  readonly emitAuditSnapshot?: boolean;
}

const SceneContent: React.FC<{
  readonly scene: SceneSpec;
  readonly timing: SceneTiming;
  readonly factMap: ReadonlyMap<string, VerifiedFact>;
  readonly repoName: string;
}> = ({ scene, timing, factMap, repoName }) => {
  const localFrame = useCurrentFrame();

  const renderArchetype = (): React.ReactNode => {
    switch (scene.archetype) {
      case "hero_hook":
        return <HeroHookScene spec={scene} />;
      case "topology_flow":
        return <TopologyFlowScene spec={scene} beats={timing.beats} />;
      case "code_spotlight": {
        const primary = factMap.get(scene.primary_fact_id);
        if (!primary) {
          throw new Error(`Missing primary_fact_id=${scene.primary_fact_id}`);
        }
        return <CodeSpotlightScene spec={scene} primaryFact={primary} beats={timing.beats} />;
      }
      case "split_mechanism": {
        const primary = factMap.get(scene.primary_fact_id);
        if (!primary) {
          throw new Error(`Missing primary_fact_id=${scene.primary_fact_id}`);
        }
        return <SplitMechanismScene spec={scene} primaryFact={primary} beats={timing.beats} />;
      }
      case "outro_summary":
        return <OutroSummaryScene spec={scene} />;
    }
  };

  return (
    <div style={{ position: "relative", width: VIDEO_SPEC.width, height: VIDEO_SPEC.height }}>
      <VideoCanvas
        sceneId={scene.scene_id}
        repoName={repoName}
        sectionLabel={`${scene.scene_id.toUpperCase()} · ${scene.archetype.replace("_", " ")}`}
      >
        {renderArchetype()}
      </VideoCanvas>
      <SyncedCaptionOverlay sceneId={scene.scene_id} beats={timing.beats} localFrame={localFrame} />
    </div>
  );
};

export const RepoVideoComposition: React.FC<RepoVideoCompositionProps> = ({
  bundle,
  audioSrc,
  emitAuditSnapshot = false,
}) => {
  const currentFrame = useCurrentFrame();
  const rootRef = React.useRef<HTMLDivElement | null>(null);

  React.useEffect(() => {
    if (!emitAuditSnapshot || typeof document === "undefined") {
      return;
    }
    const rootRect = rootRef.current?.getBoundingClientRect() ?? { x: 0, y: 0 };
    const nodes = Array.from(document.querySelectorAll("[data-audit-id]"));
    const snapshots = nodes.map((el) => {
      const rect = el.getBoundingClientRect();
      const style = window.getComputedStyle(el);
      return {
        auditId: el.getAttribute("data-audit-id") ?? "",
        auditGroup: el.getAttribute("data-audit-group") ?? "content_card",
        overlapPolicy: el.getAttribute("data-overlap-policy") ?? "strict_no_overlap",
        bbox: {
          x: rect.x - rootRect.x,
          y: rect.y - rootRect.y,
          width: rect.width,
          height: rect.height,
        },
        scrollWidth: el.scrollWidth,
        clientWidth: el.clientWidth,
        scrollHeight: el.scrollHeight,
        clientHeight: el.clientHeight,
        opacity: Number.parseFloat(style.opacity || "1"),
      };
    });
    console.info(`__REPO2VIDEO_AUDIT__${JSON.stringify(snapshots)}`);
  }, [emitAuditSnapshot, currentFrame]);

  if (!bundle) {
    return null;
  }
  const factMap = new Map<string, VerifiedFact>(
    bundle.fact_store.facts.map((f) => [f.fact_id, f]),
  );
  const timingMap = new Map<string, SceneTiming>(
    bundle.timeline.scenes.map((t) => [t.scene_id, t]),
  );

  return (
    <div ref={rootRef} style={{ width: VIDEO_SPEC.width, height: VIDEO_SPEC.height, position: "relative" }}>
      {audioSrc ? (
        <Sequence from={0}>
          <Audio src={audioSrc.startsWith("http") || audioSrc.startsWith("/") ? audioSrc : staticFile(audioSrc)} />
        </Sequence>
      ) : null}

      <TransitionSeries>
        {bundle.storyboard.scenes.map((scene, idx) => {
          const timing = timingMap.get(scene.scene_id);
          if (!timing) {
            throw new Error(`Missing SceneTiming for ${scene.scene_id}`);
          }
          const hasTransition = idx < bundle.storyboard.scenes.length - 1 && timing.transition_out_frames > 0;
          return (
            <React.Fragment key={scene.scene_id}>
              <TransitionSeries.Sequence durationInFrames={timing.duration_in_frames}>
                <SceneContent
                  scene={scene}
                  timing={timing}
                  factMap={factMap}
                  repoName={bundle.repo_manifest.repo_name}
                />
              </TransitionSeries.Sequence>
              {hasTransition ? (
                <TransitionSeries.Transition
                  presentation={fade()}
                  timing={linearTiming({ durationInFrames: timing.transition_out_frames })}
                />
              ) : null}
            </React.Fragment>
          );
        })}
      </TransitionSeries>
    </div>
  );
};

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="RepoVideo"
      component={RepoVideoComposition as React.FC<Record<string, unknown>>}
      durationInFrames={300}
      fps={VIDEO_SPEC.fps}
      width={VIDEO_SPEC.width}
      height={VIDEO_SPEC.height}
      calculateMetadata={({ props }) => {
        const typed = props as RepoVideoCompositionProps;
        if (typed.bundle) {
          return {
            durationInFrames: typed.bundle.timeline.total_duration_in_frames,
            fps: VIDEO_SPEC.fps,
            width: VIDEO_SPEC.width,
            height: VIDEO_SPEC.height,
          };
        }
        return {
          durationInFrames: 300,
          fps: VIDEO_SPEC.fps,
          width: VIDEO_SPEC.width,
          height: VIDEO_SPEC.height,
        };
      }}
    />
  );
};
