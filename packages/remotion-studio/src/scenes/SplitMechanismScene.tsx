import React from "react";
import { useCurrentFrame } from "remotion";
import {
  type BeatTiming,
  DARK_ENGINEERING_THEME_V1,
  type SplitMechanismSceneSpec,
  type VerifiedFact,
} from "@repo2video/schema";
import { auditProps } from "../audit/auditProps.js";
import { computeCodeWindowRange } from "../index.js";
import { DiagramSlotCanvas } from "../primitives/DiagramSlotCanvas.js";

export const SPLIT_MECHANISM_MAX_LINES = 10;

export interface SplitMechanismSceneProps {
  readonly spec: SplitMechanismSceneSpec;
  readonly primaryFact: VerifiedFact;
  readonly beats: readonly BeatTiming[];
}

export const SplitMechanismScene: React.FC<SplitMechanismSceneProps> = ({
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
    SPLIT_MECHANISM_MAX_LINES,
    activeStep?.focus_start_line,
    activeStep?.focus_end_line,
  );
  const visibleLines = codeLines.slice(startIdx, endIdx);
  const diagramHeight = spec.heading.length > 36 ? 560 : 610;

  return (
    <div style={{ height: "100%", display: "flex", flexDirection: "column", gap: spacingPx.md }}>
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
        <span
          {...auditProps(`${spec.scene_id}_path`, "decorative", "strict_no_overlap", spec.scene_id)}
          style={{
            fontFamily: typography.fontMono,
            fontSize: 16,
            color: colors.textSecondary,
          }}
        >
          {primaryFact.evidence.posix_path}:{primaryFact.evidence.start_line}-{primaryFact.evidence.end_line}
        </span>
      </div>

      <div style={{ flex: 1, minHeight: 0, display: "flex", gap: spacingPx.lg, alignItems: "stretch" }}>
        {/* Left: Compact Code Spotlight */}
        <div
          {...auditProps(`${spec.scene_id}_code_panel`, "code_block", "strict_no_overlap", spec.scene_id)}
          style={{
            width: 800,
            backgroundColor: colors.bgSurface,
            border: `1px solid ${colors.borderStrong}`,
            borderRadius: radiiPx.lg,
            padding: spacingPx.md,
            boxSizing: "border-box",
            display: "flex",
            flexDirection: "column",
            justifyContent: "space-between",
            boxShadow: shadows.cardSubtle,
            overflow: "hidden",
          }}
        >
          <div style={{ fontFamily: typography.fontMono, fontSize: 19, lineHeight: typography.lineHeight.code }}>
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
                    gap: 12,
                    padding: "2px 8px",
                    borderRadius: 6,
                    backgroundColor: inFocus ? colors.bgCodeLineHighlight : "transparent",
                    opacity: inFocus ? 1 : 0.45,
                  }}
                >
                  <span style={{ color: colors.textMuted, minWidth: 38, textAlign: "right" }}>
                    {lineNo}
                  </span>
                  <span style={{ color: colors.textPrimary, whiteSpace: "pre" }}>{lineText || " "}</span>
                </div>
              );
            })}
          </div>

          {activeStep ? (
            <div
              {...auditProps(`${spec.scene_id}_callout`, "content_card", "strict_no_overlap", spec.scene_id)}
              style={{
                marginTop: spacingPx.sm,
                padding: "10px 14px",
                backgroundColor: colors.bgElevated,
                borderLeft: `3px solid ${colors.accentPrimary}`,
                borderRadius: radiiPx.sm,
                fontSize: 20,
                color: colors.textPrimary,
              }}
            >
              {activeStep.callout}
            </div>
          ) : null}
        </div>

        {/* Right: Two-Layer DiagramSlot */}
        <div style={{ flex: 1, minHeight: 0, display: "flex", alignItems: "center" }}>
          <DiagramSlotCanvas
            sceneId={spec.scene_id}
            slot={spec.diagram_slot}
            beats={beats}
            localFrame={localFrame}
            width={940}
            height={diagramHeight}
          />
        </div>
      </div>
    </div>
  );
};
