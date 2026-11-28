import { useState } from "react";
import type { GateSceneAttempt, GateVerificationLedger } from "@repo2video/schema";
import { normalizeContactSheetPath } from "../index";

interface GateSelfHealingDrawerProps {
  readonly open: boolean;
  readonly ledger: GateVerificationLedger;
  readonly assetBasePath?: string;
  readonly onClose: () => void;
}

function ContactSheetPreview({
  rawPath,
  assetBasePath = ".",
}: {
  readonly rawPath: string | null | undefined;
  readonly assetBasePath?: string;
}) {
  const [failed, setFailed] = useState(false);
  const resolvedUrl = normalizeContactSheetPath(rawPath, assetBasePath);
  if (!resolvedUrl) {
    return null;
  }
  if (failed) {
    return <div className="mono-pill">Contact Sheet 未随包附带或加载失败: {resolvedUrl}</div>;
  }
  return (
    <img
      src={resolvedUrl}
      alt={`Contact Sheet ${resolvedUrl}`}
      className="contact-sheet-img"
      loading="lazy"
      onError={() => setFailed(true)}
    />
  );
}

function UnifiedDiffBlock({ diff }: { readonly diff: string }) {
  const lines = diff.replace(/\r\n/g, "\n").split("\n");
  return (
    <pre className="diff-viewer">
      {lines.map((line, idx) => {
        let cls = "diff-line";
        if (line.startsWith("+") && !line.startsWith("+++")) {
          cls += " diff-add";
        } else if (line.startsWith("-") && !line.startsWith("---")) {
          cls += " diff-del";
        } else if (line.startsWith("@@")) {
          cls += " diff-hunk";
        }
        return (
          <div key={idx} className={cls}>
            {line || " "}
          </div>
        );
      })}
    </pre>
  );
}

function AttemptCard({
  attempt,
  assetBasePath = ".",
}: {
  readonly attempt: GateSceneAttempt;
  readonly assetBasePath?: string;
}) {
  return (
    <div className="fact-card">
      <div className="fact-card-top">
        <span className={`badge ${attempt.passed ? "badge-verified" : "badge-danger"}`}>
          {attempt.gate.toUpperCase()} #{attempt.attempt_index} ·{" "}
          {attempt.passed ? "PASS" : "FAIL"}
        </span>
        <div className="fact-meta-row">
          {attempt.visual_quality_score != null ? (
            <span>Visual: {attempt.visual_quality_score}/10</span>
          ) : null}
          {attempt.narrative_alignment_score != null ? (
            <span>Alignment: {attempt.narrative_alignment_score}/10</span>
          ) : null}
        </div>
      </div>

      {attempt.patch_summary ? (
        <p className="fact-interpretation">Patch: {attempt.patch_summary}</p>
      ) : null}

      {attempt.diagnostics && attempt.diagnostics.length > 0 ? (
        <div className="fact-meta-row">
          {attempt.diagnostics.map((diag, i) => (
            <span key={i} className="badge badge-claimed">
              {diag.kind} @ f{diag.frame} ({diag.selector_or_id})
            </span>
          ))}
        </div>
      ) : null}

      <ContactSheetPreview rawPath={attempt.contact_sheet_rel_path} assetBasePath={assetBasePath} />

      {attempt.unified_dsl_diff ? <UnifiedDiffBlock diff={attempt.unified_dsl_diff} /> : null}
    </div>
  );
}

export function GateSelfHealingDrawer({
  open,
  ledger,
  assetBasePath = ".",
  onClose,
}: GateSelfHealingDrawerProps) {
  if (!open) {
    return null;
  }

  const scenes = ledger.scenes ?? [];
  const degradedIds = ledger.degraded_scene_ids ?? [];

  return (
    <div
      className="drawer-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Gate A and Gate B Self-Healing Ledger"
      onClick={onClose}
    >
      <div className="drawer-panel" onClick={(e) => e.stopPropagation()}>
        <div className="card-header">
          <div>
            <h2 className="card-title">Gate A / Gate B Self-Healing Ledger</h2>
          </div>
          <button type="button" className="btn btn-ghost" onClick={onClose}>
            Close
          </button>
        </div>

        <div className="scroll-body">
          <div className="fact-meta-row">
            <span className="mono-pill">Gate A Runs: {ledger.total_gate_a_runs}</span>
            <span className="mono-pill">Gate B Runs: {ledger.total_gate_b_runs}</span>
            <span
              className={`badge ${degradedIds.length > 0 ? "badge-claimed" : "badge-verified"}`}
            >
              Degraded Scenes: {degradedIds.length}
            </span>
          </div>

          {scenes.length === 0 ? (
            <div className="empty-state">当前账本未记录逐镜验证历史。</div>
          ) : (
            scenes.map((record) => (
              <section key={record.scene_id} className="card">
                <div className="card-header">
                  <div className="header-title-row">
                    <span className="mono-pill">{record.scene_id}</span>
                    <span className="card-title">
                      {record.initial_archetype} → {record.final_archetype}
                    </span>
                  </div>
                  {record.degraded ? (
                    <span className="badge badge-claimed">DEGRADED FALLBACK</span>
                  ) : (
                    <span className="badge badge-verified">VERIFIED</span>
                  )}
                </div>

                <div className="card-body">
                  {record.degraded && record.degrade_reason ? (
                    <div className="video-error-banner" style={{ marginBottom: 12, borderRadius: 8 }}>
                      安全降级原因：{record.degrade_reason}
                    </div>
                  ) : null}

                  <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                    {(record.attempts ?? []).map((attempt, idx) => (
                      <AttemptCard
                        key={`${record.scene_id}-${attempt.gate}-${attempt.attempt_index}-${idx}`}
                        attempt={attempt}
                        assetBasePath={assetBasePath}
                      />
                    ))}
                  </div>
                </div>
              </section>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
