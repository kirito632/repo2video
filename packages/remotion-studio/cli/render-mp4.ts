import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { bundle as bundleProject } from "@remotion/bundler";
import { renderMedia, selectComposition } from "@remotion/renderer";
import type { RenderBundle } from "@repo2video/schema";

interface CliArgs {
  readonly bundlePath: string;
  readonly outPath: string;
  readonly audioPath?: string;
  readonly serveUrl?: string;
}

function parseArgs(argv: string[]): CliArgs {
  let bundlePath = "";
  let outPath = "";
  let audioPath: string | undefined;
  let serveUrl: string | undefined;

  for (let i = 0; i < argv.length; i += 1) {
    const flag = argv[i];
    if (flag === "--bundle" && argv[i + 1]) {
      bundlePath = path.resolve(argv[++i]!);
    } else if (flag === "--out" && argv[i + 1]) {
      outPath = path.resolve(argv[++i]!);
    } else if (flag === "--audio" && argv[i + 1]) {
      audioPath = path.resolve(argv[++i]!);
    } else if (flag === "--serve-url" && argv[i + 1]) {
      serveUrl = argv[++i]!;
    }
  }
  if (!bundlePath || !outPath) {
    throw new Error(
      "Usage: render-mp4 --bundle <render_bundle.json> --out <video.mp4> [--audio <master_audio.wav>] [--serve-url <bundle_dir>]",
    );
  }
  return {
    bundlePath,
    outPath,
    ...(audioPath ? { audioPath } : {}),
    ...(serveUrl ? { serveUrl } : {}),
  };
}

function resolveRenderConcurrency(): number {
  const envVal = process.env.REMOTION_CONCURRENCY;
  if (envVal !== undefined && envVal.trim() !== "") {
    const parsed = Number(envVal);
    if (Number.isInteger(parsed) && parsed >= 1) {
      return Math.min(8, parsed);
    }
  }
  const cpus = Math.max(1, os.cpus().length);
  return Math.max(1, Math.min(6, Math.floor(cpus / 2) || 1));
}

type X264Preset =
  | "superfast"
  | "veryfast"
  | "faster"
  | "fast"
  | "medium"
  | "slow"
  | "slower"
  | "veryslow"
  | "placebo";

function resolveX264Preset(): X264Preset {
  const envVal = process.env.REMOTION_X264_PRESET?.trim();
  const allowed: readonly X264Preset[] = [
    "superfast",
    "veryfast",
    "faster",
    "fast",
    "medium",
    "slow",
    "slower",
    "veryslow",
    "placebo",
  ];
  if (envVal && (allowed as readonly string[]).includes(envVal)) {
    return envVal as X264Preset;
  }
  return "veryfast";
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
  const { bundlePath, outPath, audioPath, serveUrl: serveUrlArg } = parseArgs(process.argv.slice(2));
  const rawJson = fs.readFileSync(bundlePath, "utf-8");
  const renderBundle = JSON.parse(rawJson) as RenderBundle;

  const entryPoint = path.resolve(import.meta.dirname, "../src/entry.ts");
  const canReuseServeUrl =
    serveUrlArg !== undefined && fs.existsSync(path.join(serveUrlArg, "index.html"));
  const publicDir = canReuseServeUrl
    ? undefined
    : fs.mkdtempSync(path.join(path.dirname(outPath), ".remotion-public-"));

  try {
    const audioFileName =
      audioPath && fs.existsSync(audioPath) ? path.basename(audioPath) : undefined;
    if (!canReuseServeUrl && publicDir && audioPath && audioFileName) {
      fs.copyFileSync(audioPath, path.join(publicDir, audioFileName));
    }

    const bundleStartedAt = performance.now();
    const serveUrl = canReuseServeUrl
      ? serveUrlArg!
      : await bundleProject({
          entryPoint,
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

    const bundleMs = canReuseServeUrl ? 0 : Math.round(performance.now() - bundleStartedAt);
    const inputProps = {
      bundle: renderBundle,
      audioSrc: audioFileName,
    };

    const browserExecutable = resolveBrowserExecutable();
    const compositionStartedAt = performance.now();
    const composition = await selectComposition({
      serveUrl,
      id: "RepoVideo",
      inputProps,
      ...(browserExecutable ? { browserExecutable } : {}),
    });

    const compositionMs = Math.round(performance.now() - compositionStartedAt);
    const concurrency = resolveRenderConcurrency();
    const x264Preset = resolveX264Preset();
    const imageFormat = "jpeg" as const;
    fs.mkdirSync(path.dirname(outPath), { recursive: true });
    const renderStartedAt = performance.now();
    await renderMedia({
      composition,
      serveUrl,
      codec: "h264",
      imageFormat,
      jpegQuality: 88,
      x264Preset,
      outputLocation: outPath,
      inputProps,
      concurrency,
      ...(browserExecutable ? { browserExecutable } : {}),
    });

    console.log(
      JSON.stringify({
        ok: true,
        output: outPath,
        frames: composition.durationInFrames,
        reusedBundle: canReuseServeUrl,
        concurrency,
        imageFormat,
        x264Preset,
        bundleMs,
        compositionMs,
        renderMs: Math.round(performance.now() - renderStartedAt),
      }),
    );
  } finally {
    if (publicDir) {
      fs.rmSync(publicDir, { recursive: true, force: true });
    }
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
