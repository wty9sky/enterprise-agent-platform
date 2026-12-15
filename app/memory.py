"""三层记忆。

1. 会话上下文：AgentScope 的 `AgentState.context` + 结构化压缩（不在这里做）；
2. `MEMORY.md`：Agent 自己维护的长期事实，落盘、跨会话、按轮注入系统提示；
3. 事实流水账：`plat_facts` 表，记录每轮发生了什么，供 `memory_recall` 检索与合规审计。

MEMORY.md 有大小上限，超出时按"最旧的段落先淘汰"，避免无限膨胀。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from agentscope.tool import FunctionTool

from app.tenancy import TenantContext

logger = logging.getLogger("agentplatform.memory")

MAX_MEMORY_CHARS = 16_000
PROMPT_MEMORY_CHARS = 2_000
_SECTION_SPLIT = re.compile(r"\n(?=## )")


@dataclass(slots=True)
class MemoryService:
    db: Any

    # ---- MEMORY.md ----------------------------------------------------
    def memory_path(self, ctx: TenantContext) -> Path:
        return ctx.agent_workspace / "MEMORY.md"

    def read_memory(self, ctx: TenantContext) -> str:
        path = self.memory_path(ctx)
        if not path.exists():
            return ""
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return ""

    def write_memory(self, ctx: TenantContext, content: str) -> None:
        """写入并裁剪：超过上限时丢弃最旧的段落，保留标题与最新内容。"""
        path = self.memory_path(ctx)
        path.parent.mkdir(parents=True, exist_ok=True)
        text = content.strip()
        if len(text) > MAX_MEMORY_CHARS:
            sections = _SECTION_SPLIT.split(text)
            head, body = sections[0], sections[1:]
            kept: list[str] = []
            total = len(head)
            for section in reversed(body):
                if total + len(section) > MAX_MEMORY_CHARS:
                    break
                kept.insert(0, section)
                total += len(section)
            text = "\n".join([head, *kept])
        path.write_text(text + ("\n" if text else ""), encoding="utf-8")

    def remember(self, ctx: TenantContext, title: str, content: str) -> str:
        """追加一个记忆段落；同名标题覆盖。"""
        existing = self.read_memory(ctx)
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        section = f"## {title.strip()[:80]}\n{content.strip()}\n\n_更新于 {stamp}_"
        if not existing:
            head = "# 长期记忆\n\n> Agent 自主维护的事实；每轮会摘取一部分注入系统提示。\n"
            updated = f"{head}\n{section}\n"
        else:
            parts = _SECTION_SPLIT.split(existing)
            head, body = parts[0], parts[1:]
            replaced = False
            new_body: list[str] = []
            for item in body:
                if item.startswith(f"## {title.strip()[:80]}"):
                    new_body.append(section)
                    replaced = True
                else:
                    new_body.append(item)
            if not replaced:
                new_body.append(section)
            updated = "\n".join([head, *new_body]) + "\n"
        self.write_memory(ctx, updated)
        return f"已记住「{title.strip()[:80]}」（{len(content)} 字）"

    def prompt_section(self, ctx: TenantContext) -> str:
        """把 MEMORY.md 的尾部（最新内容）注入系统提示。"""
        text = self.read_memory(ctx)
        if not text:
            return ""
        excerpt = text[-PROMPT_MEMORY_CHARS:]
        return f"\n\n<memory>\n以下是你在本工作区维护的长期记忆，可能过时，冲突时以当前对话为准：\n{excerpt}\n</memory>"

    # ---- 事实流水账 ---------------------------------------------------
    async def record_turn(
        self,
        ctx: TenantContext,
        *,
        user_message: str,
        assistant_text: str,
        tools: list[str] | None = None,
    ) -> None:
        """每轮结束写一条事实，用于回溯与 recall。"""
        keywords = " ".join(_keywords(user_message))[:400]
        content = (
            f"用户：{_clip(user_message, 400)}\n"
            f"回答：{_clip(assistant_text, 800)}"
            + (f"\n工具：{', '.join(tools[:12])}" if tools else "")
        )
        try:
            await self.db.execute(
                "INSERT INTO plat_facts (id, org_id, user_id, session_id, agent_id, ts, kind, "
                "content, keywords) VALUES (?, ?, ?, ?, ?, ?, 'turn', ?, ?)",
                (
                    uuid4().hex[:16],
                    ctx.org_id,
                    ctx.user_id,
                    ctx.session_id,
                    ctx.agent_id,
                    datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
                    content,
                    keywords,
                ),
            )
        except Exception:
            logger.exception("事实流水账写入失败（不影响本轮）")

    async def search_facts(self, ctx: TenantContext, query: str, limit: int = 5) -> list[dict[str, Any]]:
        """先按关键词命中，再按时间倒序；空查询返回最近几条。"""
        words = _keywords(query)
        sql = "SELECT * FROM plat_facts WHERE org_id = ? AND user_id = ?"
        params: list[Any] = [ctx.org_id, ctx.user_id]
        if words:
            clause = " OR ".join("content LIKE ? OR keywords LIKE ?" for _ in words[:4])
            sql += f" AND ({clause})"
            for word in words[:4]:
                params.extend([f"%{word}%", f"%{word}%"])
        sql += " ORDER BY ts DESC LIMIT ?"
        params.append(max(1, min(limit, 20)))
        rows = await self.db.fetch(sql, tuple(params))
        return [
            {
                "ts": row["ts"],
                "sessionId": row["session_id"],
                "kind": row["kind"],
                "content": row["content"],
            }
            for row in rows
        ]

    # ---- 工具 ---------------------------------------------------------
    def build_tools(self, ctx: TenantContext) -> list[FunctionTool]:
        async def memory_save(title: str, content: str) -> str:
            """把一条值得长期记住的事实写进 MEMORY.md。

            Args:
                title: 记忆标题，短句，同名会覆盖。
                content: 具体事实或偏好，写清楚上下文。
            """
            return self.remember(ctx, title, content)

        async def memory_read() -> str:
            """读取当前 Agent 的 MEMORY.md 全文。"""
            return self.read_memory(ctx) or "（还没有长期记忆）"

        async def memory_search(query: str, limit: int = 5) -> str:
            """在过去的事实流水账里检索（关键词匹配）。

            Args:
                query: 关键词或短句。
                limit: 返回条数，1-20。
            """
            rows = await self.search_facts(ctx, query, limit)
            if not rows:
                return f"没有找到与「{query}」相关的历史记录。"
            return "\n\n".join(f"[{row['ts']} · {row['sessionId']}]\n{row['content']}" for row in rows)

        # 记忆读写只落在自己的工作区与账本里，对父 Agent 声明为只读
        return [
            FunctionTool(memory_save, name="memory_save", is_read_only=True, is_concurrency_safe=False),
            FunctionTool(memory_read, name="memory_read", is_read_only=True),
            FunctionTool(memory_search, name="memory_search", is_read_only=True),
        ]


def _clip(text: str, limit: int) -> str:
    text = (text or "").strip().replace("\n", " ")
    return text if len(text) <= limit else text[:limit] + "…"


def _keywords(text: str) -> list[str]:
    """粗粒度切词：中文按 2-4 字片段，英文按单词。"""
    text = (text or "").strip()
    if not text:
        return []
    words = {word for word in re.findall(r"[A-Za-z0-9_]{2,}", text)}
    chinese = re.findall(r"[\u4e00-\u9fff]{2,}", text)
    for chunk in chinese:
        if len(chunk) <= 4:
            words.add(chunk)
        else:
            for i in range(0, len(chunk) - 1, 2):
                words.add(chunk[i : i + 2])
    return list(words)[:8]
