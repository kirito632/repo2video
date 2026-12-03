import type { SceneTiming } from "@repo2video/schema";

export interface ContactSheetFrameTarget {
  readonly sceneId: string;
  readonly beatId: string;
  readonly localFrame: number;
  readonly globalFrame: number;
}

export interface ContactSheetTile extends ContactSheetFrameTarget {
  readonly imageBase64: string;
}

export interface ContactSheetGridSpec {
  readonly cols: number;
  readonly rows: number;
  readonly tileWidth: number;
  readonly tileHeight: number;
  readonly footerHeight: number;
  readonly headerHeight: number;
  readonly padding: number;
  readonly gap: number;
  readonly sheetWidth: number;
  readonly sheetHeight: number;
}

function escapeHtml(text: string): string {
  return text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

/**
 * Selects up to `maxFrames` representative steady-state frames across a scene's beats.
 */
export function selectRepresentativeContactFrames(
  sceneTiming: SceneTiming,
  steadyStateFrames: readonly number[],
  maxFrames: number = 6,
): ContactSheetFrameTarget[] {
  const cap = Math.max(1, maxFrames);
  const selected: ContactSheetFrameTarget[] = [];
  const usedFrames = new Set<number>();

  for (const beat of sceneTiming.beats) {
    if (selected.length >= cap) {
      break;
    }
    const candidate = steadyStateFrames.find(
      (f) => f >= beat.local_start_frame && f < beat.local_end_frame && !usedFrames.has(f),
    );
    if (candidate !== undefined) {
      usedFrames.add(candidate);
      selected.push({
        sceneId: sceneTiming.scene_id,
        beatId: beat.beat_id,
        localFrame: candidate,
        globalFrame: sceneTiming.global_start_frame + candidate,
      });
    }
  }

  if (selected.length === 0 && steadyStateFrames.length > 0) {
    const first = steadyStateFrames[0]!;
    const beat =
      sceneTiming.beats.find((b) => first >= b.local_start_frame && first < b.local_end_frame) ??
      sceneTiming.beats[0];
    selected.push({
      sceneId: sceneTiming.scene_id,
      beatId: beat?.beat_id ?? `${sceneTiming.scene_id}_b01`,
      localFrame: first,
      globalFrame: sceneTiming.global_start_frame + first,
    });
  }

  if (selected.length === 0) {
    selected.push({
      sceneId: sceneTiming.scene_id,
      beatId: sceneTiming.beats[0]?.beat_id ?? `${sceneTiming.scene_id}_b01`,
      localFrame: 0,
      globalFrame: sceneTiming.global_start_frame,
    });
  }

  return selected.slice(0, cap);
}

/**
 * Computes deterministic 1x1 / 2x1 / 2x2 / 3x2 grid dimensions for a contact sheet.
 */
export function computeContactSheetGrid(frameCount: number): ContactSheetGridSpec {
  const count = Math.max(1, frameCount);
  let cols = 3;
  let rows = 2;
  if (count === 1) {
    cols = 1;
    rows = 1;
  } else if (count === 2) {
    cols = 2;
    rows = 1;
  } else if (count <= 4) {
    cols = 2;
    rows = 2;
  }

  const tileWidth = 960;
  const tileHeight = 540;
  const footerHeight = 34;
  const headerHeight = 44;
  const padding = 20;
  const gap = 16;

  return {
    cols,
    rows,
    tileWidth,
    tileHeight,
    footerHeight,
    headerHeight,
    padding,
    gap,
    sheetWidth: padding * 2 + cols * tileWidth + (cols - 1) * gap,
    sheetHeight: padding * 2 + headerHeight + rows * (tileHeight + footerHeight) + (rows - 1) * gap,
  };
}

/**
 * Builds self-contained HTML for rendering an annotated multi-beat contact sheet in headless Chromium.
 */
export function buildContactSheetHtml(
  sceneId: string,
  attemptIndex: number,
  tiles: readonly ContactSheetTile[],
): string {
  const grid = computeContactSheetGrid(tiles.length);
  const safeSceneId = escapeHtml(sceneId);
  const cards = tiles
    .map((tile) => {
      const safeBeatId = escapeHtml(tile.beatId);
      const safeTileScene = escapeHtml(tile.sceneId);
      return `
        <div class="tile">
          <img src="data:image/png;base64,${tile.imageBase64}" alt="${safeTileScene} ${safeBeatId}" />
          <div class="watermark">
            <span class="badge">${safeTileScene} · ${safeBeatId}</span>
            <span class="frames">local #${tile.localFrame} | global #${tile.globalFrame}</span>
          </div>
        </div>
      `;
    })
    .join("\n");

  return `<!doctype html>
<html>
  <head>
    <meta charset="utf-8" />
    <style>
      * { box-sizing: border-box; margin: 0; padding: 0; }
      body {
        width: ${grid.sheetWidth}px;
        height: ${grid.sheetHeight}px;
        background: #0B0D12;
        color: #F8FAFC;
        font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
        padding: ${grid.padding}px;
      }
      .header {
        height: ${grid.headerHeight}px;
        display: flex;
        align-items: center;
        justify-content: space-between;
        padding-bottom: 12px;
        font-size: 16px;
        color: #CBD5E1;
      }
      .header strong { color: #38BDF8; }
      .grid {
        display: grid;
        grid-template-columns: repeat(${grid.cols}, ${grid.tileWidth}px);
        grid-auto-rows: ${grid.tileHeight + grid.footerHeight}px;
        gap: ${grid.gap}px;
      }
      .tile {
        display: flex;
        flex-direction: column;
        width: ${grid.tileWidth}px;
        height: ${grid.tileHeight + grid.footerHeight}px;
        border: 1px solid rgba(226, 232, 240, 0.22);
        border-radius: 8px;
        overflow: hidden;
        background: #12161F;
      }
      .tile img {
        width: ${grid.tileWidth}px;
        height: ${grid.tileHeight}px;
        object-fit: contain;
        display: block;
        flex: 0 0 ${grid.tileHeight}px;
      }
      .watermark {
        height: ${grid.footerHeight}px;
        flex: 0 0 ${grid.footerHeight}px;
        display: flex;
        justify-content: space-between;
        align-items: center;
        padding: 0 12px;
        background: #0F131C;
        border-top: 1px solid rgba(226, 232, 240, 0.16);
        font-size: 13px;
      }
      .badge { color: #38BDF8; font-weight: 600; }
      .frames { color: #CBD5E1; }
    </style>
  </head>
  <body>
    <div class="header">
      <span><strong>${safeSceneId}</strong> · attempt_${attemptIndex}</span>
      <span>${tiles.length} beat frame(s) · ${grid.cols}x${grid.rows}</span>
    </div>
    <div class="grid">
      ${cards}
    </div>
  </body>
</html>`;
}
