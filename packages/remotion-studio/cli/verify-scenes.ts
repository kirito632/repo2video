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

async function main(): Promise<void> {
  const { bundlePath, sceneIds, attemptIndex, sheetsDir, outPath } = parseArgs(process.argv.slice(2));
  const renderBundle = JSON.parse(fs.readFileSync(bundlePath, "utf-8")) as RenderBundle;

  const targetScenes =
    sceneIds.length > 0 ? sceneIds : renderBundle.storyboard.scenes.map((s) => s.scene_id);

  const entryPoint = path.resolve(import.meta.dirname, "../src/entry.ts");
  const serveUrl = await bundleProject({ entryPoint });
  const inputProps = { bundle: renderBundle };

  const composition = await selectComposition({
    serveUrl,
    id: "RepoVideo",
    inputProps,
  });

  fs.mkdirSync(sheetsDir, { recursive: true });
  const browser = await openBrowser("chrome");

  try {
    const page = await browser.newPage({
      context: { get: () => null } as never,
      logLevel: "warn",
      indent: false,
      pageIndex: 0,
      onBrowserLog: null,
      onLog: () => {},
    });
    await page.setViewport({ width: 1920, height: 1080, deviceScaleFactor: 1 });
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

      // Capture primary steady-state still for VLM Gate B Contact Sheet
      await renderStill({
        composition,
        serveUrl,
        output: sheetAbs,
        frame: sceneTiming.global_start_frame + firstSteadyLocal,
        inputProps,
        puppeteerInstance: browser,
      });

      const inspectFrames: Array<{ localFrame: number; mode: "steady_state" | "motion_sweep" }> = [
        ...plan.steadyStateFrames.map((f) => ({ localFrame: f, mode: "steady_state" as const })),
        ...plan.motionSweepFrames.map((f) => ({ localFrame: f, mode: "motion_sweep" as const })),
      ];

      for (const item of inspectFrames) {
        const globalFrame = sceneTiming.global_start_frame + item.localFrame;
        const beat =
          sceneTiming.beats.find(
            (b) => item.localFrame >= b.local_start_frame && item.localFrame < b.local_end_frame,
          ) ?? sceneTiming.beats[0]!;

        const url = `${serveUrl}?frame=${globalFrame}`;
        await page.goto({ url, timeout: 30000 });
        const snapshots = await page.evaluate(() => {
          const nodes = Array.from(document.querySelectorAll("[data-audit-id]"));
          return nodes.map((el) => {
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return {
              auditId: el.getAttribute("data-audit-id") ?? "",
              auditGroup: el.getAttribute("data-audit-group") ?? "content_card",
              overlapPolicy: el.getAttribute("data-overlap-policy") ?? "strict_no_overlap",
              bbox: { x: rect.x, y: rect.y, width: rect.width, height: rect.height },
              scrollWidth: el.scrollWidth,
              clientWidth: el.clientWidth,
              scrollHeight: el.scrollHeight,
              clientHeight: el.clientHeight,
              opacity: Number.parseFloat(style.opacity || "1"),
            };
          });
        });

        diagnostics.push(
          ...evaluateFrameGeometry(
            snapshots as AuditElementSnapshot[],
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
