import React from "react";
import {
  type BeatTiming,
  DARK_ENGINEERING_THEME_V1,
  type DiagramPrimitive,
  type DiagramSlot,
} from "@repo2video/schema";
import { auditProps } from "../audit/auditProps.js";
import { computeDiagramPrimitiveRects } from "../index.js";
import { ConnectorLayer } from "./ConnectorLayer.js";

export interface DiagramSlotCanvasProps {
  readonly sceneId: string;
  readonly slot: DiagramSlot;
  readonly beats: readonly BeatTiming[];
  readonly localFrame: number;
  readonly width: number;
  readonly height: number;
}

const SLOT_PADDING_PX = 20;

export const DiagramSlotCanvas: React.FC<DiagramSlotCanvasProps> = ({
  sceneId,
  slot,
  beats,
  localFrame,
  width,
  height,
}) => {
  const { colors, typography, radiiPx, shadows } = DARK_ENGINEERING_THEME_V1;
  const innerWidth = Math.max(0, width - SLOT_PADDING_PX * 2);
  const innerHeight = Math.max(0, height - SLOT_PADDING_PX * 2);
  const rects = computeDiagramPrimitiveRects(slot, innerWidth, innerHeight);

  const activeBeat =
    beats.find((b) => localFrame >= b.local_start_frame && localFrame < b.local_end_frame) ??
    beats[0];

  const activeTargets = new Set<string>();
  const dimmedTargets = new Set<string>();

  if (activeBeat) {
    for (const action of slot.beat_actions) {
      if (action.beat_id === activeBeat.beat_id) {
        if (action.effect === "dim") {
          action.target_ids.forEach((id) => dimmedTargets.add(id));
        } else {
          action.target_ids.forEach((id) => activeTargets.add(id));
        }
      }
    }
  }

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
    <div
      style={{
        width,
        height,
        position: "relative",
        backgroundColor: colors.bgSurface,
        border: `1px solid ${colors.borderHairline}`,
        borderRadius: radiiPx.lg,
        padding: SLOT_PADDING_PX,
        boxSizing: "border-box",
      }}
    >
      <div style={{ position: "relative", width: innerWidth, height: innerHeight }}>
        <ConnectorLayer
          sceneId={sceneId}
          width={innerWidth}
          height={innerHeight}
          rects={rects}
          edges={slot.edges ?? []}
          activeIds={activeTargets}
          pulseProgress={pulseProgress}
        />

        {slot.primitives.map((prim: DiagramPrimitive) => {
          const rect = rects[prim.id];
          if (!rect) {
            return null;
          }
          const isActive = activeTargets.has(prim.id);
          const isDimmed = dimmedTargets.has(prim.id);

          return (
            <div
              key={prim.id}
              {...auditProps(`${sceneId}_prim_${prim.id}`, "diagram_node", "strict_no_overlap", sceneId)}
              style={{
                position: "absolute",
                left: rect.x,
                top: rect.y,
                width: rect.width,
                height: rect.height,
                backgroundColor: isActive ? colors.bgElevated : colors.bgCanvas,
                border: `1.5px solid ${isActive ? colors.borderFocus : colors.borderStrong}`,
                borderRadius: prim.kind === "data_packet" ? radiiPx.pill : radiiPx.md,
                padding: "12px 16px",
                boxSizing: "border-box",
                display: "flex",
                flexDirection: "column",
                justifyContent: "center",
                gap: 6,
                opacity: isDimmed ? 0.42 : 1,
                boxShadow: isActive ? shadows.elevatedCallout : shadows.cardSubtle,
                overflow: "hidden",
              }}
            >
              <div
                style={{
                  fontFamily: typography.fontMono,
                  fontSize: 13,
                  color: isActive ? colors.accentPrimary : colors.textMuted,
                  textTransform: "uppercase",
                  letterSpacing: typography.letterSpacing.capsBadge,
                }}
              >
                {prim.kind.replace("_", " ")}
              </div>
              <div
                style={{
                  fontFamily: typography.fontSans,
                  fontSize: 17,
                  fontWeight: 600,
                  color: colors.textPrimary,
                  lineHeight: 1.25,
                  display: "-webkit-box",
                  WebkitLineClamp: 2,
                  WebkitBoxOrient: "vertical",
                  overflow: "hidden",
                  overflowWrap: "anywhere",
                }}
              >
                {prim.label}
              </div>
              {prim.sublabel ? (
                <div
                  style={{
                    fontFamily: typography.fontSans,
                    fontSize: 14,
                    color: colors.textSecondary,
                    lineHeight: 1.35,
                    overflowWrap: "anywhere",
                  }}
                >
                  {prim.sublabel}
                </div>
              ) : null}
              {prim.items && prim.items.length > 0 ? (
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 4 }}>
                  {prim.items.map((item, idx) => (
                    <span
                      key={idx}
                      style={{
                        fontFamily: typography.fontMono,
                        fontSize: 13,
                        color: colors.textSecondary,
                        backgroundColor: colors.bgSurface,
                        border: `1px solid ${colors.borderHairline}`,
                        borderRadius: radiiPx.sm,
                        padding: "2px 8px",
                      }}
                    >
                      {item}
                    </span>
                  ))}
                </div>
              ) : null}
            </div>
          );
        })}
      </div>
    </div>
  );
};
