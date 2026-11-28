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

export interface ShowroomDemoEntry {
  readonly slug: string;
  readonly label: string;
  readonly run_id: string;
  readonly repo_name: string;
  readonly language?: string;
  readonly base_path: string;
  readonly bundle_path?: string;
  readonly video_path?: string;
  readonly one_liner?: string;
  readonly commit_sha?: string;
}

export interface DemosManifest {
  readonly version?: string;
  readonly default_slug?: string;
  readonly demos: readonly ShowroomDemoEntry[];
}

export interface ResolvedDemoAssetPaths {
  readonly basePath: string;
  readonly bundlePath: string;
  readonly videoPath: string;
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
 * into a static showroom-relative URL (`./contact_sheets/s01_attempt_0.png` or
 * `<basePath>/contact_sheets/s01_attempt_0.png`).
 */
export function normalizeContactSheetPath(
  rawPath: string | null | undefined,
  basePath = ".",
): string | null {
  if (!rawPath) {
    return null;
  }
  const cleanBase = (basePath || ".").replace(/\/+$/, "") || ".";
  const normalized = rawPath.replace(/\\/g, "/").replace(/^\.?\//, "");
  if (normalized.startsWith("media/contact_sheets/")) {
    return `${cleanBase}/contact_sheets/${normalized.slice("media/contact_sheets/".length)}`;
  }
  if (normalized.startsWith("contact_sheets/")) {
    return `${cleanBase}/${normalized}`;
  }
  const fileName = normalized.split("/").pop();
  return fileName ? `${cleanBase}/contact_sheets/${fileName}` : null;
}

/**
 * Extracts `?demo=<slug>` from a URL search string if present and non-empty.
 */
export function parseDemoSlugFromSearch(search: string): string | null {
  const value = new URLSearchParams(search).get("demo")?.trim();
  return value ? value : null;
}

/**
 * Selects the active demo from an optional `demos_manifest.json` using `?demo=<slug>`,
 * `manifest.default_slug`, or the first entry as fallback.
 */
export function resolveDemoSelection(
  manifest: DemosManifest | null | undefined,
  requestedSlug?: string | null,
): ShowroomDemoEntry | null {
  if (!manifest || !Array.isArray(manifest.demos) || manifest.demos.length === 0) {
    return null;
  }
  if (requestedSlug) {
    const matched = manifest.demos.find((demo) => demo.slug === requestedSlug);
    if (matched) {
      return matched;
    }
  }
  if (manifest.default_slug) {
    const defaultDemo = manifest.demos.find((demo) => demo.slug === manifest.default_slug);
    if (defaultDemo) {
      return defaultDemo;
    }
  }
  return manifest.demos[0] ?? null;
}

/**
 * Resolves static asset URLs for a selected demo entry, defaulting to single-repo root paths.
 */
export function resolveDemoAssetPaths(
  demo: ShowroomDemoEntry | null | undefined,
): ResolvedDemoAssetPaths {
  if (!demo) {
    return {
      basePath: ".",
      bundlePath: "./render_bundle.json",
      videoPath: "./video.mp4",
    };
  }
  const basePath = (demo.base_path || ".").replace(/\/+$/, "") || ".";
  return {
    basePath,
    bundlePath: demo.bundle_path ?? `${basePath}/render_bundle.json`,
    videoPath: demo.video_path ?? `${basePath}/video.mp4`,
  };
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
