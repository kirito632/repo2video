import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { bundle as bundleProject } from "@remotion/bundler";
import { openBrowser, renderStill, selectComposition } from "@remotion/renderer";
import type { GateACheckOutput, GateDiagnostic, RenderBundle } from "@repo2video/schema";
import {
  buildContactSheetHtml,
  type ContactSheetTile,
  computeContactSheetGrid,
  selectRepresentativeContactFrames,
} from "../src/audit/contactSheet.js";
import { type AuditElementSnapshot, evaluateFrameGeometry } from "../src/audit/domGeometryAudit.js";
import { computeGateASamplePlan } from "../src/index.js";

interface VerifyCliArgs {
  readonly bundlePath: string;
  readonly sceneIds: string[];
  readonly attemptIndex: number;
  readonly sheetsDir: string;
  readonly outPath: string;
  readonly serveUrl?: string;
  readonly bundleCacheDir?: string;
  readonly audioPath?: string;
}

function parseArgs(argv: string[]): VerifyCliArgs {
  let bundlePath = "";
  let sceneIds: string[] = [];
  let attemptIndex = 0;
  let sheetsDir = "";
  let outPath = "";
  let serveUrl: string | undefined;
  let bundleCacheDir: string | undefined;
  let audioPath: string | undefined;

  for (let i = 0; i < argv.length; i += 1) {
    const flag = argv[i];
    if (flag === "--bundle" && argv[i + 1]) {
      bundlePath = path.resolve(argv[++i]!);
    } else if (flag === "--scenes" && argv[i + 1]) {
      sceneIds = argv[++i]!.split(",").map((s) => s.trim()).filter(Boolean);
    } else if (flag === "--attempt" && argv[i + 1]) {
      attemptIndex = Number(argv[++i]!);
    } else if (flag === "--sheets-dir" && argv[i + 1]) {
      sheetsDir = path.resolve(argv[++i]!);
    } else if (flag === "--out" && argv[i + 1]) {
      outPath = path.resolve(argv[++i]!);
    } else if (flag === "--serve-url" && argv[i + 1]) {
      serveUrl = argv[++i]!;
    } else if (flag === "--bundle-cache-dir" && argv[i + 1]) {
      bundleCacheDir = path.resolve(argv[++i]!);
    } else if (flag === "--audio" && argv[i + 1]) {
      audioPath = path.resolve(argv[++i]!);
    }
  }

  if (!bundlePath || !sheetsDir || !outPath) {
    throw new Error(
      "Usage: verify-scenes --bundle <render_bundle.json> --scenes s01,s02 --attempt 0 --sheets-dir <dir> --out <out.json> [--serve-url <dir>] [--bundle-cache-dir <dir>] [--audio <wav>]",
    );
  }
  return {
    bundlePath,
    sceneIds,
    attemptIndex,
    sheetsDir,
    outPath,
    ...(serveUrl ? { serveUrl } : {}),
    ...(bundleCacheDir ? { bundleCacheDir } : {}),
    ...(audioPath ? { audioPath } : {}),
  };
}

function resolveBrowserExecutable(): string | undefined {
  const fromEnv = process.env.REMOTION_BROWSER_EXECUTABLE;
  if (fromEnv && fs.existsSync(fromEnv)) {
    return fromEnv;
  }
  const candidates = [
    "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
    "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
    "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
    "C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe",
  ];
  return candidates.find((p) => fs.existsSync(p));
}

async function resolveServeUrl(
  serveUrlArg?: string,
  bundleCacheDir?: string,
  audioPath?: string,
): Promise<string> {
  if (serveUrlArg) {
    return serveUrlArg;
  }
  if (bundleCacheDir && fs.existsSync(path.join(bundleCacheDir, "index.html"))) {
    return bundleCacheDir;
  }
  const entryPoint = path.resolve(import.meta.dirname, "../src/entry.ts");
  if (bundleCacheDir) {
    fs.mkdirSync(bundleCacheDir, { recursive: true });
  }
  let publicDir: string | undefined;
  if (audioPath && fs.existsSync(audioPath)) {
    publicDir = fs.mkdtempSync(path.join(os.tmpdir(), "r2v-public-"));
    fs.copyFileSync(audioPath, path.join(publicDir, path.basename(audioPath)));
  }
  try {
    return await bundleProject({
      entryPoint,
      ...(bundleCacheDir ? { outDir: bundleCacheDir } : {}),
      ...(publicDir ? { publicDir } : {}),
      webpackOverride: (config) => ({
        ...config,
        resolve: {
          ...config.resolve,
          extensionAlias: {
            ...(config.resolve?.extensionAlias ?? {}),
            ".js": [".ts", ".tsx", ".js"],
            ".jsx": [".tsx", ".jsx"],
          },
        },
      }),
    });
  } finally {
    if (publicDir) {
      fs.rmSync(publicDir, { recursive: true, force: true });
    }
  }
}

async function main(): Promise<void> {
  const {
    bundlePath,
    sceneIds,
    attemptIndex,
    sheetsDir,
    outPath,
    serveUrl: serveUrlArg,
    bundleCacheDir,
    audioPath,
  } = parseArgs(process.argv.slice(2));
  const renderBundle = JSON.parse(fs.readFileSync(bundlePath, "utf-8")) as RenderBundle;

  const targetScenes =
    sceneIds.length > 0 ? sceneIds : renderBundle.storyboard.scenes.map((s) => s.scene_id);

  const serveUrl = await resolveServeUrl(serveUrlArg, bundleCacheDir, audioPath);
  const inputProps = { bundle: renderBundle, emitAuditSnapshot: true };

  const browserExecutable = resolveBrowserExecutable();
  const composition = await selectComposition({
    serveUrl,
    id: "RepoVideo",
    inputProps,
    ...(browserExecutable ? { browserExecutable } : {}),
  });

  fs.mkdirSync(sheetsDir, { recursive: true });
  const browser = await openBrowser("chrome", {
    ...(browserExecutable ? { browserExecutable } : {}),
  });

  try {
    const results: GateACheckOutput[] = [];

    for (const sceneId of targetScenes) {
      const sceneTiming = renderBundle.timeline.scenes.find((s) => s.scene_id === sceneId);
      if (!sceneTiming) {
        throw new Error(`Unknown scene_id=${sceneId}`);
      }

      const plan = computeGateASamplePlan(renderBundle, sceneId);
      const diagnostics: GateDiagnostic[] = [];
      const firstSteadyLocal = plan.steadyStateFrames[0] ?? 0;
      const sheetRel = `media/contact_sheets/${sceneId}_attempt_${attemptIndex}.png`;
      const sheetAbs = path.join(sheetsDir, `${sceneId}_attempt_${attemptIndex}.png`);
      const selectedTargets = selectRepresentativeContactFrames(
        sceneTiming,
        plan.steadyStateFrames,
        6,
      );
      const selectedLocalSet = new Set(selectedTargets.map((t) => t.localFrame));

      const inspectFrames: Array<{
        localFrame: number;
        mode: "steady_state" | "motion_sweep";
        captureTile: boolean;
      }> = [
          ...plan.steadyStateFrames.map((f) => ({
            localFrame: f,
            mode: "steady_state" as const,
            captureTile: selectedLocalSet.has(f),
          })),
          ...plan.motionSweepFrames.map((f) => ({
            localFrame: f,
            mode: "motion_sweep" as const,
            captureTile: false,
          })),
        ];

      if (inspectFrames.length === 0) {
        inspectFrames.push({
          localFrame: firstSteadyLocal,
          mode: "steady_state",
          captureTile: true,
        });
      }

      const tilesByLocalFrame = new Map<number, ContactSheetTile>();
      const tmpTileDir = fs.mkdtempSync(path.join(os.tmpdir(), "r2v-sheet-"));

      try {
        for (const item of inspectFrames) {
          const globalFrame = sceneTiming.global_start_frame + item.localFrame;
          const beat =
            sceneTiming.beats.find(
              (b) => item.localFrame >= b.local_start_frame && item.localFrame < b.local_end_frame,
            ) ?? sceneTiming.beats[0]!;
          const tilePath = item.captureTile
            ? path.join(tmpTileDir, `${sceneId}_${item.localFrame}.png`)
            : null;

          let snapshots: AuditElementSnapshot[] = [];
          await renderStill({
            composition,
            serveUrl,
            output: tilePath,
            frame: globalFrame,
            inputProps,
            puppeteerInstance: browser,
            onBrowserLog: (log) => {
              const prefix = "__REPO2VIDEO_AUDIT__";
              if (log.text.startsWith(prefix)) {
                try {
                  snapshots = JSON.parse(log.text.slice(prefix.length)) as AuditElementSnapshot[];
                } catch {
                  // Ignore malformed non-audit log lines
                }
              }
            },
          });

          if (tilePath && fs.existsSync(tilePath)) {
            tilesByLocalFrame.set(item.localFrame, {
              sceneId,
              beatId: beat.beat_id,
              localFrame: item.localFrame,
              globalFrame,
              imageBase64: fs.readFileSync(tilePath).toString("base64"),
            });
          }

          diagnostics.push(
            ...evaluateFrameGeometry(
              snapshots,
              item.localFrame,
              beat.beat_id,
              item.mode,
            ),
          );
        }

        const orderedTiles = selectedTargets
          .map((t) => tilesByLocalFrame.get(t.localFrame))
          .filter((t): t is ContactSheetTile => t !== undefined);
        const grid = computeContactSheetGrid(orderedTiles.length);
        const sheetHtml = buildContactSheetHtml(sceneId, attemptIndex, orderedTiles);
        const sheetHtmlPath = path.join(tmpTileDir, `${sceneId}_sheet.html`);
        fs.writeFileSync(sheetHtmlPath, sheetHtml, "utf-8");
        const page = await browser.newPage({
          context: () => null,
          logLevel: "error",
          indent: false,
          pageIndex: 0,
          onBrowserLog: null,
          onLog: () => { },
        });
        try {
          await page.setViewport({
            width: grid.sheetWidth,
            height: grid.sheetHeight,
            deviceScaleFactor: 1,
          });
          await page.goto({ url: pathToFileURL(sheetHtmlPath).href, timeout: 15000 });
          const shot = await page._client().send("Page.captureScreenshot", { format: "png" });
          fs.writeFileSync(sheetAbs, Buffer.from(shot.value.data, "base64"));
        } finally {
          await page.close();
        }
      } finally {
        fs.rmSync(tmpTileDir, { recursive: true, force: true });
      }

      results.push({
        scene_id: sceneId,
        passed: diagnostics.length === 0,
        steady_state_frames: [...plan.steadyStateFrames],
        motion_sweep_frames: [...plan.motionSweepFrames],
        contact_sheet_rel_path: sheetRel,
        diagnostics,
      });
    }

    fs.mkdirSync(path.dirname(outPath), { recursive: true });
    fs.writeFileSync(outPath, JSON.stringify(results, null, 2), "utf-8");
  } finally {
    await browser.close({ silent: true });
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
