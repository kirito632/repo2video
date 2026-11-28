import React from "react";
import { DARK_ENGINEERING_THEME_V1, VIDEO_SPEC } from "@repo2video/schema";
import { auditProps } from "../audit/auditProps.js";

export const CAPTION_RESERVED_HEIGHT_PX = 176;

export interface VideoCanvasProps {
  readonly sceneId: string;
  readonly repoName: string;
  readonly sectionLabel: string;
  readonly children: React.ReactNode;
}

export const VideoCanvas: React.FC<VideoCanvasProps> = ({
  sceneId,
  repoName,
  sectionLabel,
  children,
}) => {
  const { colors, typography, spacingPx } = DARK_ENGINEERING_THEME_V1;
  const { safeZone } = VIDEO_SPEC;

  return (
    <div
      style={{
        width: VIDEO_SPEC.width,
        height: VIDEO_SPEC.height,
        backgroundColor: colors.bgCanvas,
        color: colors.textPrimary,
        fontFamily: typography.fontSans,
        position: "relative",
        overflow: "hidden",
      }}
    >
      {/* Subtle engineering dot/hairline grid background */}
      <div
        {...auditProps(`${sceneId}_bg_grid`, "background", "overlay_exempt", sceneId)}
        style={{
          position: "absolute",
          inset: 0,
          backgroundImage: `radial-gradient(${colors.borderHairline} 1px, transparent 1px)`,
          backgroundSize: "32px 32px",
          opacity: 0.7,
          pointerEvents: "none",
        }}
      />

      {/* Safe-Zone Inner Content Stage (reserved bottom 176px for synced captions, max y <= 848px) */}
      <div
        style={{
          position: "absolute",
          left: safeZone.minX,
          top: safeZone.minY,
          width: safeZone.maxX - safeZone.minX,
          height: safeZone.maxY - safeZone.minY - CAPTION_RESERVED_HEIGHT_PX,
          display: "flex",
          flexDirection: "column",
        }}
      >
        {/* Top Metadata Bar */}
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            marginBottom: spacingPx.md,
            paddingBottom: spacingPx.xs,
            borderBottom: `1px solid ${colors.borderHairline}`,
          }}
        >
          <span
            {...auditProps(`${sceneId}_repo_badge`, "decorative", "strict_no_overlap", sceneId)}
            style={{
              fontFamily: typography.fontMono,
              fontSize: typography.scalePx.microBadge,
              color: colors.textSecondary,
              letterSpacing: typography.letterSpacing.capsBadge,
              textTransform: "uppercase",
            }}
          >
            {repoName}
          </span>
          <span
            {...auditProps(`${sceneId}_section_badge`, "decorative", "strict_no_overlap", sceneId)}
            style={{
              fontFamily: typography.fontMono,
              fontSize: typography.scalePx.microBadge,
              color: colors.accentPrimary,
              letterSpacing: typography.letterSpacing.capsBadge,
              textTransform: "uppercase",
            }}
          >
            {sectionLabel}
          </span>
        </div>

        {/* Main Scene Body */}
        <div style={{ flex: 1, minHeight: 0, position: "relative" }}>{children}</div>
      </div>
    </div>
  );
};
