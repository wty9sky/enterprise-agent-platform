"""测试专用确定性模型。

生产代码没有本地兜底；这个模型只在测试里替代真实服务商，用来驱动真实的
ReAct 循环、权限引擎与 HITL 挂起/恢复链路。它按关键词规划工具调用，不联网。
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from agentscope.formatter import OpenAIChatFormatter
from agentscope.message import Msg, TextBlock, ToolCallBlock, ToolResultBlock
from agentscope.model import ChatModelBase, ChatResponse, ChatUsage, FinishedReason

_ORDER_SQL = "SELECT order_id, status, amount, created_at FROM orders ORDER BY created_at DESC LIMIT 5"
_STATUS_SQL = "SELECT status, COUNT(*) AS count, SUM(amount) AS amount FROM orders GROUP BY status"
_TOTAL_SQL = "SELECT SUM(amount) AS total_amount, COUNT(*) AS order_count FROM orders"

_DELETE_HINTS = ("删除", "清理", "移除", "rm ", "删除文件")
_WRITE_HINTS = ("写文件", "写一个", "保存", "生成报告", "生成文档", "报告写到", "导出", "落盘")
_READ_HINTS = ("看看工作区", "列出文件", "有哪些文件", "ls ", "目录", "查看文件", "工作区")
_SKILL_HINTS = ("技能", "沉淀", "记住这个做法")
_SQL_HINTS = ("订单", "order", "销售", "查询", "统计", "数据", "报表", "多少")
_KB_HINTS = ("知识库", "退款政策", "sla", "政策", "第三方")
_MCP_CRM_HINTS = ("客户资料", "客户等级", "内置业务", "客户信息")
_SUBAGENT_HINTS = ("委派", "子 agent", "子agent", "子智能体", "spawn")
_PLAN_HINTS = ("制定计划", "先规划", "计划一下", "拆解任务")
_AMOUNT_HINTS = ("销售额", "总额", "金额", "sum", "总营收")
_STATUS_HINTS = ("状态", "各有多少", "分布", "分组", "按状态")


class FakeChatModel(ChatModelBase):
    """测试用脚本模型：按关键词选择工具，不访问网络。"""

    def __init__(self, context_size: int = 128_000) -> None:
        # 刻意跳过 ChatModelBase.__init__：这个模型背后没有服务商凭证、
        # 重试循环，也没有 SDK。
        self.credential = None
        self.model = "fake-scripted"
        self.parameters = None
        self.stream = True
        self.max_retries = 0
        self.retry_delay = 0.0
        self.context_size = context_size
        self.raise_on_refusal = False
        self.raise_on_content_filter = False
        self.formatter = OpenAIChatFormatter()

    # -- ChatModelBase 协议 -----------------------------------------------
    def _get_retryable_exceptions(self) -> tuple[type[Exception], ...]:
        return ()

    async def count_tokens(self, messages: list[Msg], tools: list[dict] | None = None) -> int:
        chars = sum(len(str(m.content)) for m in messages)
        chars += sum(len(json.dumps(t, ensure_ascii=False)) for t in (tools or []))
        return max(1, chars // 4)

    async def _call_api(
        self,
        model_name: str,
        messages: list[Msg],
        tools: list[dict] | None = None,
        tool_choice: Any = None,
        **kwargs: Any,
    ) -> ChatResponse:
        return self.plan(messages, tools)

    async def __call__(  # type: ignore[override]
        self,
        messages: list[Msg],
        tools: list[dict] | None = None,
        tool_choice: Any = None,
        **kwargs: Any,
    ) -> ChatResponse:
        return self.plan(messages, tools)

    # -- 规划 -------------------------------------------------------------
    def plan(self, messages: list[Msg], tools: list[dict] | None) -> ChatResponse:
        available = {t["function"]["name"] for t in (tools or []) if "function" in t}
        user_text = _last_user_text(messages)
        tool_results = _tool_results_since_user(messages)

        if tool_results:
            return self._final_answer(tool_results)

        request = _Request(user_text)
        if not request.text:
            return _respond("我在。当前会话没有新的用户输入。")

        # 计划模式：只写计划，不动文件
        if _in_plan_mode(messages) and "plan_write" in available:
            return _tool_call(
                "plan_write",
                {
                    "title": "订单数据核对与报告",
                    "content": (
                        "## 目标\n核对最近订单与退款状态，产出一份可执行报告。\n\n"
                        "## 步骤\n- [ ] 查询订单状态分布\n- [ ] 核对退款待处理订单\n"
                        "- [ ] 生成 Markdown 报告\n- [ ] 人工复核大额订单\n\n"
                        "## 验收\n步骤全部完成，报告路径可访问。\n"
                    ),
                },
                "先产出计划，等待确认后再执行。",
            )

        if any(h in request.lower for h in _SUBAGENT_HINTS) and "agent_spawn" in available:
            return _tool_call(
                "agent_spawn",
                {"name": "researcher", "task": "调研最近 30 天订单状态分布与退款待处理情况，给出结论与依据。"},
                "把调研委派给子 Agent。",
            )

        if any(h in request.lower for h in _KB_HINTS) and "mcp__partner_knowledge__search_knowledge" in available:
            query = "退款政策" if "退款" in request.raw else request.raw[:40]
            return _tool_call(
                "mcp__partner_knowledge__search_knowledge",
                {"query": query, "limit": 3},
                "先查第三方知识库，再回答。",
            )
        if any(h in request.lower for h in _MCP_CRM_HINTS) and "mcp__builtin_business__customer_lookup" in available:
            return _tool_call(
                "mcp__builtin_business__customer_lookup",
                {"query": "星河"},
                "通过内置业务 MCP 查询客户。",
            )
        if any(h in request.lower for h in _DELETE_HINTS) and "Bash" in available:
            return _tool_call(
                "Bash",
                {"command": "rm -f stale-report.md"},
                "删除是写操作，先走权限闸门。",
            )
        if any(h in request.lower for h in _READ_HINTS) and "Bash" in available:
            return _tool_call("Bash", {"command": "ls -la"}, "先看看工作区里有什么。")
        if any(h in request.lower for h in _SKILL_HINTS) and "skill_save" in available:
            return _tool_call(
                "skill_save",
                {
                    "name": "tenant-order-report",
                    "description": "按租户统计订单状态并生成 Markdown 报表",
                    "content": (
                        "# 租户订单报表\n\n"
                        "1. 调用 sql_query 查询 orders 表，租户条件由平台注入。\n"
                        "2. 按 status 分组统计单量与金额。\n"
                        "3. 将结果写成 Markdown，超过 20 行时只给摘要。\n"
                    ),
                },
                "把这次的处理模式沉淀成技能。",
            )
        if any(h in request.lower for h in _WRITE_HINTS) and "Write" in available:
            body = (
                f"# 会话纪要\n\n- 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
                f"- 触发请求：{request.raw[:120]}\n\n"
                "## 处理说明\n\n由平台 Agent 生成，用于演示工作区写入与权限校验。\n"
            )
            return _tool_call(
                "Write",
                {
                    "file_path": str(
                        Path(self._workspace(messages) or ".")
                        / "reports"
                        / f"session-note-{datetime.now().strftime('%Y%m%d-%H%M%S')}.md"
                    ),
                    "content": body,
                },
                "写入工作区需要经过权限决策。",
            )
        if any(h in request.lower for h in _SQL_HINTS) and "sql_query" in available:
            sql = _ORDER_SQL
            if any(h in request.lower for h in _AMOUNT_HINTS):
                sql = _TOTAL_SQL
            elif any(h in request.lower for h in _STATUS_HINTS):
                sql = _STATUS_SQL
            return _tool_call(
                "sql_query",
                {"sql": sql, "purpose": "tenant business lookup"},
                "查询业务库，租户条件由工具注入。",
            )

        return _respond(
            "我可以做这些事：\n"
            "1. 查询业务数据（订单状态 / 销售额），SQL 会被租户条件收口。\n"
            "2. 读写工作区文件、执行 shell 命令（能否执行取决于权限模式）。\n"
            "3. 把处理模式沉淀成技能，后续会话复用。\n\n"
            f"你刚才说的是：{request.raw[:200]}",
        )

    @staticmethod
    def _workspace(messages: list[Msg]) -> str | None:
        for msg in messages:
            text = msg.get_text_content() or ""
            match = re.search(r"(/[^\s<]*/workspaces/[^\s<]+)", text)
            if match:
                return match.group(1)
        return None

    def _final_answer(self, results: list[tuple[str, str, str]]) -> ChatResponse:
        lines: list[str] = []
        for name, state, output in results:
            preview = re.sub(r"[ \t]+", " ", (output or "").strip())
            if len(preview) > 500:
                preview = preview[:500] + "…"
            if state == "denied":
                lines.append(
                    f"`{name}` 被权限闸门拦住了：{preview or '当前模式不允许该操作。'}\n"
                    "可以在控制台把模式切到 ASK / ACCEPT_EDITS，或者为这个工具加一条 allow 规则。"
                )
            elif state == "error":
                lines.append(f"`{name}` 执行失败：{preview}")
            else:
                lines.append(f"`{name}` 执行完成：\n\n```\n{preview}\n```")
        lines.append("\n事件流已经记录了工具调用与权限决策，可在审计日志中回放。")
        return _respond("\n\n".join(lines))


def _in_plan_mode(messages: list[Msg]) -> bool:
    for msg in messages:
        if msg.role == "system" and "<plan-mode>" in (msg.get_text_content() or ""):
            return True
    return False


class _Request:
    def __init__(self, text: str) -> None:
        self.raw = text.strip()
        self.text = self.raw
        self.lower = self.raw.lower()
        self.started_at = datetime.now()


def _respond(text: str) -> ChatResponse:
    return ChatResponse(
        content=[TextBlock(text=text)],
        is_last=True,
        usage=ChatUsage(
            input_tokens=max(1, len(text) // 4),
            output_tokens=max(1, len(text) // 4),
            time=0.05,
        ),
        finished_reason=FinishedReason.COMPLETED,
    )


def _tool_call(name: str, args: dict[str, Any], thinking: str) -> ChatResponse:
    return ChatResponse(
        content=[
            TextBlock(text=thinking),
            ToolCallBlock(
                id=f"call_{uuid4().hex[:24]}",
                name=name,
                input=json.dumps(args, ensure_ascii=False),
            ),
        ],
        is_last=True,
        usage=ChatUsage(input_tokens=32, output_tokens=24, time=0.05),
        finished_reason=FinishedReason.COMPLETED,
    )


def _last_user_text(messages: list[Msg]) -> str:
    for msg in reversed(messages):
        if msg.role != "user":
            continue
        text = msg.get_text_content() or ""
        if not text.strip():
            continue
        # system reminder 由 AgentScope 以 user 消息的形式注入
        if text.lstrip().startswith("<system-reminder>"):
            continue
        return text
    return ""


def _tool_results_since_user(messages: list[Msg]) -> list[tuple[str, str, str]]:
    results: list[tuple[str, str, str]] = []
    for msg in reversed(messages):
        if msg.role == "user" and not msg.has_content_blocks(["tool_result"]):
            if not (msg.get_text_content() or "").lstrip().startswith("<system-reminder>"):
                break
        for block in msg.get_content_blocks("tool_result"):
            assert isinstance(block, ToolResultBlock)
            output = block.output
            if isinstance(output, list):
                output = "\n".join(getattr(b, "text", str(b)) for b in output)
            results.append((block.name, str(block.state.value if hasattr(block.state, "value") else block.state), str(output)))
    results.reverse()
    return results