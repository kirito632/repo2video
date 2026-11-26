import { type ChangeEvent, useEffect, useMemo, useState } from "react";
import type { RenderBundle, VerifiedFact } from "@repo2video/schema";
import { resolveActiveAuditContext } from "./index";
import { FactEvidencePanel } from "./components/FactEvidencePanel";
import { GateSelfHealingDrawer } from "./components/GateSelfHealingDrawer";
import { SyncedPlayer } from "./components/SyncedPlayer";
import { ThreeAxisScorecard } from "./components/ThreeAxisScorecard";
import { VerbatimCodeModal } from "./components/VerbatimCodeModal";

const DEFAULT_BUNDLE_PATH = "./render_bundle.json";
const DEFAULT_VIDEO_PATH = "./video.mp4";

export function App() {
  const [bundle, setBundle] = useState<RenderBundle | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [currentFrame, setCurrentFrame] = useState<number>(0);
  const [inspectedFact, setInspectedFact] = useState<VerifiedFact | null>(null);
  const [ledgerOpen, setLedgerOpen] = useState<boolean>(false);

  useEffect(() => {
    let cancelled = false;
    async function loadStaticBundle() {
      try {
        const res = await fetch(DEFAULT_BUNDLE_PATH, { cache: "no-store" });
        if (!res.ok) {
          throw new Error(`HTTP ${res.status} while loading ${DEFAULT_BUNDLE_PATH}`);
        }
        const parsed = (await res.json()) as RenderBundle;
        if (!cancelled) {
          setBundle(parsed);
          setLoadError(null);
        }
      } catch (err) {
        if (!cancelled) {
          const message = err instanceof Error ? err.message : String(err);
          setLoadError(message);
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }
    void loadStaticBundle();
    return () => {
      cancelled = true;
    };
  }, []);

  const handleLocalBundleUpload = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) {
      return;
    }
    try {
      const text = await file.text();
      const parsed = JSON.parse(text) as RenderBundle;
      setBundle(parsed);
      setLoadError(null);
      setCurrentFrame(0);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      setLoadError(`无法解析本地 JSON：${message}`);
    }
  };

  const auditContext = useMemo(() => {
    if (!bundle) {
      return { scene: null, beat: null, facts: [] };
    }
    return resolveActiveAuditContext(bundle, currentFrame);
  }, [bundle, currentFrame]);

  if (loading) {
    return (
      <div className="showroom-shell">
        <main className="showroom-main">
          <div className="card empty-state">正在加载静态审计包 `./render_bundle.json` …</div>
        </main>
      </div>
    );
  }

  if (!bundle) {
    return (
      <div className="showroom-shell">
        <header className="showroom-header">
          <div className="header-brand">
            <h1 className="header-title">repo2video · Auditable Source Evidence Showroom</h1>
            <p className="header-subtitle">Zero-Backend Static Audit SPA</p>
          </div>
        </header>
        <main className="showroom-main">
          <div className="card empty-state">
            <h2 style={{ marginTop: 0 }}>未自动加载到 `./render_bundle.json`</h2>
            <p>{loadError ?? "请通过静态 HTTP 服务器打开 dist/showroom/，或手动选择本地 render_bundle.json。"}</p>
            <label className="btn btn-primary" style={{ marginTop: 12 }}>
              选择本地 render_bundle.json
              <input
                type="file"
                accept="application/json,.json"
                onChange={(e) => {
                  void handleLocalBundleUpload(e);
                }}
                style={{ display: "none" }}
              />
            </label>
          </div>
        </main>
      </div>
    );
  }

  const degradedCount = bundle.gate_ledger.degraded_scene_ids?.length ?? 0;

  return (
    <div className="showroom-shell">
      <header className="showroom-header">
        <div className="header-brand">
          <div className="header-title-row">
            <h1 className="header-title">{bundle.repo_manifest.repo_name}</h1>
            <span className="mono-pill">commit {bundle.repo_manifest.commit_sha.slice(0, 10)}</span>
            <span className="mono-pill">run {bundle.run_id}</span>
            {degradedCount > 0 ? (
              <span className="badge badge-claimed">{degradedCount} DEGRADED</span>
            ) : (
              <span className="badge badge-verified">ALL GATES CLEAN</span>
            )}
          </div>
          <p className="header-subtitle">{bundle.fact_store.repo_one_liner}</p>
        </div>

        <div className="header-actions">
          <button type="button" className="btn btn-primary" onClick={() => setLedgerOpen(true)}>
            Gate A/B Self-Healing Ledger
          </button>
          <label className="btn btn-ghost">
            Load Bundle JSON
            <input
              type="file"
              accept="application/json,.json"
              onChange={(e) => {
                void handleLocalBundleUpload(e);
              }}
              style={{ display: "none" }}
            />
          </label>
        </div>
      </header>

      <main className="showroom-main">
        <ThreeAxisScorecard
          summary={bundle.gate_ledger.quality_summary}
          totalGateARuns={bundle.gate_ledger.total_gate_a_runs}
          totalGateBRuns={bundle.gate_ledger.total_gate_b_runs}
        />

        <div className="workspace-grid">
          <SyncedPlayer
            bundle={bundle}
            videoSrc={DEFAULT_VIDEO_PATH}
            currentFrame={currentFrame}
            auditContext={auditContext}
            onFrameChange={setCurrentFrame}
          />

          <FactEvidencePanel
            allFacts={bundle.fact_store.facts}
            activeFacts={auditContext.facts}
            activeBeatId={auditContext.beat?.beat_id ?? null}
            onInspectFact={setInspectedFact}
          />
        </div>
      </main>

      <VerbatimCodeModal fact={inspectedFact} onClose={() => setInspectedFact(null)} />

      <GateSelfHealingDrawer
        open={ledgerOpen}
        ledger={bundle.gate_ledger}
        onClose={() => setLedgerOpen(false)}
      />
    </div>
  );
}
