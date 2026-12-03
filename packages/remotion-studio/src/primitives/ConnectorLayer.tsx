import React from "react";
import { DARK_ENGINEERING_THEME_V1, type DiagramEdge } from "@repo2video/schema";
import { auditProps } from "../audit/auditProps.js";
import type { PixelRect } from "../index.js";

export interface ConnectorLayerProps {
  readonly sceneId: string;
  readonly width: number;
  readonly height: number;
  readonly rects: Record<string, PixelRect>;
  readonly edges: readonly DiagramEdge[];
  readonly activeIds: ReadonlySet<string>;
  readonly pulseProgress: number; // 0..1 within active beat
}

function buildConnectorPath(
  fromRect: PixelRect,
  toRect: PixelRect,
  isCycleBackEdge: boolean,
): { readonly pathD: string; readonly labelX: number; readonly labelY: number } {
  const fx = fromRect.x + fromRect.width / 2;
  const fy = fromRect.y + fromRect.height / 2;
  const tx = toRect.x + toRect.width / 2;
  const ty = toRect.y + toRect.height / 2;

  if (isCycleBackEdge) {
    const startX = fx;
    const startY = fromRect.y + fromRect.height;
    const endX = tx;
    const endY = toRect.y + toRect.height;
    const dropY = Math.max(startY, endY) + 44;
    return {
      pathD: `M ${startX} ${startY} C ${startX} ${dropY}, ${endX} ${dropY}, ${endX} ${endY}`,
      labelX: (startX + endX) / 2,
      labelY: dropY - 8,
    };
  }

  const dx = tx - fx;
  const dy = ty - fy;

  if (Math.abs(dx) >= Math.abs(dy)) {
    const startX = dx >= 0 ? fromRect.x + fromRect.width : fromRect.x;
    const endX = dx >= 0 ? toRect.x : toRect.x + toRect.width;
    const midX = (startX + endX) / 2;
    return {
      pathD: `M ${startX} ${fy} L ${midX} ${fy} L ${midX} ${ty} L ${endX} ${ty}`,
      labelX: midX,
      labelY: (fy + ty) / 2 - 10,
    };
  }

  const startY = dy >= 0 ? fromRect.y + fromRect.height : fromRect.y;
  const endY = dy >= 0 ? toRect.y : toRect.y + toRect.height;
  const midY = (startY + endY) / 2;
  return {
    pathD: `M ${fx} ${startY} L ${fx} ${midY} L ${tx} ${midY} L ${tx} ${endY}`,
    labelX: (fx + tx) / 2,
    labelY: midY - 10,
  };
}

export const ConnectorLayer: React.FC<ConnectorLayerProps> = ({
  sceneId,
  width,
  height,
  rects,
  edges,
  activeIds,
  pulseProgress,
}) => {
  const { colors, typography } = DARK_ENGINEERING_THEME_V1;
  const markerId = `${sceneId}_arrow`;
  const activeMarkerId = `${sceneId}_arrow_active`;

  return (
    <svg
      width={width}
      height={height}
      style={{ position: "absolute", inset: 0, overflow: "visible", pointerEvents: "none" }}
    >
      <defs>
        <marker
          id={markerId}
          viewBox="0 0 10 10"
          refX="8"
          refY="5"
          markerWidth="6"
          markerHeight="6"
          orient="auto-start-reverse"
        >
          <path d="M 0 1 L 10 5 L 0 9 z" fill={colors.accentSecondary} />
        </marker>
        <marker
          id={activeMarkerId}
          viewBox="0 0 10 10"
          refX="8"
          refY="5"
          markerWidth="7"
          markerHeight="7"
          orient="auto-start-reverse"
        >
          <path d="M 0 1 L 10 5 L 0 9 z" fill={colors.accentPrimary} />
        </marker>
      </defs>

      {edges.map((edge) => {
        const fromRect = rects[edge.from_id];
        const toRect = rects[edge.to_id];
        if (!fromRect || !toRect) {
          return null;
        }
        const isActive = activeIds.has(edge.id);
        const { pathD, labelX, labelY } = buildConnectorPath(
          fromRect,
          toRect,
          Boolean(edge.is_cycle_back_edge),
        );

        return (
          <g
            key={edge.id}
            {...auditProps(`${sceneId}_edge_${edge.id}`, "connector", "allow_connector_touch", sceneId)}
          >
            <path
              d={pathD}
              fill="none"
              stroke={isActive ? colors.accentPrimary : colors.accentSecondary}
              strokeWidth={isActive ? 3 : 2.2}
              strokeDasharray={isActive ? "8 6" : undefined}
              strokeDashoffset={isActive ? -Math.round(pulseProgress * 48) : undefined}
              markerEnd={`url(#${isActive ? activeMarkerId : markerId})`}
            />
            {edge.label ? (
              <text
                x={labelX}
                y={labelY}
                textAnchor="middle"
                fill={isActive ? colors.accentPrimary : colors.textPrimary}
                fontFamily={typography.fontMono}
                fontSize={15}
              >
                {edge.label}
              </text>
            ) : null}
          </g>
        );
      })}
    </svg>
  );
};
