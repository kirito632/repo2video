import fs from "node:fs";
import path from "node:path";
import { bundle as bundleProject } from "@remotion/bundler";
import { renderMedia, selectComposition } from "@remotion/renderer";
import type { RenderBundle } from "@repo2video/schema";

interface CliArgs {
  readonly bundlePath: string;
  readonly outPath: string;
  readonly audioPath?: string;
}

function parseArgs(argv: string[]): CliArgs {
  let bundlePath = "";
  let outPath = "";
  let audioPath: string | undefined;

  for (let i = 0; i < argv.length; i += 1) {
    const flag = argv[i];
    if (flag === "--bundle" && argv[i + 1]) {
      bundlePath = path.resolve(argv[++i]!);
    } else if (flag === "--out" && argv[i + 1]) {
      outPath = path.resolve(argv[++i]!);
    } else if (flag === "--audio" && argv[i + 1]) {
      audioPath = path.resolve(argv[++i]!);
    }
  }
  if (!bundlePath || !outPath) {
    throw new Error("Usage: render-mp4 --bundle <render_bundle.json> --out <video.mp4> [--audio <master_audio.wav>]");
  }
  return { bundlePath, outPath, audioPath };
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
  const { bundlePath, outPath, audioPath } = parseArgs(process.argv.slice(2));
  const rawJson = fs.readFileSync(bundlePath, "utf-8");
  const renderBundle = JSON.parse(rawJson) as RenderBundle;

  const entryPoint = path.resolve(import.meta.dirname, "../src/entry.ts");
  const publicDir = fs.mkdtempSync(path.join(path.dirname(outPath), ".remotion-public-"));

  try {
    let audioFileName: string | undefined;
    if (audioPath && fs.existsSync(audioPath)) {
      audioFileName = path.basename(audioPath);
      fs.copyFileSync(audioPath, path.join(publicDir, audioFileName));
    }

    const serveUrl = await bundleProject({
      entryPoint,
      publicDir,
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

    const inputProps = {
      bundle: renderBundle,
      audioSrc: audioFileName,
    };

    const browserExecutable = resolveBrowserExecutable();
    const composition = await selectComposition({
      serveUrl,
      id: "RepoVideo",
      inputProps,
      ...(browserExecutable ? { browserExecutable } : {}),
    });

    fs.mkdirSync(path.dirname(outPath), { recursive: true });
    await renderMedia({
      composition,
      serveUrl,
      codec: "h264",
      outputLocation: outPath,
      inputProps,
      ...(browserExecutable ? { browserExecutable } : {}),
    });

    console.log(JSON.stringify({ ok: true, output: outPath, frames: composition.durationInFrames }));
  } finally {
    fs.rmSync(publicDir, { recursive: true, force: true });
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
