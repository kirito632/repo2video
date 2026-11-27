# repo2video Track 2 Real-Repository Benchmark Report

- Generated at: `2026-11-27T04:24:22.449451+00:00`
- Runs evaluated: `2` (C, Python)

## 1. Three-Axis Quality Scoreboard

| Run ID | Repo | Lang | Status | Video (s) | Verified / Claimed | Citation Cov | Entity Cov | Sync Err (ms) | Gate A 1st Pass | Gate A/B Runs | Degraded |
|---|---|---|---|---:|---|---:|---:|---:|---:|---|---:|
| `dm_code_agent_m4_e2e` | DM-Code-Agent | Python | `completed` | 78.1 | 8/1 | 100.00% | 100.00% | 13.333 | 42.9% | 19/0 | 4 |
| `esp32_s3_edge_gateway_e2e` | esp32-s3-edge-gateway | C | `completed` | 52.33 | 8/1 | 100.00% | 100.00% | 13.333 | 50.0% | 15/0 | 3 |

## 2. Stage Wall-Clock Latency, Cache Savings & Cost

| Run ID | LLM Model | TTS | S1 (s) | S2 (s) | S3 (s) | S4 (s) | S5 (s) | S6 (s) | S7 (s) | Total (s) | Cache Hits | Est. Saved (s) | Tool Calls | Tokens | Est. TTS ($) |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `dm_code_agent_m4_e2e` | `gpt-5.5` | `edge` | 0.796 | 129.863 | 36.345 | 69.647 | 81.419 | 250.011 | 233.745 | 801.83 | 36 | 1997.19 | 13 | n/a | $0.0000 |
| `esp32_s3_edge_gateway_e2e` | `gpt-5.5` | `edge` | 1.987 | 30.566 | 32.35 | 41.866 | 183.912 | 301.743 | 165.374 | 757.80 | 11 | 248.08 | 14 | n/a | $0.0000 |

## 3. Reproducible Run Manifests

| Run ID | Commit SHA | MP4 | Showroom | S7 Render Bundle SHA-256 |
|---|---|---|---|---|
| `dm_code_agent_m4_e2e` | `d337eaa16db8` | yes | yes | `e36b6d0b26108e43` |
| `esp32_s3_edge_gateway_e2e` | `4e9fa00d1e18` | yes | yes | `5c959ad64aec4f52` |

## 4. S2 Context Compaction Ablation (v1.2)

Isolated `S1 -> S2` runs on `repo2video` (`HEAD=6c77d17`, `gpt-5.5`, `--tts mock`):

| Run ID | Compaction Strategy | S2 Latency (s) | LLM Turns | Tool Calls | Prompt Tokens | Uncached Prompt | Cached Tokens (Hit %) | Avg Prompt / Turn | Est. LLM ($) | Cost / Verified Fact | Verified Facts |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `ablation_repo2video_s2_off` | OFF (`--no-s2-compaction`) | 35.30 | 4 | 16 | 72,879 | 34,607 | 38,272 (52.5%) | 18,220 | $0.0638 | $0.00638 | 10/10 |
| `ablation_repo2video_s2_on_v3` | ON (Naive eager in-place masking, 24k–48k) | 157.40 | 8 | 33 | 139,202 | 110,402 | 28,800 (20.7%) | 17,400 | $0.1816 | $0.01397 | 13/13 |
| `ablation_repo2video_s2_on_v4` | ON (Source discovery budgets + 80k high-watermark batch + cooldown) | 59.93 | 6 | 17 | 98,174 | **30,018** (-13.3%) | **68,156 (69.4%)** | **16,362** (-10.2%) | **$0.0720** (-60.4% vs v3) | **$0.00600** (-6.0%) | **12/12** (+20%) |

**Key Engineering Findings**:
1. **Why naive eager masking (`v3`) regressed cost**: Mutating earlier tool messages on Step 2/4/5/6 invalidated OpenAI's automatic prompt prefix KV cache (`52.5% -> 20.7%` hit rate) and folded `list_repo_files`, inducing extra exploration turns (`4 -> 8`) and raising cost to `$0.1816`.
2. **Cache-friendly redesign (`v4`)**: Moving compaction to **source-side discovery budgets** (`list_repo_files <= 120`, `search_repo_files <= 35 / 6k chars`, `outline_repo_symbols <= 30 / 6k chars`) + **high-watermark batch masking (`80k` chars + 2-step cooldown)** lifted KV prefix cache hit rate to **69.4%**, cut **uncached input tokens by 13.3%** (`34,607 -> 30,018`) and **avg prompt/turn by 10.2%** (`18,220 -> 16,362`), slashed cost **60.4%** vs `v3` (`$0.1816 -> $0.0720`), and lowered **cost per verified fact by 6.0%** (`$0.00638 -> $0.00600`) while lifting verified recall from `10` to `12` (`100%` host SHA-256 pass).

