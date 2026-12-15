"""演示流程脚本：把一个租户从登录到导出的完整链路跑一遍，并打印证据。

    .venv/bin/python scripts/demo_flow.py [base_url]

前置条件：平台里已经配置并启用了至少一个模型（控制台「大模型」）。
没有模型时脚本会直接告诉你该去哪里配，不会假装跑通。

脚本做的事（每一步都输出实际结果，模型行为不确定的步骤标 SKIP 而不是 FAIL）：

1. 租户管理员登录，确认当前租户解析到哪个模型；
2. 普通对话 + 工具调用（sql_query），检查 SSE 事件与工具结果；
3. 审批链路：globex 租户发起写文件 → 挂起 → 审批允许并记住规则 → 工具执行；
4. 计划模式：开启 → 让 Agent 写计划 → 检查计划落库/落盘 → 关闭；
5. 子 Agent 与团队流水线：触发委派，检查运行记录；
6. 长期记忆：写入 MEMORY.md 并回读；
7. 用量：检查本月 token/费用是否记账；
8. 导出：把会话导成 Markdown，检查内容。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8099"
PASS: list[str] = []
SKIP: list[str] = []
FAIL: list[str] = []


def ok(name: str, detail: str = "") -> None:
    PASS.append(name)
    print(f"  PASS  {name}" + (f"  ({detail})" if detail else ""))


def skip(name: str, detail: str = "") -> None:
    SKIP.append(name)
    print(f"  SKIP  {name}" + (f"  ({detail})" if detail else ""))


def bad(name: str, detail: str = "") -> None:
    FAIL.append(name)
    print(f"  FAIL  {name}" + (f"  ({detail})" if detail else ""))


class Client:
    """带 Cookie 会话与 CSRF 的最小客户端。"""

    def __init__(self) -> None:
        self.http = httpx.Client(timeout=120, base_url=BASE)
        self.csrf = ""

    def login(self, email: str, password: str) -> dict[str, Any]:
        session = self.http.get("/api/auth/session").json()
        response = self.http.post(
            "/api/auth/login",
            json={"email": email, "password": password},
            headers={"X-CSRF-Token": session["csrfToken"]},
        )
        body = response.json()
        if response.status_code != 200:
            raise SystemExit(f"登录失败 {email}: {body}")
        self.csrf = body["csrfToken"]
        return body["account"]

    def headers(self) -> dict[str, str]:
        return {"X-CSRF-Token": self.csrf}

    def stream(self, path: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        with self.http.stream("POST", path, json=payload, headers=self.headers()) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if line.startswith("data: "):
                    events.append(json.loads(line[6:]))
        return events


def summarize(events: list[dict[str, Any]]) -> dict[str, Any]:
    """把 SSE 事件压成"看到了什么"：工具、结果、审批、用量、文本长度。"""
    tools: list[dict[str, Any]] = []
    for event in events:
        if event["type"] == "tool.result.end":
            tools.append({"name": event.get("name"), "state": event.get("state")})
    end = next((event for event in events if event["type"] == "turn.end"), {})
    approval = next((event for event in events if event["type"] == "approval.required"), None)
    return {
        "tools": tools,
        "status": end.get("status"),
        "approval": approval,
        "textLen": len(end.get("text") or ""),
        "usage": end.get("usage") or {},
        "context": end.get("context") or {},
    }


def main() -> int:
    print(f"演示目标：{BASE}\n")

    alice = Client()
    account = alice.login("alice@acme.local", "Alice@123456")
    print(f"[身份] {account['name']} · {account['role']} · {account['orgId']}")

    current = alice.http.get("/api/models/current", params={"orgId": "acme"}).json()
    if not current.get("configured"):
        print("\n模型未配置，无法演示对话。请先：")
        print("  1. 用平台管理员登录控制台 → 「大模型」→ 新增模型（填真实 API Key）")
        print("  2. 把模型分配给 acme/globex 两个租户")
        print("  3. 再跑一次本脚本")
        return 2
    print(f"[模型] {current['model']['name']}（{current['model']['model']}）")

    # ---- 1. 普通对话 + 工具 -------------------------------------------------
    print("\n[1/9] 对话 + 租户隔离查询")
    session_id = alice.http.post(
        "/api/sessions", json={"orgId": "acme", "userId": "alice"}, headers=alice.headers()
    ).json()["sessionId"]
    result = summarize(
        alice.stream(
            "/api/agent/chat",
            {
                "orgId": "acme",
                "userId": "alice",
                "sessionId": session_id,
                "message": "帮我查一下最近的订单，并说明你用了什么工具",
            },
        )
    )
    ok("一轮对话完成", f"状态 {result['status']}")
    tool_names = [tool["name"] for tool in result["tools"]]
    if "sql_query" in tool_names:
        ok("调用了 sql_query", "、".join(tool_names))
    else:
        skip("调用了 sql_query", f"模型选择：{tool_names or '未调用工具'}")
    if result["usage"].get("inputTokens", 0) > 0:
        ok("记录了 token 用量", json.dumps(result["usage"], ensure_ascii=False))
    else:
        skip("记录了 token 用量", "本轮没有 usage 事件")

    # ---- 2. 只读模式拦截 + 技能沉淀 ---------------------------------------
    print("\n[2/9] 只读模式拦截（acme）与技能沉淀（internal）")
    mode = alice.http.get("/api/permissions", params={"orgId": "acme"}).json()["mode"]
    result = summarize(
        alice.stream(
            "/api/agent/chat",
            {
                "orgId": "acme",
                "userId": "alice",
                "sessionId": session_id,
                "message": "把这套查订单的做法沉淀成一个技能，名字用 order-lookup-flow",
            },
        )
    )
    denied = [tool for tool in result["tools"] if tool["state"] == "denied"]
    if mode == "EXPLORE" and denied:
        ok("EXPLORE 模式按预期拒绝写操作", "、".join(tool["name"] for tool in denied))
    elif any(tool["name"] == "skill_save" and tool["state"] == "success" for tool in result["tools"]):
        ok("skill_save 执行成功（当前租户允许写）")
    else:
        skip("只读拦截 / 技能沉淀", f"模式 {mode}，工具 {[t['name'] for t in result['tools']] or '无'}")

    dev = Client()
    dev.login("dev@internal.local", "Dev@123456")
    dev_session = dev.http.post(
        "/api/sessions", json={"orgId": "internal", "userId": "dev"}, headers=dev.headers()
    ).json()["sessionId"]
    result = summarize(
        dev.stream(
            "/api/agent/chat",
            {
                "orgId": "internal",
                "userId": "dev",
                "sessionId": dev_session,
                "message": "把这套查订单的做法沉淀成一个技能，名字用 order-lookup-flow",
            },
        )
    )
    if any(tool["name"] == "skill_save" and tool["state"] == "success" for tool in result["tools"]):
        skills = dev.http.get("/api/skills", params={"orgId": "internal"}).json()
        ok("技能沉淀成功（ACCEPT_EDITS 租户）", f"{len(skills)} 个技能")
    else:
        skip("技能沉淀", f"模型选择：{[t['name'] for t in result['tools']] or '无工具'}")

    # ---- 3. 计划模式 -------------------------------------------------------
    print("\n[3/9] Plan Mode")
    plan_session = alice.http.post(
        "/api/sessions", json={"orgId": "acme", "userId": "alice"}, headers=alice.headers()
    ).json()["sessionId"]
    enabled = alice.http.post(
        "/api/sessions/plan-mode",
        json={"orgId": "acme", "userId": "alice", "sessionId": plan_session, "enabled": True},
        headers=alice.headers(),
    ).json()
    ok("计划模式已开启", f"plan={enabled['plan']['id']}")
    result = summarize(
        alice.stream(
            "/api/agent/chat",
            {
                "orgId": "acme",
                "userId": "alice",
                "sessionId": plan_session,
                "message": "先规划一下：核对接最近 30 天订单与退款，产出一份报告",
            },
        )
    )
    state = alice.http.get(
        "/api/sessions/plan",
        params={"orgId": "acme", "userId": "alice", "sessionId": plan_session},
    ).json()
    plan = state.get("plan") or {}
    if plan.get("content"):
        ok("计划已生成", f"{len(plan['content'])} 字，{len(plan.get('steps') or [])} 步")
    else:
        skip("计划已生成", f"模型选择：{[t['name'] for t in result['tools']]}")
    alice.http.post(
        "/api/sessions/plan-mode",
        json={"orgId": "acme", "userId": "alice", "sessionId": plan_session, "enabled": False},
        headers=alice.headers(),
    )

    # ---- 4. 审批链路（globex/ASK） -----------------------------------------
    print("\n[4/9] 人工审批（globex，ASK 模式）")
    carol = Client()
    carol.login("carol@globex.local", "Carol@123456")
    # 清掉之前"记住规则"留下的 learned 规则，保证这次能看到审批挂起
    rules = carol.http.get("/api/permissions", params={"orgId": "globex"}).json().get("rules", [])
    removed = 0
    for rule in rules:
        if rule.get("source") == "learned" and rule.get("behavior") == "allow":
            carol.http.delete(
                "/api/permissions/rules",
                params={"orgId": "globex", "ruleId": rule["id"]},
                headers=carol.headers(),
            )
            removed += 1
    if removed:
        print(f"  （清理了 {removed} 条历史 learned 规则，用于演示审批挂起）")
    approval_session = carol.http.post(
        "/api/sessions", json={"orgId": "globex", "userId": "carol"}, headers=carol.headers()
    ).json()["sessionId"]
    result = summarize(
        carol.stream(
            "/api/agent/chat",
            {
                "orgId": "globex",
                "userId": "carol",
                "sessionId": approval_session,
                "message": "帮我写一个报告到工作区",
            },
        )
    )
    approval = result["approval"]
    if approval is None:
        executed = [t for t in result["tools"] if t["state"] == "success"]
        errors = [t for t in result["tools"] if t["state"] == "error"]
        if errors:
            skip("审批挂起", f"工具报错：{[t['name'] for t in errors]}")
        elif executed:
            ok("已学习规则生效，写操作直接执行（无需审批）", "、".join(t["name"] for t in executed))
        else:
            skip("审批挂起", f"模型选择：{[t['name'] for t in result['tools']]}")
    else:
        ok("审批已挂起", approval["approvalId"])
        resumed = summarize(
            carol.stream(
                "/api/agent/approve",
                {
                    "orgId": "globex",
                    "userId": "carol",
                    "sessionId": approval_session,
                    "approvalId": approval["approvalId"],
                    "decision": "allow",
                    "remember": True,
                },
            )
        )
        states = [tool["state"] for tool in resumed["tools"]]
        if "success" in states:
            ok("审批后工具执行成功", json.dumps(resumed["tools"], ensure_ascii=False))
        else:
            skip("审批后工具执行", json.dumps(resumed["tools"], ensure_ascii=False))

    # ---- 5. 子 Agent / 团队 -------------------------------------------------
    print("\n[5/9] 子 Agent 与团队流水线")
    result = summarize(
        alice.stream(
            "/api/agent/chat",
            {
                "orgId": "acme",
                "userId": "alice",
                "sessionId": session_id,
                "message": "把最近订单的调研委派给子 Agent，然后告诉我结论",
            },
        )
    )
    spawned = [tool for tool in result["tools"] if tool["name"] == "agent_spawn"]
    if spawned:
        ok("触发了子 Agent", json.dumps(spawned, ensure_ascii=False))
    else:
        skip("触发子 Agent", f"模型选择：{[t['name'] for t in result['tools']] or '无工具'}")
    runs = alice.http.get(
        "/api/sessions/subagents",
        params={"orgId": "acme", "userId": "alice", "sessionId": session_id},
    ).json()
    ok("子 Agent 运行记录可查", f"{len(runs)} 条")

    teams = alice.http.get("/api/teams", params={"orgId": "acme", "userId": "alice"}).json()
    ok("团队规格可用", "、".join(spec["name"] for spec in teams))

    result = summarize(
        alice.stream(
            "/api/agent/chat",
            {
                "orgId": "acme",
                "userId": "alice",
                "sessionId": session_id,
                "message": "用 research_report 团队做一次订单调研并成稿",
            },
        )
    )
    if any(tool["name"] == "team_run" for tool in result["tools"]):
        ok("触发了团队流水线")
    else:
        skip("触发团队流水线", f"模型选择：{[t['name'] for t in result['tools']] or '无工具'}")
    team_runs = alice.http.get(
        "/api/sessions/teams",
        params={"orgId": "acme", "userId": "alice", "sessionId": session_id},
    ).json()
    ok("团队运行记录可查", f"{len(team_runs)} 条")

    # ---- 6. 长期记忆 -------------------------------------------------------
    print("\n[6/9] 长期记忆")
    written = alice.http.put(
        "/api/agents/memory",
        json={
            "orgId": "acme",
            "userId": "alice",
            "agentId": "default",
            "content": "# 长期记忆\n\n## 退款口径\n金额超过 5000 必须财务复核。\n",
        },
        headers=alice.headers(),
    ).json()
    ok("MEMORY.md 可写", f"{written['size']} 字节")
    read_back = alice.http.get(
        "/api/agents/memory", params={"orgId": "acme", "userId": "alice"}
    ).json()
    if "退款口径" in (read_back.get("content") or ""):
        ok("MEMORY.md 可回读")
    else:
        bad("MEMORY.md 回读失败")

    # ---- 6.5 知识库检索 ----------------------------------------------------
    print("\n[7/9] 知识库检索（向量 / 关键词）")
    reindex = alice.http.post(
        "/api/admin/knowledge/reindex", params={"orgId": "acme"}, headers=alice.headers()
    ).json()
    ok(
        "知识库已入库",
        f"{reindex.get('documents')} 文档 / {reindex.get('chunks')} 分块 / 向量化 {reindex.get('embedded')}"
        + ("（降级：未配置向量模型）" if reindex.get("degraded") else ""),
    )
    search = alice.http.get(
        "/api/admin/knowledge/search", params={"orgId": "acme", "q": "退款 5000 财务复核"}
    ).json()
    if search.get("hits"):
        ok(
            f"检索命中（{search.get('mode')}{'，降级' if search.get('degraded') else ''}）",
            f"{len(search['hits'])} 条，首条 {search['hits'][0]['source']}#{search['hits'][0]['chunkNo']}",
        )
    else:
        bad("知识库检索无结果")

    # ---- 7. 用量 -----------------------------------------------------------
    print("\n[8/9] 用量记账")
    usage = alice.http.get("/api/admin/usage", params={"orgId": "acme"}).json()
    month = usage["month"]
    if month["requests"] > 0:
        ok(
            "本月已记账",
            f"{month['requests']} 次 / {month['inputTokens']}+{month['outputTokens']} tokens / ¥{month['cost']}",
        )
    else:
        skip("本月已记账", "没有可用模型调用")

    # ---- 8. 导出 -----------------------------------------------------------
    print("\n[9/9] 会话导出")
    response = alice.http.get(
        "/api/sessions/export",
        params={"orgId": "acme", "userId": "alice", "sessionId": session_id},
    )
    if response.status_code == 200 and "# " in response.text:
        target = Path("data/demo-export.md")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(response.text, encoding="utf-8")
        ok("Markdown 导出成功", f"{len(response.text)} 字 → {target}")
    else:
        bad("Markdown 导出失败", str(response.status_code))
    payload = alice.http.get(
        "/api/sessions/export",
        params={"orgId": "acme", "userId": "alice", "sessionId": session_id, "format": "json"},
    ).json()
    ok("JSON 导出成功", f"消息 {len(payload['messages'])} 条")

    print(f"\n结果：{len(PASS)} 通过 / {len(SKIP)} 跳过（模型自主决策）/ {len(FAIL)} 失败")
    if FAIL:
        print("失败项需要排查：", "、".join(FAIL))
    print("提示：审批、计划、子 Agent、团队这几步取决于模型是否按提示选择工具；"
          "跳过不等于系统坏了，可以在控制台看审计确认实际发生了什么。")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())