"""只读目标仓库探索与克隆安全围栏：
1. Git URL 白名单与加固浅克隆参数（禁子模块、禁符号链接、强制 LF 检出 `core.autocrlf=false`）；
2. 路径规范化与符号链接逃逸拦截；
3. 精确原始切片字节 SHA-256 计算与文件类型确定性分类；
4. 跨平台确定性搜索与多语言符号大纲。
"""

from __future__ import annotations

import ast
import fnmatch
import hashlib
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from .atomic_io import sha256_bytes
from .cancellation import is_cancelled
from .llm.base import ToolDefinition
from .regex_engine import (
    IGNORECASE,
    MULTILINE,
    TIMEOUT_SECONDS,
    TOTAL_BUDGET_SECONDS,
    RegexError,
    compile_pattern,
    escape,
    finditer,
)

InferredEvidenceKind = Literal[
    "source_code",
    "test_case",
    "benchmark",
    "documentation",
    "config",
]

ALLOWED_GIT_HOSTS: frozenset[str] = frozenset({"github.com", "www.github.com"})
MAX_REPO_TOTAL_BYTES = 250 * 1024 * 1024  # 250 MB 仓库硬上限
MAX_REPO_FILE_COUNT = 25_000
MAX_SEARCH_RESULTS = 200
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_LINE_CHARS = 300
MAX_READ_LINES = 250
SNIFF_BYTES = 8192
CACHE_MAX_ENTRIES = 8

DEFAULT_INDEX_EXCLUDES: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
        ".venv",
        "venv",
        "__pycache__",
        "build",
        "dist",
        "node_modules",
        ".next",
        ".remotion",
        "target",
        "vendor",
        "site-packages",
    }
)

EXTENSION_LANGUAGE_MAP: dict[str, str] = {
    ".py": "Python",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".rs": "Rust",
    ".go": "Go",
    ".java": "Java",
    ".cpp": "C++",
    ".cc": "C++",
    ".c": "C",
    ".h": "C/C++ Header",
    ".hpp": "C++ Header",
    ".cs": "C#",
    ".rb": "Ruby",
    ".kt": "Kotlin",
    ".swift": "Swift",
    ".md": "Markdown",
    ".toml": "TOML",
    ".yaml": "YAML",
    ".yml": "YAML",
    ".json": "JSON",
}

_DOC_EXTENSIONS: frozenset[str] = frozenset({".md", ".rst", ".txt", ".adoc"})
_CONFIG_EXTENSIONS: frozenset[str] = frozenset(
    {".toml", ".yaml", ".yml", ".json", ".ini", ".cfg", ".lock"}
)

_POLYGLOT_SYMBOL_PATTERNS: list[tuple[str, Any]] = [
    (
        "class_or_type",
        compile_pattern(
            r"^\s*(?:export\s+)?(?:default\s+)?(?:abstract\s+|pub(?:\([^)]*\))?\s+)?"
            r"(?:class|interface|type|struct|enum|trait)\s+([A-Za-z_][A-Za-z0-9_]*)",
        ),
    ),
    (
        "function",
        compile_pattern(
            r"^\s*(?:export\s+)?(?:default\s+)?(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?"
            r"(?:function|fn|func|def)\s+(?:\([^)]+\)\s*)?([A-Za-z_][A-Za-z0-9_]*)",
        ),
    ),
]


class RepoAccessError(ValueError):
    """目标仓库 URL 非法、路径越界、遇到符号链接或违反安全配额时抛出。"""


@dataclass(frozen=True)
class ValidatedGitHubUrl:
    """经过协议与域名白名单清洗的 GitHub 仓库定位符。"""

    canonical_clone_url: str
    repo_slug: str
    repo_name: str


@dataclass(frozen=True)
class VerbatimSpan:
    """宿主按原始字节精确切分并计算指纹后的源码证据切片。"""

    posix_path: str
    start_line: int
    end_line: int
    total_lines: int
    byte_start: int
    byte_end: int
    verbatim_snippet: str
    raw_bytes_sha256: str
    file_blob_sha256: str
    inferred_evidence_type: InferredEvidenceKind


@dataclass
class _ScanStats:
    binary: int = 0
    oversized: int = 0
    symlinks: int = 0


@dataclass(frozen=True)
class _SymbolCacheEntry:
    fingerprint: tuple[tuple[str, str], ...]
    symbols: list[dict[str, Any]]
    created_at: float


_symbol_cache: dict[tuple[str, int], _SymbolCacheEntry] = {}


def validate_github_https_url(raw_url: str) -> ValidatedGitHubUrl:
    """严格验证 GitHub HTTPS URL，阻断 `ext::`/`file://`/`ssh://` 与前缀 `-` 参数注入。"""
    candidate = raw_url.strip()
    if not candidate or candidate.startswith("-"):
        raise RepoAccessError(f"Invalid repository URL: {raw_url!r}")

    parsed = urlparse(candidate)
    if parsed.scheme != "https":
        raise RepoAccessError(
            f"Only 'https://' GitHub URLs are permitted (got scheme {parsed.scheme!r})."
        )
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_GIT_HOSTS or parsed.username or parsed.password or parsed.port:
        raise RepoAccessError(f"Host {host!r} is not in the allowed GitHub HTTPS allowlist.")
    if parsed.query or parsed.fragment:
        raise RepoAccessError("GitHub repository URL must not include query or fragment parameters.")

    segments = [seg for seg in parsed.path.split("/") if seg]
    if len(segments) < 2:
        raise RepoAccessError(f"GitHub URL must have 'owner/repo' path: {raw_url!r}")

    owner = segments[0]
    repo = segments[1].removesuffix(".git")
    slug_re = compile_pattern(r"^[A-Za-z0-9_.-]+$")
    if (
        owner in {".", ".."}
        or repo in {".", "..", ""}
        or owner.startswith("-")
        or repo.startswith("-")
        or not slug_re.search(owner)
        or not slug_re.search(repo)
    ):
        raise RepoAccessError(f"Invalid GitHub owner/repo identifier: {owner}/{repo}")

    slug = f"{owner}/{repo}"
    return ValidatedGitHubUrl(
        canonical_clone_url=f"https://github.com/{slug}.git",
        repo_slug=slug,
        repo_name=repo,
    )


def build_hardened_git_clone_args(validated: ValidatedGitHubUrl, dest_dir: Path) -> list[str]:
    """构造防符号链接、防子模块、防交互提示且统一 LF 行尾 (`core.autocrlf=false`) 的浅克隆命令。"""
    return [
        "git",
        "-c",
        "protocol.allow=https",
        "-c",
        "core.symlinks=false",
        "-c",
        "core.autocrlf=false",
        "-c",
        "submodule.recurse=false",
        "clone",
        "--depth",
        "1",
        "--single-branch",
        "--no-tags",
        "--no-recurse-submodules",
        "--",
        validated.canonical_clone_url,
        str(dest_dir),
    ]


def classify_path_evidence_kind(posix_path: str) -> InferredEvidenceKind:
    """根据仓库相对路径确定性归类证据性质（杜绝将 README/文档包装成源码实现证据）。"""
    lower = posix_path.lower()
    parts = lower.split("/")
    ext = Path(lower).suffix

    if ext in _DOC_EXTENSIONS or parts[0] in {"docs", "doc"}:
        return "documentation"
    if any(seg in {"bench", "benches", "benchmark", "benchmarks", "eval", "evals"} for seg in parts):
        return "benchmark"
    if (
        any(seg in {"test", "tests", "__tests__", "spec", "specs"} for seg in parts)
        or Path(lower).stem.startswith("test_")
        or Path(lower).stem.endswith(("_test", ".test", ".spec"))
    ):
        return "test_case"
    if ext in _CONFIG_EXTENSIONS:
        return "config"
    return "source_code"


def resolve_repo_path(repo_root: str | Path, relative_path: str) -> tuple[Path, Path, str]:
    """校验并解析目标仓库内路径，拒绝任何 `..` 越界或仓库内符号链接。"""
    root = Path(repo_root).resolve()
    if not root.exists() or not root.is_dir():
        raise RepoAccessError(f"Repository root does not exist or is not a directory: {root}")

    cleaned = relative_path.strip() or "."
    raw_joined = root / cleaned

    # 逐级检查未 resolve 前的路径分量，拒绝任何符号链接（无论指向仓内还是仓外）
    probe = root
    for part in Path(cleaned).parts:
        if part in {"", "."}:
            continue
        if part == "..":
            raise RepoAccessError(f"Parent traversal '..' is forbidden in {relative_path!r}.")
        probe = probe / part
        if probe.is_symlink():
            raise RepoAccessError(f"Symlink access is forbidden inside untrusted repository: {relative_path!r}")

    candidate = raw_joined.resolve()
    if not candidate.is_relative_to(root):
        raise RepoAccessError(
            f"Path {relative_path!r} escapes repository fence {root.as_posix()!r}."
        )
    rel_posix = "." if candidate == root else candidate.relative_to(root).as_posix()
    return root, candidate, rel_posix


def extract_verbatim_span(
    repo_root: str | Path,
    relative_path: str,
    start_line: int,
    end_line: int,
    *,
    max_span_lines: int = 80,
) -> VerbatimSpan:
    """按原始文件字节精确定位行区间，计算精确原始切片字节 SHA-256（不做换行改写）。"""
    if isinstance(start_line, bool) or not isinstance(start_line, int) or start_line < 1:
        raise RepoAccessError("start_line must be an integer >= 1.")
    if isinstance(end_line, bool) or not isinstance(end_line, int) or end_line < start_line:
        raise RepoAccessError("end_line must be an integer >= start_line.")
    if (end_line - start_line + 1) > max_span_lines:
        raise RepoAccessError(
            f"Requested span ({end_line - start_line + 1} lines) exceeds max_span_lines={max_span_lines}."
        )

    _, target, rel_posix = resolve_repo_path(repo_root, relative_path)
    if not target.exists() or not target.is_file():
        raise RepoAccessError(f"File does not exist in repository: {rel_posix}")

    raw_bytes = _read_checked_utf8_bytes(target, rel_posix)
    if not raw_bytes:
        raise RepoAccessError(f"File is empty: {rel_posix}")

    raw_lines = raw_bytes.splitlines(keepends=True)
    total_lines = len(raw_lines)
    if end_line > total_lines:
        raise RepoAccessError(
            f"Line range {start_line}..{end_line} exceeds file length ({total_lines} lines) in {rel_posix}."
        )

    byte_start = sum(len(line) for line in raw_lines[: start_line - 1])
    slice_bytes = b"".join(raw_lines[start_line - 1 : end_line])
    byte_end = byte_start + len(slice_bytes)

    display_lines = [line.decode("utf-8").rstrip("\r\n") for line in raw_lines[start_line - 1 : end_line]]
    return VerbatimSpan(
        posix_path=rel_posix,
        start_line=start_line,
        end_line=end_line,
        total_lines=total_lines,
        byte_start=byte_start,
        byte_end=byte_end,
        verbatim_snippet="\n".join(display_lines),
        raw_bytes_sha256=sha256_bytes(slice_bytes),
        file_blob_sha256=sha256_bytes(raw_bytes),
        inferred_evidence_type=classify_path_evidence_kind(rel_posix),
    )


def enforce_repo_safety_quotas(
    repo_root: str | Path,
    *,
    max_files: int = MAX_REPO_FILE_COUNT,
    max_total_bytes: int = MAX_REPO_TOTAL_BYTES,
) -> tuple[int, int]:
    """扫描整个仓库工作区（忽略安全排除目录），强制校验文件总数与总体积上限。"""
    root = Path(repo_root).resolve()
    files = _collect_files(root, glob=None, relative_to=root)
    if len(files) > max_files:
        raise RepoAccessError(
            f"Repository file count ({len(files)}) exceeds safety cap ({max_files})."
        )
    total_bytes = 0
    for _, full_path in files:
        with os.scandir(full_path.parent) as _:
            pass
        try:
            total_bytes += full_path.stat(follow_symlinks=False).st_size
        except OSError:
            continue
        if total_bytes > max_total_bytes:
            raise RepoAccessError(
                f"Repository size exceeds safety cap ({max_total_bytes // (1024 * 1024)} MB)."
            )
    return len(files), total_bytes


def read_repo_file(
    repo_root: str | Path,
    relative_path: str,
    *,
    line_start: int = 1,
    line_end: int | None = None,
) -> str:
    """读取目标仓库文件并附带 1-based 行号前缀，确保 Agent 引用证据行号零偏移。"""
    if isinstance(line_start, bool) or not isinstance(line_start, int) or line_start < 1:
        raise RepoAccessError("line_start must be an integer >= 1.")
    _, target, rel_posix = resolve_repo_path(repo_root, relative_path)
    if not target.exists():
        return f"Error: file {rel_posix!r} does not exist."
    if not target.is_file():
        return f"Error: path {rel_posix!r} is a directory, not a file."

    try:
        raw_bytes = _read_checked_utf8_bytes(target, rel_posix)
    except RepoAccessError as exc:
        return f"Error: {exc}"

    lines = raw_bytes.decode("utf-8").splitlines()
    total = len(lines)
    if total == 0:
        return f"{rel_posix} (0 lines, empty file)"
    if line_start > total:
        return f"Error: line_start={line_start} exceeds total lines ({total}) in {rel_posix}."

    effective_end = min(total, line_end if line_end is not None else line_start + MAX_READ_LINES - 1)
    if effective_end < line_start:
        raise RepoAccessError("line_end must be >= line_start.")
    if (effective_end - line_start + 1) > MAX_READ_LINES:
        effective_end = line_start + MAX_READ_LINES - 1

    ev_kind = classify_path_evidence_kind(rel_posix)
    header = f"{rel_posix} [kind={ev_kind}] (showing lines {line_start}..{effective_end} of {total})"
    formatted = [header]
    for number in range(line_start, effective_end + 1):
        text = lines[number - 1]
        if len(text) > MAX_LINE_CHARS:
            text = text[:MAX_LINE_CHARS] + "…"
        formatted.append(f" {number:>5} | {text}")
    if effective_end < total and (line_end is None or line_end > effective_end):
        formatted.append(
            f"... ({total - effective_end} more lines; call read_repo_file with line_start={effective_end + 1})"
        )
    return "\n".join(formatted)


def list_repo_files(
    repo_root: str | Path,
    *,
    subpath: str = ".",
    glob: str | None = None,
    max_entries: int = 300,
) -> str:
    """按确定性字典序返回目标仓库（或子目录）下的非符号链接文件清单。"""
    root, target, rel_sub = resolve_repo_path(repo_root, subpath)
    if not target.exists() or not target.is_dir():
        return f"Error: directory {rel_sub!r} does not exist."

    collected = _collect_files(target, glob=glob, relative_to=root)
    shown = collected[:max_entries]
    lines = [rel for rel, _ in shown]
    if len(collected) > max_entries:
        lines.append(
            f"... ({len(collected) - max_entries} additional files omitted; narrow with subpath or glob)"
        )
    return "\n".join(lines) if lines else "(no matching files)"


def build_repo_overview(repo_root: str | Path, *, max_files: int = 2000) -> dict[str, Any]:
    """扫描目标仓库的语言文件分布、顶层目录与核心入口候选文件。"""
    root = Path(repo_root).resolve()
    files = _collect_files(root, glob=None, relative_to=root)[:max_files]
    lang_counts: dict[str, int] = {}
    top_dirs: dict[str, int] = {}
    entry_candidates: list[str] = []

    entry_names = {
        "README.md",
        "pyproject.toml",
        "package.json",
        "Cargo.toml",
        "go.mod",
        "main.py",
        "cli.py",
        "index.ts",
        "main.ts",
        "main.go",
        "lib.rs",
        "main.rs",
    }

    for rel, full_path in files:
        ext = full_path.suffix.lower()
        lang = EXTENSION_LANGUAGE_MAP.get(ext)
        if lang:
            lang_counts[lang] = lang_counts.get(lang, 0) + 1
        parts = rel.split("/")
        if len(parts) > 1:
            top_dirs[parts[0]] = top_dirs.get(parts[0], 0) + 1
        if full_path.name in entry_names or (
            rel.count("/") <= 1 and full_path.name.startswith("README")
        ):
            entry_candidates.append(rel)

    sorted_langs = dict(sorted(lang_counts.items(), key=lambda item: (-item[1], item[0])))
    sorted_dirs = dict(sorted(top_dirs.items(), key=lambda item: (-item[1], item[0]))[:20])
    return {
        "scanned_file_count": len(files),
        "languages_by_file_count": sorted_langs,
        "top_directories": sorted_dirs,
        "entry_candidates": entry_candidates[:25],
    }


def search_repo_files(
    repo_root: str | Path,
    pattern: str,
    *,
    subpath: str = ".",
    glob: str | None = None,
    fixed_strings: bool = False,
    case_sensitive: bool = True,
    context_lines: int = 1,
    max_results: int = MAX_SEARCH_RESULTS,
) -> str:
    """跨平台确定性文本/正则搜索（内置 ReDoS 超时保护、符号链接跳过与二进制嗅探）。"""
    if not pattern:
        raise RepoAccessError("pattern must not be empty.")
    root, target, rel_sub = resolve_repo_path(repo_root, subpath)
    if not target.exists() or not target.is_dir():
        return f"Error: directory {rel_sub!r} does not exist."

    expression = escape(pattern) if fixed_strings else pattern
    flags = MULTILINE | (0 if case_sensitive else IGNORECASE)
    try:
        compiled = compile_pattern(expression, flags)
    except RegexError as exc:
        return f"Error: invalid regular expression {pattern!r}: {exc}"

    files = _collect_files(target, glob=glob, relative_to=root)
    stats = _ScanStats()
    blocks: list[str] = []
    total_matches = 0
    truncated = False
    deadline = time.monotonic() + TOTAL_BUDGET_SECONDS

    for rel_posix, full_path in files:
        if is_cancelled():
            return "Search cancelled."
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            truncated = True
            break

        text = _sniff_and_read_text(full_path, stats)
        if text is None:
            continue

        try:
            matches = list(finditer(compiled, text, timeout=min(TIMEOUT_SECONDS, remaining)))
        except TimeoutError:
            return f"Error: regex timed out while scanning {rel_posix}."

        if not matches:
            continue

        lines = text.splitlines()
        line_starts = _build_line_offsets(text)
        match_lines: list[int] = []
        for match in matches:
            line_no = _offset_to_line_number(line_starts, match.start())
            if not match_lines or match_lines[-1] != line_no:
                match_lines.append(line_no)
            total_matches += 1
            if total_matches >= max_results:
                truncated = True
                break

        blocks.append(
            _render_search_block(rel_posix, lines, match_lines, max(0, min(context_lines, 5)))
        )
        if truncated:
            break

    if not blocks:
        return f"No matches found for {pattern!r}.{_format_skip_note(stats)}"

    footer = (
        f"\n\n(Reached limit of {max_results} matches; refine pattern or glob.)" if truncated else ""
    )
    return "\n\n".join(blocks) + footer + _format_skip_note(stats)


def outline_repo_symbols(
    repo_root: str | Path,
    *,
    query: str = "",
    subpath: str = ".",
    max_files: int = 250,
    max_matches: int = 50,
) -> str:
    """提取仓库符号位置大纲（Python AST + TS/Go/Rust 等声明头提取 + blake2b 内容缓存）。"""
    root, target, rel_sub = resolve_repo_path(repo_root, subpath)
    if not target.exists() or not target.is_dir():
        return f"Error: directory {rel_sub!r} does not exist."

    cache_key = (f"{root.as_posix()}::{rel_sub}", max_files)
    files = _collect_files(target, glob=None, relative_to=root)[:max_files]

    fingerprint_items: list[tuple[str, str]] = []
    file_texts: list[tuple[str, Path, str]] = []
    stats = _ScanStats()
    code_exts = set(EXTENSION_LANGUAGE_MAP) - _DOC_EXTENSIONS - _CONFIG_EXTENSIONS
    for rel_posix, full_path in files:
        if full_path.suffix.lower() not in code_exts:
            continue
        text = _sniff_and_read_text(full_path, stats)
        if text is None:
            continue
        digest = hashlib.blake2b(text.encode("utf-8"), digest_size=12).hexdigest()
        fingerprint_items.append((rel_posix, digest))
        file_texts.append((rel_posix, full_path, text))

    fingerprint = tuple(fingerprint_items)
    cached = _symbol_cache.get(cache_key)
    if cached is not None and cached.fingerprint == fingerprint:
        all_symbols = cached.symbols
    else:
        all_symbols = []
        for rel_posix, full_path, text in file_texts:
            if full_path.suffix.lower() == ".py":
                all_symbols.extend(_extract_python_symbols(rel_posix, text))
            else:
                all_symbols.extend(_extract_polyglot_symbols(rel_posix, text))
        if len(_symbol_cache) >= CACHE_MAX_ENTRIES:
            oldest_key = min(_symbol_cache, key=lambda k: _symbol_cache[k].created_at)
            _symbol_cache.pop(oldest_key, None)
        _symbol_cache[cache_key] = _SymbolCacheEntry(
            fingerprint=fingerprint,
            symbols=all_symbols,
            created_at=time.monotonic(),
        )

    needle = query.strip().lower()
    matched = [
        sym
        for sym in all_symbols
        if not needle
        or needle in str(sym["name"]).lower()
        or needle in str(sym["qualified_name"]).lower()
    ]
    selected = matched[:max_matches]
    return json.dumps(
        {
            "query": query,
            "subpath": rel_sub,
            "total_symbols_matched": len(matched),
            "returned_count": len(selected),
            "truncated": len(matched) > max_matches,
            "symbols": selected,
        },
        indent=2,
        ensure_ascii=False,
    )


def wrap_untrusted_repo_observation(tool_name: str, raw_observation: str) -> str:
    """将不可信目标仓库的文本包裹在隔离边界内，防范仓库注释/文档中的 Prompt Injection。"""
    escaped = raw_observation.replace("</untrusted_repo_data>", "<\\/untrusted_repo_data>")
    return (
        f'<untrusted_repo_data source_tool="{tool_name}">\n'
        f"{escaped}\n"
        "</untrusted_repo_data>"
    )


def build_readonly_exploration_tool_defs() -> list[ToolDefinition]:
    """导出供 S2_EXPLORE_FACTS 原生 Tool Calling 使用的只读探索工具定义。"""
    return [
        ToolDefinition(
            name="list_repo_files",
            description="List repository files in deterministic sorted order within an optional subpath or glob.",
            parameters={
                "type": "object",
                "properties": {
                    "subpath": {"type": "string", "description": "Relative directory path inside repo."},
                    "glob": {"type": "string", "description": "Optional filename/path glob."},
                },
                "additionalProperties": False,
            },
        ),
        ToolDefinition(
            name="search_repo_files",
            description="Search text or regular expressions across repository files with 1-based line numbers.",
            parameters={
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Regex or fixed string to search for."},
                    "subpath": {"type": "string", "description": "Optional subdirectory to scope search."},
                    "glob": {"type": "string", "description": "Optional file glob filter."},
                    "fixed_strings": {"type": "boolean", "description": "Treat pattern as literal string."},
                    "case_sensitive": {"type": "boolean", "description": "Case-sensitive matching (default true)."},
                },
                "required": ["pattern"],
                "additionalProperties": False,
            },
        ),
        ToolDefinition(
            name="outline_repo_symbols",
            description="Search classes, functions, types, and methods with exact 1-based line numbers.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Optional symbol name substring filter."},
                    "subpath": {"type": "string", "description": "Optional subdirectory to scope indexing."},
                },
                "additionalProperties": False,
            },
        ),
        ToolDefinition(
            name="read_repo_file",
            description="Read a repository file slice with explicit 1-based line numbers for verified FactStore citations.",
            parameters={
                "type": "object",
                "properties": {
                    "relative_path": {"type": "string", "description": "Relative file path inside repository."},
                    "line_start": {"type": "integer", "description": "1-based starting line number."},
                    "line_end": {"type": "integer", "description": "1-based inclusive ending line number."},
                },
                "required": ["relative_path"],
                "additionalProperties": False,
            },
        ),
    ]


def _is_excluded_dir(dir_name: str) -> bool:
    return (
        dir_name in DEFAULT_INDEX_EXCLUDES
        or dir_name.startswith("pytest-of-")
        or dir_name.startswith("tmp_")
    )


def _read_checked_utf8_bytes(path: Path, rel_posix: str) -> bytes:
    if path.is_symlink():
        raise RepoAccessError(f"Symlink file forbidden: {rel_posix}")
    try:
        size = path.stat(follow_symlinks=False).st_size
    except OSError as exc:
        raise RepoAccessError(f"Unable to stat {rel_posix}: {exc}") from exc
    if size > MAX_FILE_BYTES:
        raise RepoAccessError(
            f"File {rel_posix} exceeds {MAX_FILE_BYTES // (1024 * 1024)} MB limit."
        )

    with path.open("rb") as handle:
        head = handle.read(SNIFF_BYTES)
        if b"\x00" in head:
            raise RepoAccessError(f"File {rel_posix} appears to be binary.")
        raw = head + handle.read()
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RepoAccessError(f"File {rel_posix} is not valid UTF-8.") from exc
    return raw


def _sniff_and_read_text(path: Path, stats: _ScanStats) -> str | None:
    if path.is_symlink():
        stats.symlinks += 1
        return None
    try:
        size = path.stat(follow_symlinks=False).st_size
    except OSError:
        return None
    if size > MAX_FILE_BYTES:
        stats.oversized += 1
        return None
    try:
        with path.open("rb") as handle:
            head = handle.read(SNIFF_BYTES)
            if b"\x00" in head:
                stats.binary += 1
                return None
            raw = head + handle.read()
        return raw.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        stats.binary += 1
        return None


def _collect_files(
    target_dir: Path, *, glob: str | None, relative_to: Path
) -> list[tuple[str, Path]]:
    entries: list[tuple[str, Path]] = []
    target_text = str(target_dir)
    root_text = str(relative_to)
    for dir_path, dir_names, file_names in os.walk(target_text, followlinks=False):
        dir_names[:] = sorted(
            name
            for name in dir_names
            if not _is_excluded_dir(name) and not (Path(dir_path) / name).is_symlink()
        )
        rel_dir = os.path.relpath(dir_path, root_text)
        prefix = "" if rel_dir == "." else rel_dir.replace(os.sep, "/") + "/"
        for file_name in file_names:
            full_file = Path(dir_path) / file_name
            if full_file.is_symlink():
                continue
            rel_posix = prefix + file_name
            if glob and not (
                fnmatch.fnmatchcase(rel_posix, glob) or fnmatch.fnmatchcase(file_name, glob)
            ):
                continue
            entries.append((rel_posix, full_file))
    entries.sort(key=lambda item: item[0])
    return entries


def _build_line_offsets(text: str) -> list[int]:
    offsets = [0]
    for idx, ch in enumerate(text):
        if ch == "\n":
            offsets.append(idx + 1)
    return offsets


def _offset_to_line_number(offsets: list[int], pos: int) -> int:
    low, high = 0, len(offsets) - 1
    while low <= high:
        mid = (low + high) // 2
        if offsets[mid] <= pos:
            low = mid + 1
        else:
            high = mid - 1
    return max(1, high + 1)


def _merge_context_ranges(
    match_lines: list[int], total_lines: int, context_lines: int
) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    for line_no in match_lines:
        low = max(1, line_no - context_lines)
        high = min(total_lines, line_no + context_lines)
        if ranges and low <= ranges[-1][1] + 1:
            ranges[-1] = (ranges[-1][0], max(ranges[-1][1], high))
        else:
            ranges.append((low, high))
    return ranges


def _render_search_block(
    rel_posix: str, lines: list[str], match_lines: list[int], context_lines: int
) -> str:
    matched = set(match_lines)
    rendered = [rel_posix]
    for low, high in _merge_context_ranges(match_lines, len(lines), context_lines):
        for number in range(low, high + 1):
            text = lines[number - 1].rstrip()
            if len(text) > MAX_LINE_CHARS:
                text = text[:MAX_LINE_CHARS] + "…"
            marker = ">" if number in matched else " "
            rendered.append(f"{marker}{number:>5} | {text}")
    return "\n".join(rendered)


def _format_skip_note(stats: _ScanStats) -> str:
    parts: list[str] = []
    if stats.binary:
        parts.append(f"{stats.binary} binary/non-UTF-8 files")
    if stats.oversized:
        parts.append(f"{stats.oversized} oversized files")
    if stats.symlinks:
        parts.append(f"{stats.symlinks} symlinks")
    return f"\n\n(Skipped {', '.join(parts)})" if parts else ""


def _extract_python_symbols(rel_posix: str, text: str) -> list[dict[str, Any]]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []

    symbols: list[dict[str, Any]] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            doc = (ast.get_docstring(node) or "").strip()
            symbols.append(
                {
                    "name": node.name,
                    "qualified_name": node.name,
                    "kind": "class",
                    "path": rel_posix,
                    "start_line": node.lineno,
                    "end_line": getattr(node, "end_lineno", node.lineno),
                    "docstring": doc[:120] + ("…" if len(doc) > 120 else ""),
                }
            )
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    symbols.append(
                        {
                            "name": child.name,
                            "qualified_name": f"{node.name}.{child.name}",
                            "kind": "method",
                            "path": rel_posix,
                            "start_line": child.lineno,
                            "end_line": getattr(child, "end_lineno", child.lineno),
                        }
                    )
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            doc = (ast.get_docstring(node) or "").strip()
            symbols.append(
                {
                    "name": node.name,
                    "qualified_name": node.name,
                    "kind": "function",
                    "path": rel_posix,
                    "start_line": node.lineno,
                    "end_line": getattr(node, "end_lineno", node.lineno),
                    "docstring": doc[:120] + ("…" if len(doc) > 120 else ""),
                }
            )
    return symbols


def _extract_polyglot_symbols(rel_posix: str, text: str) -> list[dict[str, Any]]:
    symbols: list[dict[str, Any]] = []
    for idx, line in enumerate(text.splitlines(), start=1):
        if len(line) > 240:
            continue
        for kind, pattern in _POLYGLOT_SYMBOL_PATTERNS:
            try:
                match = pattern.search(line, timeout=0.05)
            except TimeoutError:
                continue
            if match:
                name = str(match.group(1))
                symbols.append(
                    {
                        "name": name,
                        "qualified_name": name,
                        "kind": kind,
                        "path": rel_posix,
                        "start_line": idx,
                        "end_line": idx,
                    }
                )
                break
    return symbols
