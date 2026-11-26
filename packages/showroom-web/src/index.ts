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

export interface ClaimBadgeInfo {
  readonly label: string;
  readonly tone: "verified" | "claimed" | "danger" | "neutral";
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

/**
 * Normalizes a workspace-relative contact sheet path (e.g. `media/contact_sheets/s01_attempt_0.png`)
 * into a static showroom-relative URL (`./contact_sheets/s01_attempt_0.png`).
 */
export function normalizeContactSheetPath(rawPath: string | null | undefined): string | null {
  if (!rawPath) {
    return null;
  }
  const normalized = rawPath.replace(/\\/g, "/").replace(/^\.?\//, "");
  if (normalized.startsWith("media/contact_sheets/")) {
    return `./contact_sheets/${normalized.slice("media/contact_sheets/".length)}`;
  }
  if (normalized.startsWith("contact_sheets/")) {
    return `./${normalized}`;
  }
  const fileName = normalized.split("/").pop();
  return fileName ? `./contact_sheets/${fileName}` : null;
}

/**
 * Formats the distinct epistemic verification badge required by R2/R7.
 */
export function formatClaimBadge(fact: VerifiedFact): ClaimBadgeInfo {
  const evidenceType = fact.evidence.evidence_type;
  if (fact.claim_status === "verified") {
    return {
      label: `[VERIFIED: ${evidenceType}]`,
      tone: "verified",
    };
  }
  if (fact.claim_status === "author_claimed") {
    return {
      label: `[AUTHOR CLAIMED: ${evidenceType}]`,
      tone: "claimed",
    };
  }
  if (fact.claim_status === "disputed") {
    return {
      label: `[DISPUTED: ${evidenceType}]`,
      tone: "danger",
    };
  }
  return {
    label: `[PENDING: ${evidenceType}]`,
    tone: "neutral",
  };
}

export { DARK_ENGINEERING_THEME_V1 };
