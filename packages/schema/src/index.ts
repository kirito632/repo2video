import type { StoryboardDSL } from "./generated.js";

export * from "./generated.js";
export * from "./theme.js";

export type SceneSpec = StoryboardDSL["scenes"][number];

export type AuditGroup =
  | "background"
  | "decorative"
  | "content_card"
  | "code_block"
  | "diagram_node"
  | "connector"
  | "caption";

export type OverlapPolicy =
  | "strict_no_overlap"
  | "allow_connector_touch"
  | "overlay_exempt";

export type SamplingMode = "steady_state" | "motion_sweep" | "vlm_review";
