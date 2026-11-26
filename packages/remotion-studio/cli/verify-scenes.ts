import fs from "node:fs";
import path from "node:path";
import { bundle as bundleProject } from "@remotion/bundler";
import { openBrowser, renderStill, selectComposition } from "@remotion/renderer";
import type { GateACheckOutput, GateDiagnostic, RenderBundle } from "@repo2video/schema";
import { type AuditElementSnapshot, evaluateFrameGeometry } from "../src/audit/domGeometryAudit.js";
import { computeGateASamplePlan } from "../src/index.js";

interface VerifyCliArgs {
  readonly bundlePath: string;
  readonly sceneIds: string[];
  readonly attemptIndex: number;
  readonly sheetsDir: string;
  readonly outPath: string;
}

function parseArgs(argv: string[]): VerifyCliArgs {
  let bundlePath = "";
  let sceneIds: string[] = [];
  let attemptIndex = 0;
  let sheetsDir = "";
  let outPath = "";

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
    }
  }

  if (!bundlePath || !sheetsDir || !outPath) {
    throw new Error(
      "Usage: verify-scenes --bundle <render_bundle.json> --scenes s01,s02 --attempt 0 --sheets-dir <dir> --out <out.json>",
    );
  }
  return { bundlePath, sceneIds, attemptIndex, sheetsDir, outPath };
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

async function main(): Promise<void> {
  const { bundlePath, sceneIds, attemptIndex, sheetsDir, outPath } = parseArgs(process.argv.slice(2));
  const renderBundle = JSON.parse(fs.readFileSync(bundlePath, "utf-8")) as RenderBundle;

  const targetScenes =
    sceneIds.length > 0 ? sceneIds : renderBundle.storyboard.scenes.map((s) => s.scene_id);

  const entryPoint = path.resolve(import.meta.dirname, "../src/entry.ts");
  const serveUrl = await bundleProject({
    entryPoint,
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

      const inspectFrames: Array<{
        localFrame: number;
        mode: "steady_state" | "motion_sweep";
        saveSheet: boolean;
      }> = [
          ...plan.steadyStateFrames.map((f, idx) => ({
            localFrame: f,
            mode: "steady_state" as const,
            saveSheet: idx === 0,
          })),
          ...plan.motionSweepFrames.map((f) => ({
            localFrame: f,
            mode: "motion_sweep" as const,
            saveSheet: false,
          })),
        ];

      if (inspectFrames.length === 0) {
        inspectFrames.push({ localFrame: firstSteadyLocal, mode: "steady_state", saveSheet: true });
      }

      for (const item of inspectFrames) {
        const globalFrame = sceneTiming.global_start_frame + item.localFrame;
        const beat =
          sceneTiming.beats.find(
            (b) => item.localFrame >= b.local_start_frame && item.localFrame < b.local_end_frame,
          ) ?? sceneTiming.beats[0]!;

        let snapshots: AuditElementSnapshot[] = [];
        await renderStill({
          composition,
          serveUrl,
          output: item.saveSheet ? sheetAbs : null,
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

        diagnostics.push(
          ...evaluateFrameGeometry(
            snapshots,
            item.localFrame,
            beat.beat_id,
            item.mode,
          ),
        );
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
