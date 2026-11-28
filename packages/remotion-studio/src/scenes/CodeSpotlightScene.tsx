import React from "react";
import { useCurrentFrame } from "remotion";
import {
  type BeatTiming,
  type CodeSpotlightSceneSpec,
  DARK_ENGINEERING_THEME_V1,
  type VerifiedFact,
} from "@repo2video/schema";
import { auditProps } from "../audit/auditProps.js";
import { computeCodeWindowRange } from "../index.js";

export const CODE_SPOTLIGHT_MAX_LINES = 14;

export interface CodeSpotlightSceneProps {
  readonly spec: CodeSpotlightSceneSpec;
  readonly primaryFact: VerifiedFact;
  readonly beats: readonly BeatTiming[];
}

export const CodeSpotlightScene: React.FC<CodeSpotlightSceneProps> = ({
  spec,
  primaryFact,
  beats,
}) => {
  const localFrame = useCurrentFrame();
  const { colors, typography, spacingPx, radiiPx, shadows } = DARK_ENGINEERING_THEME_V1;

  const activeBeat =
    beats.find((b) => localFrame >= b.local_start_frame && localFrame < b.local_end_frame) ??
    beats[0];

  const activeStep =
    spec.focus_steps.find((step) => step.beat_id === activeBeat?.beat_id) ??
    spec.focus_steps[0];

  const codeLines = primaryFact.evidence.verbatim_snippet.split("\n");
  const baseLineNo = primaryFact.evidence.start_line;
  const { startIdx, endIdx } = computeCodeWindowRange(
    codeLines.length,
    baseLineNo,
    CODE_SPOTLIGHT_MAX_LINES,
    activeStep?.focus_start_line,
    activeStep?.focus_end_line,
  );
  const visibleLines = codeLines.slice(startIdx, endIdx);
  const isVerified = primaryFact.claim_status === "verified";

  return (
    <div style={{ height: "100%", display: "flex", flexDirection: "column", gap: spacingPx.md }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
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

        <div
          {...auditProps(`${spec.scene_id}_evidence_badge`, "content_card", "strict_no_overlap", spec.scene_id)}
          style={{
            fontFamily: typography.fontMono,
            fontSize: typography.scalePx.microBadge,
            padding: "6px 14px",
            borderRadius: radiiPx.pill,
            backgroundColor: isVerified ? colors.badgeVerifiedBg : colors.badgeClaimedBg,
            color: isVerified ? colors.badgeVerifiedText : colors.badgeClaimedText,
            border: `1px solid ${isVerified ? colors.badgeVerifiedText : colors.badgeClaimedText}`,
          }}
        >
          {isVerified ? "VERIFIED" : "AUTHOR CLAIMED"} · {primaryFact.evidence.posix_path}:
          {primaryFact.evidence.start_line}-{primaryFact.evidence.end_line}
        </div>
      </div>

      <div style={{ flex: 1, minHeight: 0, display: "flex", gap: spacingPx.lg }}>
        {/* Left/Main Verbatim Code Window */}
        <div
          {...auditProps(`${spec.scene_id}_code_win`, "code_block", "strict_no_overlap", spec.scene_id)}
          style={{
            flex: 2,
            backgroundColor: colors.bgSurface,
            border: `1px solid ${colors.borderStrong}`,
            borderRadius: radiiPx.lg,
            padding: spacingPx.md,
            overflow: "hidden",
            fontFamily: typography.fontMono,
            fontSize: typography.scalePx.code,
            lineHeight: typography.lineHeight.code,
            boxShadow: shadows.cardSubtle,
          }}
        >
          {visibleLines.map((lineText, idx) => {
            const lineNo = baseLineNo + startIdx + idx;
            const inFocus =
              activeStep !== undefined &&
              lineNo >= activeStep.focus_start_line &&
              lineNo <= activeStep.focus_end_line;

            return (
              <div
                key={lineNo}
                style={{
                  display: "flex",
                  gap: 16,
                  padding: "2px 10px",
                  borderRadius: 6,
                  backgroundColor: inFocus ? colors.bgCodeLineHighlight : "transparent",
                  opacity: inFocus ? 1 : 0.48,
                }}
              >
                <span style={{ color: colors.textMuted, minWidth: 44, textAlign: "right" }}>
                  {lineNo}
                </span>
                <span style={{ color: colors.textPrimary, whiteSpace: "pre" }}>{lineText || " "}</span>
              </div>
            );
          })}
        </div>

        {/* Right Callout & SHA-256 Digest Card */}
        <div style={{ flex: 1, display: "flex", flexDirection: "column", gap: spacingPx.md }}>
          {activeStep ? (
            <div
              {...auditProps(`${spec.scene_id}_callout`, "content_card", "strict_no_overlap", spec.scene_id)}
              style={{
                backgroundColor: colors.bgElevated,
                border: `1.5px solid ${colors.borderFocus}`,
                borderRadius: radiiPx.md,
                padding: spacingPx.md,
                boxShadow: shadows.elevatedCallout,
              }}
            >
              <div
                style={{
                  fontFamily: typography.fontMono,
                  fontSize: 15,
                  color: colors.accentPrimary,
                  marginBottom: 10,
                }}
              >
                FOCUS L{activeStep.focus_start_line}–L{activeStep.focus_end_line}
              </div>
              <div style={{ fontSize: typography.scalePx.body, lineHeight: typography.lineHeight.body }}>
                {activeStep.callout}
              </div>
            </div>
          ) : null}

          <div
            {...auditProps(`${spec.scene_id}_sha_card`, "content_card", "strict_no_overlap", spec.scene_id)}
            style={{
              backgroundColor: colors.bgSurface,
              border: `1px solid ${colors.borderHairline}`,
              borderRadius: radiiPx.md,
              padding: spacingPx.md,
              fontFamily: typography.fontMono,
              fontSize: 15,
              color: colors.textSecondary,
              lineHeight: typography.lineHeight.body,
            }}
          >
            <div style={{ color: colors.textMuted, marginBottom: 6 }}>RAW BYTES SHA-256</div>
            <div>{primaryFact.evidence.raw_bytes_sha256.slice(0, 24)}…</div>
          </div>
        </div>
      </div>
    </div>
  );
};
