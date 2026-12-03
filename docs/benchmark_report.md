# repo2video Track 2 Real-Repository Benchmark Report

- Generated at: `2026-12-02T16:18:46.488875+00:00`
- Runs evaluated: `4` (C, Python, TypeScript)

## 1. Three-Axis Quality Scoreboard

| Run ID | Repo | Lang | Status | Video (s) | Verified / Claimed | Citation Cov | Entity Cov | Sync Err (ms) | Gate A 1st Pass | Visual (VLM) | Align (VLM) | Gate A/B Runs | Degraded |
|---|---|---|---|---:|---|---:|---:|---:|---:|---:|---:|---|---:|
| `dm_code_agent_v12_m7_live` | DM-Code-Agent | Python | `completed` | 92.5 | 12/10 | 100.00% | 100.00% | 13.333 | 100.0% | 5.83 | 4.33 | 4/12 | 4 |
| `esp32_v12_bench` | esp32-s3-edge-gateway | C | `completed` | 174.37 | 22/3 | 100.00% | 100.00% | 16.000 | 100.0% | 5.88 | 4.12 | 4/8 | 6 |
| `lujie_careerkit_v12_bench` | Lujie-Careerkit | TypeScript | `completed` | 147.7 | 23/2 | 100.00% | 100.00% | 14.667 | 100.0% | 6.40 | 5.20 | 4/10 | 3 |
| `esp32_quality_20261203` | esp32-s3-edge-gateway | C | `completed` | 69.4 | 23/2 | 100.00% | 100.00% | 13.333 | 100.0% | 8.00 | 8.60 | 1/5 | 0 |

## 2. Stage Timing, End-to-End Wall Time, Cache Savings & Cost

| Run ID | LLM Model | TTS | S1 (s) | S2 (s) | S3 (s) | S4 (s) | S5 (s) | S6 (s) | S7 (s) | E2E Wall (s) | Cache Hits | Est. Saved (s) | Tool Calls | Prompt / Completion / Cached Tokens | Est. LLM ($) | Est. TTS ($) | Total Cost ($) |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|
| `dm_code_agent_v12_m7_live` | `deepseek-flash` | `edge` | 0.43 | 26.406 | 17.168 | 32.534 | 21.481 | 241.561 | 283.376 | 596.172 | 48 | 818.49 | 78 | 561436/75083/414720 (636519) | $0.1512 | $0.0000 | $0.1512 |
| `esp32_v12_bench` | `deepseek-flash` | `edge` | 1.069 | 34.507 | 49.6 | 43.877 | 73.197 | 365.737 | 500.755 | 866.578 | 24 | 865.92 | 98 | 1141274/139582/902907 (1280856) | $0.2811 | $0.0000 | $0.2811 |
| `lujie_careerkit_v12_bench` | `deepseek-flash` | `edge` | 0.195 | 23.69 | 23.016 | 42.44 | 25.716 | 223.218 | 484.515 | 822.781 | 0 | 0.00 | 106 | 959589/70342/692224 (1029931) | $0.1980 | $0.0000 | $0.1980 |
| `esp32_quality_20261203` | `deepseek-flash` | `edge` | 1.985 | 56.173 | 45.845 | 9.903 | 26.095 | 62.372 | 214.505 | 416.969 | 0 | 0.00 | 123 | 1219515/51788/999936 (1271303) | $0.1862 | $0.0000 | $0.1862 |

## 3. Reproducible Run Manifests

| Run ID | Commit SHA | MP4 | Showroom | S7 Render Bundle SHA-256 |
|---|---|---|---|---|
| `dm_code_agent_v12_m7_live` | `d337eaa16db8` | yes | yes | `e8cfd3746f3d2484` |
| `esp32_v12_bench` | `609d17956631` | yes | yes | `abf414a696ccadc1` |
| `lujie_careerkit_v12_bench` | `c441cd5e539a` | yes | yes | `bc7173c452cdd0e9` |
| `esp32_quality_20261203` | `c26762dda0de` | yes | yes | `ab6f631480a84c4b` |
