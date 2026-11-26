import type { VerifiedFact } from "@repo2video/schema";
import { formatClaimBadge } from "../index";

interface VerbatimCodeModalProps {
  readonly fact: VerifiedFact | null;
  readonly onClose: () => void;
}

export function VerbatimCodeModal({ fact, onClose }: VerbatimCodeModalProps) {
  if (!fact) {
    return null;
  }

  const badge = formatClaimBadge(fact);
  const lines = fact.evidence.verbatim_snippet.replace(/\r\n/g, "\n").split("\n");
  const startLine = fact.evidence.start_line;

  return (
    <div
      className="overlay-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={`Verbatim source for ${fact.fact_id}`}
      onClick={onClose}
    >
      <div className="modal-panel" onClick={(e) => e.stopPropagation()}>
        <div className="card-header">
          <div className="header-title-row">
            <span className={`badge badge-${badge.tone}`}>{badge.label}</span>
            <h3 className="card-title">
              {fact.evidence.posix_path}:L{fact.evidence.start_line}-L{fact.evidence.end_line}
            </h3>
          </div>
          <button type="button" className="btn btn-ghost" onClick={onClose}>
            Close
          </button>
        </div>

        <div className="scroll-body">
          <p className="fact-interpretation">{fact.interpretation}</p>

          <div className="fact-meta-row">
            <span className="mono-pill">fact_id: {fact.fact_id}</span>
            {fact.symbol_name ? <span className="mono-pill">symbol: {fact.symbol_name}</span> : null}
            <span className="mono-pill" title={fact.evidence.raw_bytes_sha256}>
              raw_bytes_sha256: {fact.evidence.raw_bytes_sha256}
            </span>
            <span className="mono-pill" title={fact.evidence.file_blob_sha256}>
              file_blob_sha256: {fact.evidence.file_blob_sha256.slice(0, 16)}…
            </span>
          </div>

          <pre className="code-viewer">
            {lines.map((line, index) => (
              <div key={`${fact.fact_id}-${startLine + index}`} className="code-line">
                <span className="code-line-no">{startLine + index}</span>
                <span className="code-line-text">{line || " "}</span>
              </div>
            ))}
          </pre>

          <div className="fact-actions">
            {fact.evidence.github_permalink ? (
              <a
                href={fact.evidence.github_permalink}
                target="_blank"
                rel="noreferrer"
                className="btn btn-primary"
              >
                Open GitHub Permalink ↗
              </a>
            ) : (
              <span className="mono-pill">Local repository snapshot (no remote permalink)</span>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
