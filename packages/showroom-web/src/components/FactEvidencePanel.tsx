import { useState } from "react";
import type { VerifiedFact } from "@repo2video/schema";
import { formatClaimBadge } from "../index";

interface FactEvidencePanelProps {
  readonly allFacts: readonly VerifiedFact[];
  readonly activeFacts: readonly VerifiedFact[];
  readonly activeBeatId: string | null;
  readonly onInspectFact: (fact: VerifiedFact) => void;
}

export function FactEvidencePanel({
  allFacts,
  activeFacts,
  activeBeatId,
  onInspectFact,
}: FactEvidencePanelProps) {
  const [filterMode, setFilterMode] = useState<"active" | "all">("active");
  const activeIdSet = new Set(activeFacts.map((fact) => fact.fact_id));
  const displayedFacts =
    filterMode === "active" && activeFacts.length > 0 ? activeFacts : allFacts;

  return (
    <aside className="card" aria-label="Source Evidence Panel">
      <div className="card-header">
        <div>
          <h2 className="card-title">Verified Source Evidence</h2>
        </div>
        <div className="panel-tabs" role="tablist" aria-label="Evidence Filter">
          <button
            type="button"
            role="tab"
            aria-selected={filterMode === "active"}
            className={`panel-tab${filterMode === "active" ? " active" : ""}`}
            onClick={() => setFilterMode("active")}
          >
            Active ({activeFacts.length})
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={filterMode === "all"}
            className={`panel-tab${filterMode === "all" ? " active" : ""}`}
            onClick={() => setFilterMode("all")}
          >
            All ({allFacts.length})
          </button>
        </div>
      </div>

      <div className="fact-list">
        {filterMode === "active" && activeFacts.length === 0 ? (
          <div className="empty-state">
            当前节拍（{activeBeatId ?? "未选中"}）无直接关联证据，已展示全部 {allFacts.length}{" "}
            条仓库事实。
          </div>
        ) : null}

        {displayedFacts.map((fact) => {
          const isActive = activeIdSet.has(fact.fact_id);
          const badge = formatClaimBadge(fact);
          return (
            <article
              key={fact.fact_id}
              className={`fact-card${isActive ? " is-active" : ""}`}
              data-fact-id={fact.fact_id}
            >
              <div className="fact-card-top">
                <span className={`badge badge-${badge.tone}`}>{badge.label}</span>
                <span className="mono-pill">
                  {fact.fact_id} · {fact.category}
                </span>
              </div>

              <p className="fact-interpretation">{fact.interpretation}</p>

              <div className="fact-meta-row">
                <span>
                  {fact.evidence.posix_path}:L{fact.evidence.start_line}-L{fact.evidence.end_line}
                </span>
                <span title={fact.evidence.raw_bytes_sha256}>
                  sha256:{fact.evidence.raw_bytes_sha256.slice(0, 12)}
                </span>
              </div>

              <div className="fact-actions">
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => onInspectFact(fact)}
                >
                  View Verbatim Source
                </button>
                {fact.evidence.github_permalink ? (
                  <a
                    href={fact.evidence.github_permalink}
                    target="_blank"
                    rel="noreferrer"
                    className="btn btn-ghost"
                  >
                    GitHub Permalink ↗
                  </a>
                ) : null}
              </div>
            </article>
          );
        })}
      </div>
    </aside>
  );
}
