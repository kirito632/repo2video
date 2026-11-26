import React from "react";
import { DARK_ENGINEERING_THEME_V1, type OutroSummarySceneSpec } from "@repo2video/schema";
import { auditProps } from "../audit/auditProps.js";

export interface OutroSummarySceneProps {
  readonly spec: OutroSummarySceneSpec;
}

export const OutroSummaryScene: React.FC<OutroSummarySceneProps> = ({ spec }) => {
  const { colors, typography, spacingPx, radiiPx, shadows } = DARK_ENGINEERING_THEME_V1;

  return (
    <div
      style={{
        height: "100%",
        display: "flex",
        flexDirection: "column",
        justifyContent: "center",
        gap: spacingPx.lg,
      }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <h2
          {...auditProps(`${spec.scene_id}_heading`, "content_card", "strict_no_overlap", spec.scene_id)}
          style={{
            margin: 0,
            fontSize: typography.scalePx.sceneHeading,
            lineHeight: typography.lineHeight.heading,
          }}
        >
          {spec.heading}
        </h2>
        <div
          {...auditProps(`${spec.scene_id}_audit_stat`, "content_card", "strict_no_overlap", spec.scene_id)}
          style={{
            fontFamily: typography.fontMono,
            fontSize: 16,
            color: colors.badgeVerifiedText,
            backgroundColor: colors.badgeVerifiedBg,
            padding: "8px 16px",
            borderRadius: radiiPx.pill,
          }}
        >
          {spec.verified_fact_count} VERIFIED FACTS · {spec.commit_sha.slice(0, 10)}
        </div>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: spacingPx.md }}>
        {spec.takeaways.map((item, idx) => (
          <div
            key={idx}
            {...auditProps(`${spec.scene_id}_takeaway_${idx}`, "content_card", "strict_no_overlap", spec.scene_id)}
            style={{
              backgroundColor: colors.bgSurface,
              border: `1px solid ${colors.borderStrong}`,
              borderRadius: radiiPx.md,
              padding: spacingPx.md,
              boxShadow: shadows.cardSubtle,
              display: "flex",
              flexDirection: "column",
              gap: 8,
            }}
          >
            <div style={{ fontSize: typography.scalePx.cardTitle, fontWeight: 600 }}>
              {item.title}
            </div>
            <div
              style={{
                fontSize: typography.scalePx.body,
                color: colors.textSecondary,
                lineHeight: typography.lineHeight.body,
              }}
            >
              {item.detail}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
};
