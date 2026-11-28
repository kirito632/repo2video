import React from "react";
import { useCurrentFrame } from "remotion";
import {
  type BeatTiming,
  DARK_ENGINEERING_THEME_V1,
  type TopologyFlowSceneSpec,
} from "@repo2video/schema";
import { auditProps } from "../audit/auditProps.js";
import type { PixelRect } from "../index.js";
import { ConnectorLayer } from "../primitives/ConnectorLayer.js";

export interface TopologyFlowSceneProps {
  readonly spec: TopologyFlowSceneSpec;
  readonly beats: readonly BeatTiming[];
}

export const TopologyFlowScene: React.FC<TopologyFlowSceneProps> = ({ spec, beats }) => {
  const localFrame = useCurrentFrame();
  const { colors, typography, spacingPx, radiiPx, shadows } = DARK_ENGINEERING_THEME_V1;

  const activeBeat =
    beats.find((b) => localFrame >= b.local_start_frame && localFrame < b.local_end_frame) ??
    beats[0];

  const activeHighlight =
    spec.beat_highlights.find((h) => h.beat_id === activeBeat?.beat_id) ??
    spec.beat_highlights[0];

  const activeNodeSet = new Set(activeHighlight?.active_node_ids ?? []);
  const pulseEdgeSet = new Set(activeHighlight?.pulse_edge_ids ?? []);

  // Deterministic layered column layout inside 1776px stage (~655px remaining height budget)
  const canvasW = 1776;
  const canvasH = spec.heading.length > 36 ? 560 : 610;
  const nodesByLayer = new Map<number, typeof spec.nodes[number][]>();
  for (const node of spec.nodes) {
    const arr = nodesByLayer.get(node.layer) ?? [];
    arr.push(node);
    nodesByLayer.set(node.layer, arr);
  }
  const layerKeys = Array.from(nodesByLayer.keys()).sort((a, b) => a - b);
  const colGap = 72;
  const colWidth = Math.floor((canvasW - colGap * (layerKeys.length - 1)) / Math.max(1, layerKeys.length));

  const rects: Record<string, PixelRect> = {};
  layerKeys.forEach((layerKey, colIdx) => {
    const colNodes = nodesByLayer.get(layerKey) ?? [];
    const rowGap = 28;
    const nodeH = Math.min(168, Math.floor((canvasH - rowGap * (colNodes.length - 1)) / Math.max(1, colNodes.length)));
    const totalColH = colNodes.length * nodeH + (colNodes.length - 1) * rowGap;
    const startY = Math.floor((canvasH - totalColH) / 2);

    colNodes.forEach((node, rowIdx) => {
      rects[node.id] = {
        x: colIdx * (colWidth + colGap),
        y: startY + rowIdx * (nodeH + rowGap),
        width: colWidth,
        height: nodeH,
      };
    });
  });

  const pulseProgress = activeBeat
    ? Math.max(
        0,
        Math.min(
          1,
          (localFrame - activeBeat.local_start_frame) /
            Math.max(1, activeBeat.local_end_frame - activeBeat.local_start_frame),
        ),
      )
    : 0;

  return (
    <div style={{ height: "100%", display: "flex", flexDirection: "column", gap: spacingPx.md }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
        <h2
          {...auditProps(`${spec.scene_id}_heading`, "content_card", "strict_no_overlap", spec.scene_id)}
          style={{
            margin: 0,
            fontSize: typography.scalePx.sceneHeading,
            lineHeight: typography.lineHeight.heading,
            letterSpacing: typography.letterSpacing.heading,
          }}
        >
          {spec.heading}
        </h2>
        {activeHighlight?.caption_note ? (
          <span
            {...auditProps(`${spec.scene_id}_note`, "content_card", "strict_no_overlap", spec.scene_id)}
            style={{
              fontFamily: typography.fontMono,
              fontSize: 18,
              color: colors.accentPrimary,
            }}
          >
            {activeHighlight.caption_note}
          </span>
        ) : null}
      </div>

      <div style={{ flex: 1, minHeight: 0, display: "flex", alignItems: "center" }}>
        <div style={{ position: "relative", width: canvasW, height: canvasH }}>
        <ConnectorLayer
          sceneId={spec.scene_id}
          width={canvasW}
          height={canvasH}
          rects={rects}
          edges={spec.edges}
          activeIds={pulseEdgeSet}
          pulseProgress={pulseProgress}
        />

        {spec.nodes.map((node) => {
          const rect = rects[node.id];
          if (!rect) {
            return null;
          }
          const isActive = activeNodeSet.has(node.id);
          return (
            <div
              key={node.id}
              {...auditProps(`${spec.scene_id}_node_${node.id}`, "diagram_node", "strict_no_overlap", spec.scene_id)}
              style={{
                position: "absolute",
                left: rect.x,
                top: rect.y,
                width: rect.width,
                height: rect.height,
                backgroundColor: isActive ? colors.bgElevated : colors.bgSurface,
                border: `1.5px solid ${isActive ? colors.borderFocus : colors.borderStrong}`,
                borderRadius: radiiPx.md,
                padding: spacingPx.md,
                boxSizing: "border-box",
                display: "flex",
                flexDirection: "column",
                justifyContent: "center",
                gap: 6,
                overflow: "hidden",
                boxShadow: isActive ? shadows.elevatedCallout : shadows.cardSubtle,
              }}
            >
              <div
                style={{
                  fontSize: typography.scalePx.cardTitle,
                  fontWeight: 600,
                  color: colors.textPrimary,
                  lineHeight: typography.lineHeight.tight,
                  overflowWrap: "anywhere",
                }}
              >
                {node.label}
              </div>
              {node.subtitle ? (
                <div
                  style={{
                    fontFamily: typography.fontMono,
                    fontSize: 16,
                    color: colors.textSecondary,
                  }}
                >
                  {node.subtitle}
                </div>
              ) : null}
            </div>
          );
        })}
        </div>
      </div>
    </div>
  );
};
