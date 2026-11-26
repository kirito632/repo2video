import assert from "node:assert/strict";
import test from "node:test";
import { type AuditElementSnapshot, evaluateFrameGeometry } from "../src/audit/domGeometryAudit.ts";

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
