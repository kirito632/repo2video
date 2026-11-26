import type { AuditGroup, OverlapPolicy } from "@repo2video/schema";

export interface AuditDataAttributes {
  readonly "data-audit-id": string;
  readonly "data-audit-group": AuditGroup;
  readonly "data-overlap-policy": OverlapPolicy;
  readonly "data-scene-id"?: string;
}

/**
 * Attaches deterministic DOM audit attributes used by Gate A Playwright geometry checks.
 */
export function auditProps(
  auditId: string,
  group: AuditGroup,
  overlapPolicy: OverlapPolicy = "strict_no_overlap",
  sceneId?: string,
): AuditDataAttributes {
  return sceneId
    ? {
        "data-audit-id": auditId,
        "data-audit-group": group,
        "data-overlap-policy": overlapPolicy,
        "data-scene-id": sceneId,
      }
    : {
        "data-audit-id": auditId,
        "data-audit-group": group,
        "data-overlap-policy": overlapPolicy,
      };
}
