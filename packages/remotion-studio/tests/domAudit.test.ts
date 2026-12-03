import assert from "node:assert/strict";
import test from "node:test";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { type BeatTiming, type DiagramSlot, type SceneTiming, VIDEO_SPEC } from "@repo2video/schema";
import {
  buildContactSheetHtml,
  computeContactSheetGrid,
  selectRepresentativeContactFrames,
} from "../src/audit/contactSheet.ts";
import { type AuditElementSnapshot, evaluateFrameGeometry } from "../src/audit/domGeometryAudit.ts";
import { CAPTION_MAX_HEIGHT_PX, SyncedCaptionOverlay } from "../src/chrome/SyncedCaptionOverlay.tsx";
import { CAPTION_RESERVED_HEIGHT_PX, VideoCanvas } from "../src/chrome/VideoCanvas.tsx";
import { computeCodeWindowRange, computeDiagramPrimitiveRects } from "../src/index.ts";
import { DiagramSlotCanvas } from "../src/primitives/DiagramSlotCanvas.tsx";
import { CODE_SPOTLIGHT_MAX_LINES } from "../src/scenes/CodeSpotlightScene.tsx";
import { SPLIT_MECHANISM_MAX_LINES } from "../src/scenes/SplitMechanismScene.tsx";

test("evaluateFrameGeometry catches safe-zone breach, text overflow, and strict sibling overlap while exempting connectors", () => {
  const elements: AuditElementSnapshot[] = [
    {
      auditId: "s02_node_a",
      auditGroup: "diagram_node",
      overlapPolicy: "strict_no_overlap",
      bbox: { x: 100, y: 120, width: 300, height: 140 },
      scrollWidth: 300,
      clientWidth: 300,
      scrollHeight: 140,
      clientHeight: 140,
      opacity: 1,
    },
    {
      auditId: "s02_node_b",
      auditGroup: "diagram_node",
      overlapPolicy: "strict_no_overlap",
      bbox: { x: 350, y: 140, width: 300, height: 140 }, // overlaps node_a by 50x120 = 6000 px^2
      scrollWidth: 420, // text overflow!
      clientWidth: 300,
      scrollHeight: 140,
      clientHeight: 140,
      opacity: 1,
    },
    {
      auditId: "s02_edge_1",
      auditGroup: "connector",
      overlapPolicy: "allow_connector_touch",
      bbox: { x: 380, y: 180, width: 100, height: 20 },
      scrollWidth: 100,
      clientWidth: 100,
      scrollHeight: 20,
      clientHeight: 20,
      opacity: 1,
    },
  ];

  const issues = evaluateFrameGeometry(elements, 25, "s02_b01", "steady_state");
  const kinds = new Set(issues.map((i) => i.kind));
  assert.equal(kinds.has("text_overflow"), true);
  assert.equal(kinds.has("sibling_overlap"), true);
  assert.equal(
    issues.some((i) => i.selector_or_id.includes("s02_edge_1")),
    false,
    "Connector with allow_connector_touch must not trigger sibling_overlap",
  );
});

test("evaluateFrameGeometry motion_sweep ignores transient overlap but catches viewport clip", () => {
  const elements: AuditElementSnapshot[] = [
    {
      auditId: "s01_card_1",
      auditGroup: "content_card",
      overlapPolicy: "strict_no_overlap",
      bbox: { x: 1700, y: 200, width: 300, height: 120 }, // x+w = 2000 > 1920!
      scrollWidth: 300,
      clientWidth: 300,
      scrollHeight: 120,
      clientHeight: 120,
      opacity: 1,
    },
  ];

  const issues = evaluateFrameGeometry(elements, 14, "s01_b01", "motion_sweep");
  assert.equal(issues.length, 1);
  assert.equal(issues[0]!.kind, "motion_viewport_clip");
});

test("VideoCanvas 176px caption reservation and 2-line Chinese/English caption stay collision-free", () => {
  assert.equal(CAPTION_RESERVED_HEIGHT_PX, 176);
  const contentMaxY = VIDEO_SPEC.safeZone.maxY - CAPTION_RESERVED_HEIGHT_PX;
  assert.equal(contentMaxY, 848);
  assert.ok(CAPTION_MAX_HEIGHT_PX < CAPTION_RESERVED_HEIGHT_PX);

  const beats: BeatTiming[] = [
    {
      beat_id: "s01_b01",
      local_start_frame: 0,
      local_end_frame: 90,
      global_start_frame: 0,
      global_end_frame: 90,
      start_sample: 0,
      end_sample: 72000,
      spoken_text: "通过双层布局与采样时钟实现零漂移渲染",
      display_text: "通过 Two-Layer Layout 与 24kHz Sample Clock 实现零累计漂移渲染",
      emphasis_tokens: ["Two-Layer Layout", "24kHz Sample Clock"],
    },
  ];

  const canvasHtml = renderToStaticMarkup(
    React.createElement(
      VideoCanvas,
      { sceneId: "s01", repoName: "repo2video", sectionLabel: "OVERVIEW" },
      React.createElement("div", null, "content"),
    ),
  );
  assert.match(canvasHtml, /height:792px/);

  const captionHtml = renderToStaticMarkup(
    React.createElement(SyncedCaptionOverlay, { sceneId: "s01", beats, localFrame: 15 }),
  );
  assert.match(captionHtml, /max-height:148px/);
  assert.match(captionHtml, /-webkit-line-clamp:2/);

  const captionTop = VIDEO_SPEC.safeZone.maxY - CAPTION_MAX_HEIGHT_PX;
  const elements: AuditElementSnapshot[] = [
    {
      auditId: "s01_content_panel",
      auditGroup: "content_card",
      overlapPolicy: "strict_no_overlap",
      bbox: {
        x: VIDEO_SPEC.safeZone.minX,
        y: VIDEO_SPEC.safeZone.minY,
        width: VIDEO_SPEC.safeZone.maxX - VIDEO_SPEC.safeZone.minX,
        height: contentMaxY - VIDEO_SPEC.safeZone.minY,
      },
      scrollWidth: 1776,
      clientWidth: 1776,
      scrollHeight: 792,
      clientHeight: 792,
      opacity: 1,
    },
    {
      auditId: "s01_caption_s01_b01",
      auditGroup: "caption",
      overlapPolicy: "strict_no_overlap",
      bbox: {
        x: 220,
        y: captionTop,
        width: 1480,
        height: CAPTION_MAX_HEIGHT_PX,
      },
      scrollWidth: 1480,
      clientWidth: 1480,
      scrollHeight: 108,
      clientHeight: 108,
      opacity: 1,
    },
  ];

  const issues = evaluateFrameGeometry(elements, 15, "s01_b01", "steady_state");
  assert.deepEqual(issues, []);
});

test("DiagramSlotCanvas deducts padding and wraps 4-node LR labels without overflow", () => {
  const slot: DiagramSlot = {
    container: { layout: "flow", direction: "LR" },
    primitives: [
      { id: "n1", kind: "service_node", label: "FactStore Verification" },
      { id: "n2", kind: "queue_track", label: "SampleClock Timeline" },
      { id: "n3", kind: "stack_frames", label: "StoryboardCompiler" },
      { id: "n4", kind: "data_packet", label: "ContactSheet Audit" },
    ],
    beat_actions: [{ beat_id: "s02_b01", target_ids: ["n1", "n2"], effect: "highlight" }],
  };
  const beats: BeatTiming[] = [
    {
      beat_id: "s02_b01",
      local_start_frame: 0,
      local_end_frame: 90,
      global_start_frame: 0,
      global_end_frame: 90,
      start_sample: 0,
      end_sample: 72000,
      spoken_text: "四节点流水线",
      display_text: "四节点 LR 窄宽流水线",
    },
  ];

  const width = 760;
  const height = 420;
  const innerWidth = width - 40;
  const innerHeight = height - 40;
  const rects = computeDiagramPrimitiveRects(slot, innerWidth, innerHeight);
  for (const rect of Object.values(rects)) {
    assert.ok(rect.x >= 0 && rect.y >= 0);
    assert.ok(rect.x + rect.width <= innerWidth);
    assert.ok(rect.y + rect.height <= innerHeight);
  }

  const html = renderToStaticMarkup(
    React.createElement(DiagramSlotCanvas, {
      sceneId: "s02",
      slot,
      beats,
      localFrame: 10,
      width,
      height,
    }),
  );
  assert.doesNotMatch(html, /white-space:\s*nowrap/);
  assert.doesNotMatch(html, /text-overflow:\s*ellipsis/);
  assert.match(html, /-webkit-line-clamp:2/);
  assert.match(html, /overflow-wrap:anywhere/);

  const originX = 1016; // e.g. right column inside SplitMechanismScene (72..1848)
  const originY = 160;
  const elements: AuditElementSnapshot[] = Object.entries(rects).map(([id, rect]) => ({
    auditId: `s02_prim_${id}`,
    auditGroup: "diagram_node",
    overlapPolicy: "strict_no_overlap",
    bbox: {
      x: originX + 20 + rect.x,
      y: originY + 20 + rect.y,
      width: rect.width,
      height: rect.height,
    },
    scrollWidth: rect.width,
    clientWidth: rect.width,
    scrollHeight: rect.height,
    clientHeight: rect.height,
    opacity: 1,
  }));

  const issues = evaluateFrameGeometry(elements, 10, "s02_b01", "steady_state");
  assert.deepEqual(issues, []);
});

test("computeCodeWindowRange centers focus lines within 14-line and 10-line budgets", () => {
  assert.equal(CODE_SPOTLIGHT_MAX_LINES, 14);
  assert.equal(SPLIT_MECHANISM_MAX_LINES, 10);

  // 40-line snippet starting at L100; focus on L120..L122 -> centered in 14-line window
  const w14 = computeCodeWindowRange(40, 100, CODE_SPOTLIGHT_MAX_LINES, 120, 122);
  assert.equal(w14.endIdx - w14.startIdx, 14);
  assert.ok(120 >= 100 + w14.startIdx && 122 < 100 + w14.endIdx);

  // Focus near bottom (L136..L138) clamps cleanly without shrinking window
  const w10 = computeCodeWindowRange(40, 100, SPLIT_MECHANISM_MAX_LINES, 136, 138);
  assert.equal(w10.startIdx, 30);
  assert.equal(w10.endIdx, 40);
});

test("contact sheet grid layout, frame selection, and HTML annotations handle 1-beat and multi-beat scenes", () => {
  const grid1 = computeContactSheetGrid(1);
  assert.equal(grid1.cols, 1);
  assert.equal(grid1.rows, 1);

  const grid4 = computeContactSheetGrid(4);
  assert.equal(grid4.cols, 2);
  assert.equal(grid4.rows, 2);
  assert.equal(grid4.tileWidth, 960);
  assert.equal(grid4.tileHeight, 540);
  assert.equal(grid4.footerHeight, 34);
  assert.equal(grid4.sheetWidth, 20 * 2 + 960 * 2 + 16);
  assert.equal(grid4.sheetHeight, 20 * 2 + 44 + 2 * (540 + 34) + 16);

  const grid6 = computeContactSheetGrid(6);
  assert.equal(grid6.cols, 3);
  assert.equal(grid6.rows, 2);

  const singleBeatTiming: SceneTiming = {
    scene_id: "s01",
    global_start_frame: 0,
    duration_frames: 90,
    beats: [
      {
        beat_id: "s01_b01",
        local_start_frame: 0,
        local_end_frame: 90,
        global_start_frame: 0,
        global_end_frame: 90,
        start_sample: 0,
        end_sample: 72000,
        spoken_text: "intro",
        display_text: "intro",
      },
    ],
  };
  const singleTargets = selectRepresentativeContactFrames(singleBeatTiming, [15, 86], 6);
  assert.equal(singleTargets.length, 1);
  assert.equal(singleTargets[0]!.beatId, "s01_b01");
  assert.equal(singleTargets[0]!.localFrame, 15);

  const multiBeatTiming: SceneTiming = {
    scene_id: "s02",
    global_start_frame: 90,
    duration_frames: 350,
    beats: Array.from({ length: 7 }, (_, i) => ({
      beat_id: `s02_b0${i + 1}`,
      local_start_frame: i * 50,
      local_end_frame: (i + 1) * 50,
      global_start_frame: 90 + i * 50,
      global_end_frame: 90 + (i + 1) * 50,
      start_sample: i * 40000,
      end_sample: (i + 1) * 40000,
      spoken_text: `beat ${i + 1}`,
      display_text: `beat ${i + 1}`,
    })),
  };
  const steadyFrames = multiBeatTiming.beats.map((b) => b.local_start_frame + 15);
  const multiTargets = selectRepresentativeContactFrames(multiBeatTiming, steadyFrames, 6);
  assert.equal(multiTargets.length, 6);
  assert.equal(multiTargets[0]!.globalFrame, 105);
  assert.equal(multiTargets[5]!.beatId, "s02_b06");

  const html = buildContactSheetHtml(
    "s02",
    1,
    multiTargets.map((t) => ({ ...t, imageBase64: "AAAA" })),
  );
  assert.match(html, /<strong>s02<\/strong> · attempt_1/);
  assert.match(html, /s02 · s02_b01/);
  assert.match(html, /local #15 \| global #105/);
  assert.match(html, /6 beat frame\(s\) · 3x2/);
  assert.doesNotMatch(html, /position:\s*absolute/);
});
