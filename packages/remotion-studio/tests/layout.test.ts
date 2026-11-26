import assert from "node:assert/strict";
import test from "node:test";
import type { DiagramSlot } from "@repo2video/schema";
import { computeDiagramPrimitiveRects, type PixelRect } from "../src/index.ts";

function rectsOverlap(a: PixelRect, b: PixelRect): boolean {
  const xOverlap = Math.max(0, Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x));
  const yOverlap = Math.max(0, Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y));
  return xOverlap * yOverlap > 0;
}

function assertZeroOverlap(rects: Record<string, PixelRect>): void {
  const entries = Object.entries(rects);
  for (let i = 0; i < entries.length; i += 1) {
    for (let j = i + 1; j < entries.length; j += 1) {
      const [idA, rectA] = entries[i]!;
      const [idB, rectB] = entries[j]!;
      assert.equal(
        rectsOverlap(rectA, rectB),
        false,
        `Primitives ${idA} and ${idB} overlapped!`,
      );
    }
  }
}

test("computeDiagramPrimitiveRects yields zero overlap for flow, tree, and grid layouts", () => {
  const flowSlot: DiagramSlot = {
    container: { layout: "flow", direction: "LR" },
    primitives: [
      { id: "n1", kind: "service_node", label: "Ingest" },
      { id: "n2", kind: "queue_track", label: "FactStore" },
      { id: "n3", kind: "data_packet", label: "Timeline" },
    ],
    beat_actions: [{ beat_id: "s02_b01", target_ids: ["n1"], effect: "appear" }],
  };
  assertZeroOverlap(computeDiagramPrimitiveRects(flowSlot, 800, 600));

  const treeSlot: DiagramSlot = {
    container: { layout: "tree", orientation: "TB", root_id: "root_job" },
    primitives: [
      { id: "root_job", kind: "service_node", label: "Job Object", parent_id: null },
      { id: "child_cli", kind: "service_node", label: "Node CLI", parent_id: "root_job" },
      { id: "child_chr", kind: "service_node", label: "Chromium", parent_id: "root_job" },
    ],
    beat_actions: [{ beat_id: "s03_b01", target_ids: ["root_job"], effect: "highlight" }],
  };
  assertZeroOverlap(computeDiagramPrimitiveRects(treeSlot, 800, 600));

  const gridSlot: DiagramSlot = {
    container: { layout: "grid", cols: 12, rows: 8 },
    primitives: [
      {
        id: "g1",
        kind: "stack_frames",
        label: "Buffer A",
        grid_box: { col: 1, row: 1, col_span: 5, row_span: 3 },
      },
      {
        id: "g2",
        kind: "service_node",
        label: "Flusher",
        grid_box: { col: 7, row: 1, col_span: 5, row_span: 3 },
      },
    ],
    beat_actions: [{ beat_id: "s04_b01", target_ids: ["g1"], effect: "pulse" }],
  };
  assertZeroOverlap(computeDiagramPrimitiveRects(gridSlot, 800, 600));
});
