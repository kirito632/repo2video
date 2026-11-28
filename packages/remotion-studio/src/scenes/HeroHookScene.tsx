import React from "react";
import { interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { DARK_ENGINEERING_THEME_V1, type HeroHookSceneSpec } from "@repo2video/schema";
import { auditProps } from "../audit/auditProps.js";

export interface HeroHookSceneProps {
  readonly spec: HeroHookSceneSpec;
}

export const HeroHookScene: React.FC<HeroHookSceneProps> = ({ spec }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const { colors, typography, spacingPx, radiiPx, motion, shadows } = DARK_ENGINEERING_THEME_V1;

  const enter = spring({
    frame,
    fps,
    config: motion.springs.crispEnter,
  });
  const translateY = interpolate(enter, [0, 1], [24, 0]);
  const opacity = interpolate(enter, [0, 1], [0, 1]);

  return (
    <div
      style={{
        height: "100%",
        display: "flex",
        flexDirection: "column",
        justifyContent: "center",
        gap: spacingPx.md,
        transform: `translateY(${translateY}px)`,
        opacity,
      }}
    >
      <div style={{ display: "flex", gap: spacingPx.sm, flexWrap: "wrap" }}>
        {spec.badges.map((badge, idx) => (
          <div
            key={idx}
            {...auditProps(`${spec.scene_id}_badge_${idx}`, "content_card", "strict_no_overlap", spec.scene_id)}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 10,
              padding: "8px 16px",
              backgroundColor: colors.bgSurface,
              border: `1px solid ${colors.borderStrong}`,
              borderRadius: radiiPx.pill,
              fontFamily: typography.fontMono,
              fontSize: typography.scalePx.microBadge,
            }}
          >
            <span style={{ color: colors.textMuted }}>{badge.label}</span>
            <span style={{ color: colors.accentPrimary, fontWeight: 600 }}>{badge.value}</span>
          </div>
        ))}
      </div>

      <h1
        {...auditProps(`${spec.scene_id}_title`, "content_card", "strict_no_overlap", spec.scene_id)}
        style={{
          margin: 0,
          paddingBottom: 6,
          boxSizing: "border-box",
          fontSize: typography.scalePx.heroDisplay,
          lineHeight: 1.32,
          letterSpacing: typography.letterSpacing.display,
          color: colors.textPrimary,
          fontWeight: 700,
        }}
      >
        {spec.repo_title}
      </h1>

      <p
        {...auditProps(`${spec.scene_id}_tagline`, "content_card", "strict_no_overlap", spec.scene_id)}
        style={{
          margin: 0,
          maxWidth: 1280,
          fontSize: typography.scalePx.cardTitle,
          lineHeight: typography.lineHeight.heading,
          color: colors.textSecondary,
        }}
      >
        {spec.tagline}
      </p>

      <div style={{ display: "flex", gap: spacingPx.md, marginTop: spacingPx.sm }}>
        {spec.pain_points.map((point, idx) => (
          <div
            key={idx}
            {...auditProps(`${spec.scene_id}_pain_${idx}`, "content_card", "strict_no_overlap", spec.scene_id)}
            style={{
              flex: 1,
              backgroundColor: colors.bgSurface,
              border: `1px solid ${colors.borderHairline}`,
              borderRadius: radiiPx.md,
              padding: spacingPx.md,
              fontSize: typography.scalePx.body,
              lineHeight: typography.lineHeight.body,
              color: colors.textPrimary,
              boxShadow: shadows.cardSubtle,
            }}
          >
            <span
              style={{
                display: "block",
                fontFamily: typography.fontMono,
                fontSize: 14,
                color: colors.accentPrimary,
                marginBottom: 8,
              }}
            >
              0{idx + 1}
            </span>
            {point}
          </div>
        ))}
      </div>
    </div>
  );
};
