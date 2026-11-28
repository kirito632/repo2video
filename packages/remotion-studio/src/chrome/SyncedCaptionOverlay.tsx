import React from "react";
import { type BeatTiming, DARK_ENGINEERING_THEME_V1, VIDEO_SPEC } from "@repo2video/schema";
import { auditProps } from "../audit/auditProps.js";

export const CAPTION_MAX_HEIGHT_PX = 148;

export interface SyncedCaptionOverlayProps {
  readonly sceneId: string;
  readonly beats: readonly BeatTiming[];
  readonly localFrame: number;
}

function highlightEmphasisTokens(
  text: string,
  tokens: readonly string[],
  accentColor: string,
): React.ReactNode {
  if (!tokens.length) {
    return text;
  }
  const escaped = tokens
    .filter((t) => t.trim().length > 0)
    .map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  if (!escaped.length) {
    return text;
  }
  const regex = new RegExp(`(${escaped.join("|")})`, "g");
  const parts = text.split(regex);
  return parts.map((part, idx) =>
    tokens.includes(part) ? (
      <span key={idx} style={{ color: accentColor, fontWeight: 600 }}>
        {part}
      </span>
    ) : (
      <React.Fragment key={idx}>{part}</React.Fragment>
    ),
  );
}

export const SyncedCaptionOverlay: React.FC<SyncedCaptionOverlayProps> = ({
  sceneId,
  beats,
  localFrame,
}) => {
  const { colors, typography, radiiPx, spacingPx } = DARK_ENGINEERING_THEME_V1;
  const { safeZone } = VIDEO_SPEC;

  const activeBeat =
    beats.find((b) => localFrame >= b.local_start_frame && localFrame < b.local_end_frame) ??
    null;

  if (!activeBeat) {
    return null;
  }

  return (
    <div
      style={{
        position: "absolute",
        left: safeZone.minX,
        right: VIDEO_SPEC.width - safeZone.maxX,
        bottom: VIDEO_SPEC.height - safeZone.maxY,
        display: "flex",
        justifyContent: "center",
        pointerEvents: "none",
      }}
    >
      <div
        {...auditProps(`${sceneId}_caption_${activeBeat.beat_id}`, "caption", "strict_no_overlap", sceneId)}
        style={{
          maxWidth: 1480,
          maxHeight: CAPTION_MAX_HEIGHT_PX,
          overflow: "hidden",
          boxSizing: "border-box",
          backgroundColor: "rgba(18, 22, 31, 0.92)",
          border: `1px solid ${colors.borderStrong}`,
          borderRadius: radiiPx.md,
          padding: `${spacingPx.sm}px ${spacingPx.lg}px`,
          fontFamily: typography.fontSans,
          fontSize: typography.scalePx.caption,
          lineHeight: typography.lineHeight.heading,
          color: colors.textPrimary,
          textAlign: "center",
          boxShadow: DARK_ENGINEERING_THEME_V1.shadows.elevatedCallout,
        }}
      >
        <div
          style={{
            display: "-webkit-box",
            WebkitLineClamp: 2,
            WebkitBoxOrient: "vertical",
            overflow: "hidden",
            overflowWrap: "anywhere",
          }}
        >
          {highlightEmphasisTokens(
            activeBeat.display_text,
            activeBeat.emphasis_tokens ?? [],
            colors.accentPrimary,
          )}
        </div>
      </div>
    </div>
  );
};
