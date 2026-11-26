import {
  type AuditGroup,
  type BoundingBox,
  type GateDiagnostic,
  type OverlapPolicy,
  type SamplingMode,
  VIDEO_SPEC,
} from "@repo2video/schema";

export interface AuditElementSnapshot {
  readonly auditId: string;
  readonly auditGroup: AuditGroup;
  readonly overlapPolicy: OverlapPolicy;
  readonly bbox: BoundingBox;
  readonly scrollWidth: number;
  readonly clientWidth: number;
  readonly scrollHeight: number;
  readonly clientHeight: number;
  readonly opacity: number;
}

function intersectionArea(a: BoundingBox, b: BoundingBox): number {
  const xOverlap = Math.max(0, Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x));
  const yOverlap = Math.max(0, Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y));
  return xOverlap * yOverlap;
}

/**
 * Evaluates collected DOM element snapshots at a sampled frame under Steady-State or Motion-Sweep rules.
 */
export function evaluateFrameGeometry(
  elements: readonly AuditElementSnapshot[],
  frame: number,
  beatId: string,
  mode: SamplingMode,
): GateDiagnostic[] {
  const diagnostics: GateDiagnostic[] = [];
  const { safeZone, width, height } = VIDEO_SPEC;
  const tol = safeZone.tolerancePx;

  const visibleContent = elements.filter(
    (el) => el.auditGroup !== "background" && el.opacity > 0.05 && el.bbox.width > 0 && el.bbox.height > 0,
  );

  if (visibleContent.length === 0) {
    diagnostics.push({
      kind: "blank_frame",
      sampling_mode: mode,
      frame,
      beat_id: beatId,
      selector_or_id: "root",
      message: `Frame ${frame} rendered zero visible non-background elements.`,
    });
    return diagnostics;
  }

  for (const el of visibleContent) {
    if (el.overlapPolicy === "overlay_exempt") {
      continue;
    }

    const { x, y, width: w, height: h } = el.bbox;

    if (mode === "motion_sweep") {
      // Motion-sweep checks hard viewport clipping only (never flags transient mid-spring overlaps)
      if (x < -tol || y < -tol || x + w > width + tol || y + h > height + tol) {
        diagnostics.push({
          kind: "motion_viewport_clip",
          sampling_mode: "motion_sweep",
          audit_group: el.auditGroup,
          frame,
          beat_id: beatId,
          selector_or_id: el.auditId,
          message: `Element ${el.auditId} clipped outside 1920x1080 viewport during motion at frame ${frame}.`,
          bbox: el.bbox,
        });
      }
      continue;
    }

    // Steady-State 1: Safe-Zone Breach
    if (
      el.auditGroup !== "connector" &&
      (x < safeZone.minX - tol ||
        y < safeZone.minY - tol ||
        x + w > safeZone.maxX + tol ||
        y + h > safeZone.maxY + tol)
    ) {
      diagnostics.push({
        kind: "safe_zone_breach",
        sampling_mode: "steady_state",
        audit_group: el.auditGroup,
        frame,
        beat_id: beatId,
        selector_or_id: el.auditId,
        message: `Element ${el.auditId} breached safe zone [${safeZone.minX}..${safeZone.maxX}, ${safeZone.minY}..${safeZone.maxY}].`,
        bbox: el.bbox,
      });
    }

    // Steady-State 2: Rendered Text / Container Overflow
    if (
      (el.auditGroup === "content_card" ||
        el.auditGroup === "diagram_node" ||
        el.auditGroup === "caption") &&
      (el.scrollWidth > el.clientWidth + 2 || el.scrollHeight > el.clientHeight + 2)
    ) {
      diagnostics.push({
        kind: "text_overflow",
        sampling_mode: "steady_state",
        audit_group: el.auditGroup,
        frame,
        beat_id: beatId,
        selector_or_id: el.auditId,
        message: `Text/content overflow in ${el.auditId}: scroll(${el.scrollWidth}x${el.scrollHeight}) > client(${el.clientWidth}x${el.clientHeight}).`,
        bbox: el.bbox,
      });
    }
  }

  if (mode === "steady_state") {
    // Steady-State 3: Same-group / strict_no_overlap sibling AABB collision
    const strictEls = visibleContent.filter((el) => el.overlapPolicy === "strict_no_overlap");
    for (let i = 0; i < strictEls.length; i += 1) {
      for (let j = i + 1; j < strictEls.length; j += 1) {
        const a = strictEls[i]!;
        const b = strictEls[j]!;
        if (a.auditGroup !== b.auditGroup && a.auditGroup !== "caption" && b.auditGroup !== "caption") {
          continue;
        }
        const area = intersectionArea(a.bbox, b.bbox);
        if (area > 16) {
          diagnostics.push({
            kind: "sibling_overlap",
            sampling_mode: "steady_state",
            audit_group: a.auditGroup,
            frame,
            beat_id: beatId,
            selector_or_id: `${a.auditId}<->${b.auditId}`,
            message: `Elements ${a.auditId} and ${b.auditId} overlap by ${Math.round(area)}px^2 at frame ${frame}.`,
            bbox: a.bbox,
          });
        }
      }
    }
  }

  return diagnostics;
}
