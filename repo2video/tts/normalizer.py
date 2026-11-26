"""版本化技术术语口播转写归一化器（读写分离：仅作用于 TTS spoken_text，绝不篡改字幕 display_text）。"""

from __future__ import annotations

import re

NORMALIZER_VERSION = "1.0"

# 按长度降序/词边界匹配的确定性技术缩写转写词典
_ACRONYM_MAP: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bSHA-?256\b", re.IGNORECASE), "SHA 256"),
    (re.compile(r"\bJSONL\b", re.IGNORECASE), "JSON L"),
    (re.compile(r"\b(\d+)\s*fps\b", re.IGNORECASE), r"\1 帧每秒"),
    (re.compile(r"\bFFmpeg\b", re.IGNORECASE), "FF mpeg"),
    (re.compile(r"\bAST\b"), "A S T"),
    (re.compile(r"\bCLI\b"), "C L I"),
    (re.compile(r"\bTTS\b"), "T T S"),
    (re.compile(r"\bAPI\b"), "A P I"),
    (re.compile(r"\bDSL\b"), "D S L"),
    (re.compile(r"\bFSM\b"), "状态机"),
    (re.compile(r"\bPCM\b"), "P C M"),
    (re.compile(r"\bVLM\b"), "视觉大模型"),
)

_EXT_MAP: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"([A-Za-z0-9_]+)\.py\b"), r"\1 python 文件"),
    (re.compile(r"([A-Za-z0-9_]+)\.tsx?\b"), r"\1 TS 文件"),
    (re.compile(r"([A-Za-z0-9_]+)\.json\b"), r"\1 JSON 文件"),
    (re.compile(r"([A-Za-z0-9_]+)\.wav\b"), r"\1 音频文件"),
)


def normalize_spoken_text(raw_text: str) -> str:
    """将含代码标识符、下划线与 Markdown 符号的口播稿确定性清洗为适合 TTS 自然朗读的文本。"""
    text = raw_text.strip()
    text = text.replace("`", "").replace("**", "")

    for pattern, repl in _EXT_MAP:
        text = pattern.sub(repl, text)

    for pattern, repl in _ACRONYM_MAP:
        text = pattern.sub(repl, text)

    # 展开 snake_case 与路径分隔符（保留普通英文单词间空格）
    text = re.sub(r"[_/\\]+", " ", text)
    text = re.sub(r"\s{2,}", " ", text).strip()
    return text
