"""原子文件落盘与确定性 SHA-256 摘要原语。"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import time
import uuid
from pathlib import Path
from typing import Any


def sha256_bytes(data: bytes) -> str:
    """计算原始字节序列的精确十六进制 SHA-256 指纹。"""
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    """计算 UTF-8 文本的 SHA-256（仅用于配置与 JSON 序列化指纹；源码切片一律使用 sha256_bytes）。"""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return sha256_bytes(normalized.encode("utf-8"))


def canonical_json_sha256(payload: Any) -> str:
    """对任意 JSON 兼容结构执行键排序规范化序列化并计算 SHA-256（用于 StageFingerprint.config_hash）。"""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256_bytes(canonical.encode("utf-8"))


def sha256_file(path: Path) -> str:
    """流式计算文件的原始字节 SHA-256 指纹。"""
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def atomic_write_text(path: Path, content: str) -> None:
    """同目录临时文件 + os.replace 原子写入 UTF-8 LF 文本，避免崩溃留下半写损坏文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = content.replace("\r\n", "\n").replace("\r", "\n")
    tmp_path = path.with_name(f".{path.name}.tmp-{os.getpid()}-{uuid.uuid4().hex[:8]}")
    try:
        tmp_path.write_text(normalized, encoding="utf-8", newline="")
        try:
            os.replace(tmp_path, path)
        except PermissionError:
            time.sleep(0.05)
            os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            with contextlib.suppress(OSError):
                tmp_path.unlink()


def atomic_write_json(path: Path, payload: Any) -> tuple[str, int]:
    """将对象以确定性缩进原子写入 JSON，返回 `(raw_bytes_sha256, byte_length)`。"""
    serialized = json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=False) + "\n"
    atomic_write_text(path, serialized)
    encoded = serialized.encode("utf-8")
    return sha256_bytes(encoded), len(encoded)


def read_json(path: Path) -> Any:
    """读取 UTF-8 JSON 文件。"""
    return json.loads(path.read_text(encoding="utf-8"))
