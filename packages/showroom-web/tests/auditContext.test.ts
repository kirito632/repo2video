import assert from "node:assert/strict";
import test from "node:test";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import type { RenderBundle, ThreeAxisQualitySummary, VerifiedFact } from "@repo2video/schema";
import { ThreeAxisScorecard } from "../src/components/ThreeAxisScorecard.tsx";
import {
  type DemosManifest,
  formatClaimBadge,
  normalizeContactSheetPath,
  parseDemoSlugFromSearch,
  resolveActiveAuditContext,
  resolveDemoAssetPaths,
  resolveDemoSelection,
} from "../src/index.ts";

const verifiedFact: VerifiedFact = {
  fact_id: "fact_01",
  category: "core_mechanism",
  evidence: {
    posix_path: "src/core.py",
    evidence_type: "source_code",
    start_line: 1,
    end_line: 4,
    total_lines: 4,
    byte_start: 0,
    byte_end: 64,
    verbatim_snippet: "def run():\n    return 1",
    raw_bytes_sha256: "a".repeat(64),
    file_blob_sha256: "b".repeat(64),
    github_permalink: "https://github.com/org/repo/blob/abc/src/core.py#L1-L4",
  },
  interpretation: "Verified core function.",
  claim_status: "verified",
};

const claimedFact: VerifiedFact = {
  fact_id: "fact_02",
  category: "performance_eval",
  evidence: {
    posix_path: "README.md",
    evidence_type: "documentation",
    start_line: 1,
    end_line: 2,
    total_lines: 2,
    byte_start: 0,
    byte_end: 32,
    verbatim_snippet: "# Fast\n10M req/s",
    raw_bytes_sha256: "c".repeat(64),
    file_blob_sha256: "d".repeat(64),
  },
  interpretation: "Author claims 10M req/s.",
  claim_status: "author_claimed",
};

test("formatClaimBadge distinguishes verified source_code from author_claimed documentation", () => {
  assert.deepEqual(formatClaimBadge(verifiedFact), {
    label: "[VERIFIED: source_code]",
    tone: "verified",
  });
  assert.deepEqual(formatClaimBadge(claimedFact), {
    label: "[AUTHOR CLAIMED: documentation]",
    tone: "claimed",
  });
});

test("normalizeContactSheetPath maps workspace media path to static relative showroom path", () => {
  assert.equal(
    normalizeContactSheetPath("media/contact_sheets/s03_attempt_0.png"),
    "./contact_sheets/s03_attempt_0.png",
  );
  assert.equal(
    normalizeContactSheetPath("media\\contact_sheets\\s04_attempt_999.png"),
    "./contact_sheets/s04_attempt_999.png",
  );
  assert.equal(normalizeContactSheetPath(null), null);
});

test("resolveActiveAuditContext syncs scene, beat, and active facts by global 30fps frame", () => {
  const bundle: RenderBundle = {
    bundle_version: "1.0",
    run_id: "run_01",
    repo_manifest: {
      repo_name: "demo",
      origin_kind: "local_path",
      source_url_or_path: "/demo",
      locked_workspace_path: "/demo",
      commit_sha: "e".repeat(40),
      scanned_file_count: 2,
    },
    fact_store: {
      repo_name: "demo",
      repo_one_liner: "Demo repo",
      commit_sha: "e".repeat(40),
      facts: [verifiedFact, claimedFact],
    },
    timeline: {
      fps: 30,
      width: 1920,
      height: 1080,
      total_audio_samples: 96000,
      total_duration_in_frames: 120,
      total_duration_seconds: 4,
      max_abs_sync_error_ms: 4.2,
      segments_meta: [],
      scenes: [
        {
          scene_id: "s01",
          duration_in_frames: 120,
          global_start_frame: 0,
          global_end_frame: 120,
          transition_out_frames: 0,
          beats: [
            {
              beat_id: "s01_b01",
              audio_rel_path: "media/audio/s01_b01.wav",
              sample_rate: 24000,
              audio_start_sample: 0,
              audio_end_sample: 48000,
              visual_start_frame: 0,
              visual_end_frame: 60,
              local_start_frame: 0,
              local_end_frame: 60,
              sync_quantization_ms: 0,
              display_text: "Verified beat",
              fact_ids: ["fact_01"],
            },
            {
              beat_id: "s01_b02",
              audio_rel_path: "media/audio/s01_b02.wav",
              sample_rate: 24000,
              audio_start_sample: 48000,
              audio_end_sample: 96000,
              visual_start_frame: 60,
              visual_end_frame: 120,
              local_start_frame: 60,
              local_end_frame: 120,
              sync_quantization_ms: 0,
              display_text: "Author claimed beat",
              fact_ids: ["fact_02"],
            },
          ],
        },
      ],
    },
    storyboard: {
      version: "1.1",
      theme: "dark_engineering_v1",
      scenes: [],
    },
    gate_ledger: {
      all_passed_or_degraded: true,
      total_gate_a_runs: 1,
      total_gate_b_runs: 1,
      quality_summary: {
        verified_fact_count: 1,
        author_claimed_fact_count: 1,
        fact_citation_coverage_ratio: 1,
        max_audio_sync_error_ms: 4.2,
        gate_a_first_pass_rate: 1,
        mean_visual_quality_score: 9,
        degraded_scene_count: 0,
        deterministic_entity_coverage_ratio: 1,
        mean_narrative_alignment_score: 9,
      },
    },
  };

  const ctx1 = resolveActiveAuditContext(bundle, 15);
  assert.equal(ctx1.beat?.beat_id, "s01_b01");
  assert.equal(ctx1.facts.length, 1);
  assert.equal(ctx1.facts[0]?.fact_id, "fact_01");

  const ctx2 = resolveActiveAuditContext(bundle, 75);
  assert.equal(ctx2.beat?.beat_id, "s01_b02");
  assert.equal(ctx2.facts[0]?.claim_status, "author_claimed");
});

test("ThreeAxisScorecard renders Skipped when VLM scores are null and formatted scores when present", () => {
  (globalThis as { React?: typeof React }).React = React;
  const baseSummary: ThreeAxisQualitySummary = {
    verified_fact_count: 4,
    author_claimed_fact_count: 1,
    fact_citation_coverage_ratio: 1,
    max_audio_sync_error_ms: 3.5,
    gate_a_first_pass_rate: 1,
    mean_visual_quality_score: null,
    degraded_scene_count: 0,
    deterministic_entity_coverage_ratio: 1,
    mean_narrative_alignment_score: null,
  };

  const skippedHtml = renderToStaticMarkup(
    React.createElement(ThreeAxisScorecard, {
      summary: baseSummary,
      totalGateARuns: 4,
      totalGateBRuns: 0,
    }),
  );
  assert.match(skippedHtml, /Skipped/);
  assert.doesNotMatch(skippedHtml, /9\.0 \/ 10/);

  const scoredHtml = renderToStaticMarkup(
    React.createElement(ThreeAxisScorecard, {
      summary: {
        ...baseSummary,
        mean_visual_quality_score: 8.5,
        mean_narrative_alignment_score: 9.2,
      },
      totalGateARuns: 4,
      totalGateBRuns: 4,
    }),
  );
  assert.match(scoredHtml, /8\.5 \/ 10/);
  assert.match(scoredHtml, /9\.2 \/ 10/);
});

test("multi-repo demos_manifest helpers resolve ?demo=<slug>, default fallback, and prefixed asset paths", () => {
  const manifest: DemosManifest = {
    version: "1.0",
    default_slug: "esp32-gateway",
    demos: [
      {
        slug: "dm-code-agent",
        label: "DM-Code-Agent (Python)",
        run_id: "dm_code_agent_v12",
        repo_name: "DM-Code-Agent",
        language: "Python",
        base_path: "./demos/dm-code-agent/",
      },
      {
        slug: "esp32-gateway",
        label: "esp32-s3-edge-gateway (C)",
        run_id: "esp32_s3_edge_gateway_e2e",
        repo_name: "esp32-s3-edge-gateway",
        language: "C",
        base_path: "./demos/esp32-gateway",
      },
    ],
  };

  assert.equal(parseDemoSlugFromSearch("?demo=dm-code-agent&foo=1"), "dm-code-agent");
  assert.equal(parseDemoSlugFromSearch("?foo=1"), null);

  // Requested slug wins
  const selected = resolveDemoSelection(manifest, "dm-code-agent");
  assert.equal(selected?.slug, "dm-code-agent");
  assert.deepEqual(resolveDemoAssetPaths(selected), {
    basePath: "./demos/dm-code-agent",
    bundlePath: "./demos/dm-code-agent/render_bundle.json",
    videoPath: "./demos/dm-code-agent/video.mp4",
  });
  assert.equal(
    normalizeContactSheetPath("media/contact_sheets/s01_attempt_0.png", "./demos/dm-code-agent"),
    "./demos/dm-code-agent/contact_sheets/s01_attempt_0.png",
  );

  // Unknown or omitted slug falls back to default_slug
  assert.equal(resolveDemoSelection(manifest, "non-existent")?.slug, "esp32-gateway");
  assert.equal(resolveDemoSelection(manifest, null)?.slug, "esp32-gateway");

  // Absent manifest preserves single-repo default paths
  assert.equal(resolveDemoSelection(null, "dm-code-agent"), null);
  assert.deepEqual(resolveDemoAssetPaths(null), {
    basePath: ".",
    bundlePath: "./render_bundle.json",
    videoPath: "./video.mp4",
  });
});
