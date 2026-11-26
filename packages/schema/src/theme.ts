/**
 * Typography-first Dark Engineering Design System (`dark_engineering_v1`).
 *
 * Principle: Visual authority comes from typographic scale, generous whitespace,
 * crisp information hierarchy, and restrained physical motion — NOT cheap neon glow.
 */

export const VIDEO_SPEC = {
  width: 1920,
  height: 1080,
  fps: 30,
  safeZone: {
    minX: 72,
    maxX: 1848,
    minY: 56,
    maxY: 1024,
    tolerancePx: 2,
  },
  grid: {
    cols: 12,
    rows: 8,
    gapPx: 20,
  },
} as const;

export const DARK_ENGINEERING_THEME_V1 = {
  id: "dark_engineering_v1",
  colors: {
    bgCanvas: "#0B0D12",
    bgSurface: "#12161F",
    bgElevated: "#181E2A",
    bgCodeLineHighlight: "rgba(56, 189, 248, 0.11)",
    borderHairline: "rgba(226, 232, 240, 0.09)",
    borderStrong: "rgba(226, 232, 240, 0.22)",
    borderFocus: "#38BDF8",
    textPrimary: "#F8FAFC",      // Contrast > 15:1 on bgCanvas
    textSecondary: "#CBD5E1",    // Contrast > 10:1 on bgSurface
    textMuted: "#64748B",
    badgeVerifiedBg: "rgba(16, 185, 129, 0.14)",
    badgeVerifiedText: "#34D399",
    badgeClaimedBg: "rgba(245, 158, 11, 0.14)",
    badgeClaimedText: "#FBBF24",
    accentPrimary: "#38BDF8",
    accentSecondary: "#94A3B8",
  },
  typography: {
    fontSans: "'Inter', 'Noto Sans SC', system-ui, -apple-system, sans-serif",
    fontMono: "'JetBrains Mono', 'Fira Code', ui-monospace, SFMono-Regular, monospace",
    // Modular 1.25 Major Third scale calibrated for 1080p viewing distance
    scalePx: {
      heroDisplay: 68,
      sceneHeading: 44,
      cardTitle: 28,
      body: 24,
      code: 21,
      caption: 26,
      microBadge: 16,
    },
    lineHeight: {
      tight: 1.18,
      heading: 1.28,
      body: 1.52,
      code: 1.58,
    },
    letterSpacing: {
      display: "-0.025em",
      heading: "-0.015em",
      normal: "0em",
      capsBadge: "0.06em",
    },
  },
  spacingPx: {
    xs: 8,
    sm: 16,
    md: 24,
    lg: 36,
    xl: 56,
    sectionGap: 44,
  },
  radiiPx: {
    sm: 8,
    md: 12,
    lg: 16,
    pill: 999,
  },
  shadows: {
    cardSubtle: "0 1px 2px rgba(0, 0, 0, 0.45), 0 8px 24px rgba(0, 0, 0, 0.28)",
    elevatedCallout: "0 4px 12px rgba(0, 0, 0, 0.55), 0 16px 36px rgba(0, 0, 0, 0.38)",
  },
  motion: {
    springs: {
      crispEnter: { damping: 24, stiffness: 210, mass: 0.85 },
      spotlightPan: { damping: 28, stiffness: 150, mass: 1.0 },
    },
    easingCss: {
      standardOut: "cubic-bezier(0.22, 1, 0.36, 1)",
      subtleInOut: "cubic-bezier(0.4, 0, 0.2, 1)",
    },
    cadenceFrames: {
      sceneLeadIn: 10,
      beatTransitionDuration: 12,
      sceneCrossfadeOverlap: 12,
    },
  },
} as const;
