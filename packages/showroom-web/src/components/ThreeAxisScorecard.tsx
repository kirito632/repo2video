import type { ThreeAxisQualitySummary } from "@repo2video/schema";

interface ThreeAxisScorecardProps {
  readonly summary: ThreeAxisQualitySummary;
  readonly totalGateARuns: number;
  readonly totalGateBRuns: number;
}

function formatPct(ratio: number): string {
  return `${(ratio * 100).toFixed(1)}%`;
}

function formatVlmScore(score: number | null | undefined): string {
  if (score === null || score === undefined) {
    return "Skipped";
  }
  return `${score.toFixed(1)} / 10`;
}

export function ThreeAxisScorecard({
  summary,
  totalGateARuns,
  totalGateBRuns,
}: ThreeAxisScorecardProps) {
  return (
    <section className="card" aria-label="Three-Axis Quality Scorecard">
      <div className="card-header">
        <h2 className="card-title">Three-Axis Quality Scorecard</h2>
        <div className="header-actions">
          <span className="mono-pill">Gate A runs: {totalGateARuns}</span>
          <span className="mono-pill">Gate B runs: {totalGateBRuns}</span>
        </div>
      </div>
      <div className="card-body">
        <div className="scorecard-grid">
          <div className="axis-box">
            <div className="axis-label">1. Technical Correctness</div>
            <div className="metric-row">
              <span>Verified Facts</span>
              <span className="metric-value">{summary.verified_fact_count}</span>
            </div>
            <div className="metric-row">
              <span>Author Claimed Facts</span>
              <span className="metric-value">{summary.author_claimed_fact_count}</span>
            </div>
            <div className="metric-row">
              <span>Fact Citation Coverage</span>
              <span className="metric-value">
                {formatPct(summary.fact_citation_coverage_ratio)}
              </span>
            </div>
            <div className="metric-row">
              <span>Max Audio Sync Error</span>
              <span className="metric-value">{summary.max_audio_sync_error_ms.toFixed(2)} ms</span>
            </div>
          </div>

          <div className="axis-box">
            <div className="axis-label">2. Visual Quality</div>
            <div className="metric-row">
              <span>Gate A First-Pass Rate</span>
              <span className="metric-value">{formatPct(summary.gate_a_first_pass_rate)}</span>
            </div>
            <div className="metric-row">
              <span>Mean Visual Score (VLM)</span>
              <span className="metric-value">{formatVlmScore(summary.mean_visual_quality_score)}</span>
            </div>
            <div className="metric-row">
              <span>Degraded Scenes</span>
              <span className="metric-value">{summary.degraded_scene_count}</span>
            </div>
          </div>

          <div className="axis-box">
            <div className="axis-label">3. Narrative Alignment</div>
            <div className="metric-row">
              <span>Entity Coverage (Deterministic)</span>
              <span className="metric-value">
                {formatPct(summary.deterministic_entity_coverage_ratio)}
              </span>
            </div>
            <div className="metric-row">
              <span>Mean Alignment Score (VLM)</span>
              <span className="metric-value">
                {formatVlmScore(summary.mean_narrative_alignment_score)}
              </span>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
