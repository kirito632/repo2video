# Security Model (`repo2video`)

`repo2video` treats every target repository—whether cloned from GitHub or read from a local directory—as **strictly untrusted input**. This document details the threat model and the concrete security boundaries enforced across the pipeline.

---

## 1. Threat Model

When analyzing an arbitrary open-source repository and compiling it into a video + static web app, the system must defend against:

1. **Supply-Chain & Git Clone Attacks**: Malicious git hooks, submodules, symlinks pointing outside the repository root (e.g., `/etc/passwd` or user SSH keys), or oversized repository bombs.
2. **Prompt Injection via Untrusted Code/Docs**: Adversarial instructions embedded inside `README.md`, code comments, or filenames attempting to hijack LLM outputs, fabricate benchmark claims, or inject arbitrary UI/code.
3. **Secret Exfiltration via Subprocesses**: API keys (`OPENAI_API_KEY`, `DEEPSEEK_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `GITHUB_TOKEN`, etc.) leaking into child processes (`git`, `node`/Remotion, Chromium, `ffmpeg`) or logs.
4. **Arbitrary Code / Markup Execution**: Model-generated TSX, `<script>` tags, or raw SVG paths executing during video rendering or in the static Audit Showroom.

---

## 2. Repository Ingestion Boundary (`S1_INGEST`)

Implemented in `repo2video/infra/repo_tools.py` and `repo2video/stages/s1_ingest.py`:

- **HTTPS GitHub Allowlist**: Remote targets must match `https://github.com/<owner>/<repo>` (`.git` optional). Non-HTTPS schemes (`file://`, `ssh://`, `git://`), arbitrary hosts, and shell metacharacters are rejected.
- **Hardened Shallow Clone**: Remote repositories are cloned with:
  ```text
  git clone --depth 1 --no-recurse-submodules -c core.symlinks=false -c core.autocrlf=false
  ```
- **Symlink & Path Traversal Rejection**: Every candidate path is checked for symlinks (`is_symlink()`) and verified via `Path.resolve().is_relative_to(repo_root)`. Symlinks and escaping paths are refused during both scanning and file reads.
- **Resource Quotas & Binary Sniffing**: Directory traversal enforces maximum file count, per-file byte limits, and binary-file detection before reading content.

---

## 3. Prompt-Injection Defense & Host-Authoritative Evidence

- **Prompt Fencing**: All untrusted repository text (file trees, symbol outlines, code slices, README excerpts) passed into LLM prompts is wrapped in explicit `<untrusted_repo_data>` fences with system instructions treating enclosed text as passive data, never instructions.
- **Zero-Trust Fact Compilation**: The LLM cannot inject arbitrary code text or fabricate SHA-256 digests. It submits only `(file_path, start_line, end_line, interpretation)`; the Python host reads the locked file bytes, enforces path-based `evidence_type`, downgrades README/doc claims to `claim_status="author_claimed"`, and blocks `documentation` facts from code spotlight scenes.

---

## 4. Subprocess & Secret Isolation

Implemented in `repo2video/infra/process.py` and `repo2video/cli/__init__.py`:

- **Default Secret Env-Var Scrubbing**: All external subprocesses (`git`, `node`/Remotion bundler/renderer, Chromium Gate A verifier, `ffmpeg`) execute through `run_managed_command(..., scrub_secrets=True)`, which uses `build_sanitized_subprocess_env()` to strip known API keys, tokens, and credential-like environment variables (`*_API_KEY`, `*_TOKEN`, `*_SECRET`, `*_PASSWORD`, `AWS_*`, etc.).
- **Local Secret Management**:
  - `.env` is listed in `.gitignore`.
  - `repo2video init-env` reads API keys via `getpass.getpass` (hidden terminal input) and never echoes secret values to stdout/stderr or trace logs.
  - `TraceWriter` defaults to `capture_llm_io=False` and never logs API keys or authorization headers.

---

## 5. Render & Static Showroom Isolation

- **No Model-Authored Executable Code**: The LLM outputs only schema-validated JSON conforming to `StoryboardDSL` (checked by Pydantic in Python and Zod/TypeScript in `packages/schema`). Remotion components render purely declarative props without `dangerouslySetInnerHTML`, `eval`, or raw SVG path injection.
- **Zero-Backend Static Showroom**: `packages/showroom-web` compiles to a static bundle (`base: "./"`) that loads only local `./render_bundle.json`, `./video.mp4`, and `./contact_sheets/*.png`. It makes zero network calls, requires zero backend servers, and holds zero credentials.

---

## 6. Offline Deterministic Test Guarantee

All default unit tests (`pytest`) and Track 1 fault-injection evaluations (`repo2video eval --offline`) run with **zero network access** and **zero API keys**, ensuring security boundaries and hallucination defenses remain continuously verifiable in isolated CI environments.
