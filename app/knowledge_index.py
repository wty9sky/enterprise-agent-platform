"""统一知识分块：父块保上下文、子块保召回、资产块保多模态。

所有导入路径共用本模块，解决三个老问题：
- 短段落被丢弃、超长句硬切导致内容缺失；
- 命中只有孤立子块，缺少父上下文；
- 图片/视频/表格只存原文，无法作为检索单元。
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

CHILD_MAX_CHARS = 720
CHILD_OVERLAP = 80
PARENT_MAX_CHARS = 2400
CONTEXT_CHARS = 180


@dataclass
class IndexChunk:
    id: str
    chunk_no: int
    content: str
    chunk_type: str = "child"  # parent | child | asset
    parent_id: str = ""
    context_text: str = ""
    content_hash: str = ""
    asset_kind: str = ""
    asset_ref: str = ""
    tokens: int = 0


def content_fingerprint(*parts: Any) -> str:
    payload = json.dumps(list(parts), ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"(?<=[。！？!?；;])\s*|\n+", text) if part.strip()]


def _window_chunks(text: str) -> list[str]:
    """句子边界优先，超长句才走硬边界并保留重叠；尾部 buffer 不丢弃。"""
    pieces: list[str] = []
    buffer = ""
    for sentence in _sentences(text):
        if len(sentence) > CHILD_MAX_CHARS:
            if buffer:
                pieces.append(buffer)
                buffer = buffer[-CHILD_OVERLAP:]
            start = 0
            while start < len(sentence):
                piece = sentence[start : start + CHILD_MAX_CHARS]
                pieces.append((buffer + piece).strip())
                buffer = piece[-CHILD_OVERLAP:]
                start += CHILD_MAX_CHARS - CHILD_OVERLAP
            continue
        candidate = f"{buffer}\n{sentence}".strip() if buffer else sentence
        if len(candidate) <= CHILD_MAX_CHARS:
            buffer = candidate
        else:
            pieces.append(buffer)
            buffer = (buffer[-CHILD_OVERLAP:] + "\n" + sentence).strip()
    if buffer:
        pieces.append(buffer)
    return pieces


def _parent_sections(text: str) -> list[str]:
    """按 Markdown 标题和段落聚合成父块，保留标题与段落边界。"""
    stripped = text.strip()
    if not stripped:
        return []
    sections = [part.strip() for part in re.split(r"\n(?=#{1,6}\s)", stripped) if part.strip()]
    parents: list[str] = []
    for section in sections:
        if len(section) <= PARENT_MAX_CHARS:
            parents.append(section)
            continue
        buffer = ""
        for paragraph in re.split(r"\n\s*\n", section):
            paragraph = paragraph.strip()
            if not paragraph:
                continue
            if len(buffer) + len(paragraph) + 2 <= PARENT_MAX_CHARS:
                buffer = f"{buffer}\n\n{paragraph}".strip()
            else:
                if buffer:
                    parents.append(buffer)
                buffer = paragraph
        if buffer:
            parents.append(buffer)
    return parents


def build_chunks(text: str, title: str, doc_id: str) -> list[IndexChunk]:
    """生成父块 + 子块；子块携带父块摘要作为 Contextual Retrieval 前缀。"""
    chunks: list[IndexChunk] = []
    seq = 0
    parent_no = 0
    for parent_text in _parent_sections(text):
        parent_id = f"{doc_id}-p{parent_no}"
        parent_no += 1
        chunks.append(
            IndexChunk(
                id=parent_id,
                chunk_no=seq,
                content=parent_text,
                chunk_type="parent",
                content_hash=content_fingerprint(parent_text),
                tokens=max(1, len(parent_text) // 4),
            )
        )
        seq += 1

        summary = parent_text[:CONTEXT_CHARS].replace("\n", " ").strip()
        context = f"{title.strip()}\n{summary}" if title.strip() else summary
        for piece in _window_chunks(parent_text):
            chunks.append(
                IndexChunk(
                    id=f"{doc_id}-c{seq:04d}",
                    chunk_no=seq,
                    content=piece,
                    chunk_type="child",
                    parent_id=parent_id,
                    context_text=context,
                    content_hash=content_fingerprint(piece),
                    tokens=max(1, len(piece) // 4),
                )
            )
            seq += 1
    return chunks


def build_asset_chunks(
    assets: list[dict[str, Any]], title: str, doc_id: str, start_no: int, parent_id: str = ""
) -> list[IndexChunk]:
    """图片/视频/表格登记为独立资产块，真实内容留在业务库，只索引可读描述。"""
    chunks: list[IndexChunk] = []
    for index, asset in enumerate(assets):
        kind = str(asset.get("kind") or "image")
        ref = str(asset.get("ref") or f"{kind}://{doc_id}/{index}")
        caption = str(asset.get("caption") or "").strip()
        content = f"[{kind} 资产] {caption or title}".strip()
        chunks.append(
            IndexChunk(
                id=f"{doc_id}-a{start_no + index:04d}",
                chunk_no=start_no + index,
                content=content,
                chunk_type="asset",
                parent_id=parent_id,
                context_text=title,
                content_hash=content_fingerprint(kind, ref, caption),
                asset_kind=kind,
                asset_ref=ref,
                tokens=max(1, len(content) // 4),
            )
        )
    return chunks
