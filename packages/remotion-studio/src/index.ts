import {
  DARK_ENGINEERING_THEME_V1,
  type DiagramSlot,
  type GateACheckOutput,
  type GridBox,
  type RenderBundle,
  type SceneSpec,
  VIDEO_SPEC,
} from "@repo2video/schema";

export interface PixelRect {
  readonly x: number;
  readonly y: number;
  readonly width: number;
  readonly height: number;
}

export interface CodeWindowRange {
  readonly startIdx: number;
  readonly endIdx: number;
}

/**
 * Computes a centered `[startIdx, endIdx)` slice of at most `maxVisibleLines` lines
 * around `[focusStartLine, focusEndLine]`, clamped to `[0, totalLines]`.
 */
export function computeCodeWindowRange(
  totalLines: number,
  baseLineNo: number,
  maxVisibleLines: number,
  focusStartLine?: number,
  focusEndLine?: number,
): CodeWindowRange {
  if (totalLines <= 0 || maxVisibleLines <= 0) {
    return { startIdx: 0, endIdx: 0 };
  }
  if (totalLines <= maxVisibleLines || focusStartLine === undefined || focusEndLine === undefined) {
    return { startIdx: 0, endIdx: Math.min(totalLines, maxVisibleLines) };
  }

  const focusStartIdx = Math.max(0, Math.min(totalLines - 1, focusStartLine - baseLineNo));
  const focusEndIdx = Math.max(focusStartIdx, Math.min(totalLines - 1, focusEndLine - baseLineNo));
  const focusCenter = Math.floor((focusStartIdx + focusEndIdx) / 2);

  let startIdx = focusCenter - Math.floor(maxVisibleLines / 2);
  startIdx = Math.max(0, Math.min(startIdx, totalLines - maxVisibleLines));

  if (focusStartIdx < startIdx) {
    startIdx = focusStartIdx;
  } else if (
    focusEndIdx >= startIdx + maxVisibleLines &&
    focusEndIdx - focusStartIdx + 1 <= maxVisibleLines
  ) {
    startIdx = Math.max(0, focusEndIdx - maxVisibleLines + 1);
  }

  return {
    startIdx,
    endIdx: Math.min(totalLines, startIdx + maxVisibleLines),
  };
}

export interface GateASamplePlan {
  /** Frames inspected with strict Safe-Zone + Text Overflow + AuditGroup Sibling Collision rules */
  readonly steadyStateFrames: readonly number[];
  /** Mid-transition frames inspected ONLY for hard viewport clipping, NaN transforms, or blanking */
  readonly motionSweepFrames: readonly number[];
}

/**
 * Converts a 1-based `12x8` GridBox into integer pixel bounds inside `(containerWidth, containerHeight)`.
 */
export function resolveGridBoxPixels(
  box: GridBox,
  containerWidth: number,
  containerHeight: number,
  gapPx: number = VIDEO_SPEC.grid.gapPx,
): PixelRect {
  const { cols, rows } = VIDEO_SPEC.grid;
  const cellWidth = (containerWidth - gapPx * (cols - 1)) / cols;
  const cellHeight = (containerHeight - gapPx * (rows - 1)) / rows;

  const x = (box.col - 1) * (cellWidth + gapPx);
  const y = (box.row - 1) * (cellHeight + gapPx);
  const width = box.col_span * cellWidth + (box.col_span - 1) * gapPx;
  const height = box.row_span * cellHeight + (box.row_span - 1) * gapPx;

  return {
    x: Math.round(x),
    y: Math.round(y),
    width: Math.round(width),
    height: Math.round(height),
  };
}

/**
 * Deterministic layout engine for the two-layer `DiagramSlot` (`flow` | `tree` | `grid`).
 * Models never specify pixel coordinates; frontend computes collision-free rects per container mode.
 */
export function computeDiagramPrimitiveRects(
  slot: DiagramSlot,
  containerWidth: number,
  containerHeight: number,
): Record<string, PixelRect> {
  const rects: Record<string, PixelRect> = {};
  const count = slot.primitives.length;
  if (count === 0) {
    return rects;
  }

  if (slot.container.layout === "grid") {
    for (const prim of slot.primitives) {
      if (!prim.grid_box) {
        throw new Error(`Grid primitive ${prim.id} missing grid_box`);
      }
      rects[prim.id] = resolveGridBoxPixels(prim.grid_box, containerWidth, containerHeight);
    }
    return rects;
  }

  if (slot.container.layout === "flow") {
    const isHorizontal = (slot.container.direction ?? "LR") === "LR";
    const gap = DARK_ENGINEERING_THEME_V1.spacingPx.md;
    if (isHorizontal) {
      const itemW = Math.floor((containerWidth - gap * (count - 1)) / count);
      const itemH = Math.min(220, Math.floor(containerHeight * 0.55));
      const y = Math.floor((containerHeight - itemH) / 2);
      slot.primitives.forEach((prim, idx) => {
        rects[prim.id] = { x: idx * (itemW + gap), y, width: itemW, height: itemH };
      });
    } else {
      const itemH = Math.floor((containerHeight - gap * (count - 1)) / count);
      const itemW = Math.min(460, Math.floor(containerWidth * 0.72));
      const x = Math.floor((containerWidth - itemW) / 2);
      slot.primitives.forEach((prim, idx) => {
        rects[prim.id] = { x, y: idx * (itemH + gap), width: itemW, height: itemH };
      });
    }
    return rects;
  }

  // `tree` container: deterministic BFS depth layering
  const rootId = slot.container.root_id;
  const childrenByParent = new Map<string, string[]>();
  for (const prim of slot.primitives) {
    if (prim.parent_id) {
      const list = childrenByParent.get(prim.parent_id) ?? [];
      list.push(prim.id);
      childrenByParent.set(prim.parent_id, list);
    }
  }

  const layers: string[][] = [];
  let frontier = [rootId];
  const visited = new Set<string>();
  while (frontier.length > 0) {
    layers.push(frontier);
    const next: string[] = [];
    for (const id of frontier) {
      visited.add(id);
      for (const childId of childrenByParent.get(id) ?? []) {
        if (!visited.has(childId)) {
          next.push(childId);
        }
      }
    }
    frontier = next;
  }

  const depthCount = Math.max(1, layers.length);
  const gap = DARK_ENGINEERING_THEME_V1.spacingPx.md;
  const topBottom = (slot.container.orientation ?? "TB") === "TB";

  layers.forEach((layerIds, depthIdx) => {
    const breadth = layerIds.length;
    layerIds.forEach((id, breadthIdx) => {
      if (topBottom) {
        const rowH = Math.floor((containerHeight - gap * (depthCount - 1)) / depthCount);
        const colW = Math.floor((containerWidth - gap * (breadth - 1)) / breadth);
        rects[id] = {
          x: breadthIdx * (colW + gap),
          y: depthIdx * (rowH + gap),
          width: colW,
          height: Math.min(160, rowH),
        };
      } else {
        const colW = Math.floor((containerWidth - gap * (depthCount - 1)) / depthCount);
        const rowH = Math.floor((containerHeight - gap * (breadth - 1)) / breadth);
        rects[id] = {
          x: depthIdx * (colW + gap),
          y: breadthIdx * (rowH + gap),
          width: colW,
          height: Math.min(160, rowH),
        };
      }
    });
  });

  return rects;
}

/**
 * Computes both Steady-State frames and Motion-Sweep intermediate frames for Gate A verification.
 */
export function computeGateASamplePlan(
  bundle: RenderBundle,
  sceneId: string,
): GateASamplePlan {
  const timing = bundle.timeline.scenes.find((s) => s.scene_id === sceneId);
  if (!timing) {
    throw new Error(`Unknown scene_id in TimelineContract: ${sceneId}`);
  }

  const steady = new Set<number>();
  const motion = new Set<number>();
  const transitionLen = DARK_ENGINEERING_THEME_V1.motion.cadenceFrames.beatTransitionDuration;

  for (const beat of timing.beats) {
    const enterSteady = Math.min(beat.local_start_frame + transitionLen + 3, beat.local_end_frame - 1);
    const exitSteady = Math.max(beat.local_start_frame, beat.local_end_frame - 4);
    steady.add(enterSteady);
    steady.add(exitSteady);

    const quarter = beat.local_start_frame + Math.floor(transitionLen * 0.25);
    const half = beat.local_start_frame + Math.floor(transitionLen * 0.5);
    if (quarter < enterSteady) {
      motion.add(quarter);
    }
    if (half < enterSteady) {
      motion.add(half);
    }
  }

  for (const sFrame of steady) {
    motion.delete(sFrame);
  }

  return {
    steadyStateFrames: Array.from(steady).sort((a, b) => a - b),
    motionSweepFrames: Array.from(motion).sort((a, b) => a - b),
  };
}

export { DARK_ENGINEERING_THEME_V1, VIDEO_SPEC };
export type { GateACheckOutput, RenderBundle, SceneSpec };
