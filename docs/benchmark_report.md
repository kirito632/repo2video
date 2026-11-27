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
