import {
  type BeatTiming,
  DARK_ENGINEERING_THEME_V1,
  type RenderBundle,
  type SceneTiming,
  type VerifiedFact,
} from "@repo2video/schema";

export interface ActiveAuditContext {
  readonly scene: SceneTiming | null;
  readonly beat: BeatTiming | null;
  readonly facts: readonly VerifiedFact[];
}

/**
 * Resolves the active scene, spoken beat, and verified source facts (including `evidence_type`
 * and `claim_status` badges) at any global 30fps playback frame.
 */
export function resolveActiveAuditContext(
  bundle: RenderBundle,
  currentGlobalFrame: number,
): ActiveAuditContext {
  const factIndex = new Map<string, VerifiedFact>(
    bundle.fact_store.facts.map((fact) => [fact.fact_id, fact]),
  );

  const scene =
    bundle.timeline.scenes.find(
      (s) =>
        currentGlobalFrame >= s.global_start_frame &&
        currentGlobalFrame < s.global_end_frame,
    ) ?? null;

  if (!scene) {
    return { scene: null, beat: null, facts: [] };
  }

  const beat =
    scene.beats.find(
      (b) =>
        currentGlobalFrame >= b.visual_start_frame &&
        currentGlobalFrame < b.visual_end_frame,
    ) ?? null;

  const activeFactIds = beat?.fact_ids ?? [];
  const facts = activeFactIds
    .map((id) => factIndex.get(id))
    .filter((item): item is VerifiedFact => item !== undefined);

  return { scene, beat, facts };
}

export { DARK_ENGINEERING_THEME_V1 };
