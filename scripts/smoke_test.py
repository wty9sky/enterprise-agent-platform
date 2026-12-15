"""平台冒烟测试（真实 HTTP + Cookie 会话）。

    .venv/bin/python scripts/smoke_test.py [base_url]

覆盖：鉴权与 CSRF、租户隔离、RBAC、模型未配置拒绝对话、计划模式、
子 Agent 记录、审批回放、MCP 注册表与探测、审计导出。

演示账号见 README；平台管理员口令在 data/bootstrap-credentials.txt。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8099"
ROOT = Path(__file__).resolve().parents[1]
PASS: list[str] = []
FAIL: list[str] = []
SKIP: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    (PASS if condition else FAIL).append(name)
    print(("PASS  " if condition else "FAIL  ") + name + (f"  ({detail})" if detail else ""))


def skip(name: str, reason: str) -> None:
    SKIP.append(name)
    print(f"SKIP  {name}  ({reason})")


class Client:
    """带 Cookie 与 CSRF 的最小客户端。"""

    def __init__(self) -> None:
        self.http = httpx.Client(timeout=60, base_url=BASE)
        self.csrf = ""
        self.account: dict = {}

    def boot(self) -> dict:
        payload = self.http.get("/api/auth/session").json()
        self.csrf = payload.get("csrfToken", "")
        return payload

    def login(self, email: str, password: str) -> dict:
        self.boot()
        response = self.http.post(
            "/api/auth/login",
            json={"email": email, "password": password},
            headers={"X-CSRF-Token": self.csrf},
        )
        body = response.json()
        if response.status_code == 200:
            self.csrf = body.get("csrfToken", self.csrf)
            self.account = body.get("account", {})
        return {"status": response.status_code, **body}

    def post(self, path: str, **kwargs) -> httpx.Response:
        headers = dict(kwargs.pop("headers", {}))
        headers.setdefault("X-CSRF-Token", self.csrf)
        return self.http.post(path, headers=headers, **kwargs)

    def put(self, path: str, **kwargs) -> httpx.Response:
        headers = dict(kwargs.pop("headers", {}))
        headers.setdefault("X-CSRF-Token", self.csrf)
        return self.http.put(path, headers=headers, **kwargs)

    def patch(self, path: str, **kwargs) -> httpx.Response:
        headers = dict(kwargs.pop("headers", {}))
        headers.setdefault("X-CSRF-Token", self.csrf)
        return self.http.patch(path, headers=headers, **kwargs)


def sse(client: Client, path: str, payload: dict) -> list[dict]:
    events: list[dict] = []
    with client.http.stream(
        "POST", path, json=payload, headers={"X-CSRF-Token": client.csrf}
    ) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    return events


def admin_password() -> str | None:
    path = ROOT / "data" / "bootstrap-credentials.txt"
    if not path.exists():
        return None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("口令："):
            return line.split("：", 1)[1].strip()
    return None


def main() -> int:
    # ---- 公开接口 -------------------------------------------------------
    with httpx.Client(timeout=20, base_url=BASE) as http:
        health = http.get("/api/health").json()
        check("健康检查", health.get("status") in ("ok", "degraded"), health.get("status"))
        check("后端包含会话锁", "sessionLock" in health["backends"], str(health["backends"].get("sessionLock")))
        check("健康检查含模型总数", "total" in health["model"], json.dumps(health["model"]))
        check("未登录访问被拒", http.get("/api/tenants").status_code == 401)

    # ---- 租户管理员登录 -------------------------------------------------
    alice = Client()
    session = alice.boot()
    check("会话探测返回 CSRF", bool(session.get("csrfToken")))
    login = alice.login("alice@acme.local", "Alice@123456")
    check("租户管理员登录", login["status"] == 200, str(login.get("detail", ""))[:80])
    check("角色为 org_admin", alice.account.get("role") == "org_admin", str(alice.account.get("role")))

    # CSRF 缺失应被拒
    plain = alice.http.post("/api/sessions", json={"orgId": "acme", "userId": "alice"})
    check("缺少 CSRF 被拒", plain.status_code == 403, str(plain.status_code))

    orgs = [row["orgId"] for row in alice.http.get("/api/tenants").json()]
    check("只看得到自己的组织", orgs == ["acme"], str(orgs))
    cross = alice.http.get("/api/sessions", params={"orgId": "globex", "userId": "carol"})
    check("跨租户读取被拒", cross.status_code == 403, str(cross.status_code))

    # ---- 模型状态：没配就拒绝，配了就解析到具体模型 ----------------------
    current = alice.http.get("/api/models/current", params={"orgId": "acme"}).json()
    check("当前模型接口", "configured" in current and "total" in current, str(current.get("total")))
    if not current.get("configured"):
        events = sse(alice, "/api/agent/chat", {
            "orgId": "acme", "userId": "alice", "sessionId": "smoke-no-model", "message": "你好",
        })
        check(
            "未配置模型拒绝对话",
            any(e["type"] == "error" and e.get("kind") == "model_not_configured" for e in events),
        )
    else:
        skip("未配置模型拒绝对话", f"平台已有 {current.get('total')} 个模型")
        check("模型解析到具体模型", bool(current.get("model", {}).get("name")), str(current.get("model")))

    # ---- 计划模式 -------------------------------------------------------
    session_id = "smoke-plan"
    created = alice.post("/api/sessions", json={"orgId": "acme", "userId": "alice", "sessionId": session_id})
    check("创建会话", created.status_code == 200, str(created.status_code))
    enabled = alice.post(
        "/api/sessions/plan-mode",
        json={"orgId": "acme", "userId": "alice", "sessionId": session_id, "enabled": True},
    ).json()
    check("开启计划模式", enabled.get("planMode") is True, json.dumps(enabled)[:80])
    state = alice.http.get(
        "/api/sessions/plan", params={"orgId": "acme", "userId": "alice", "sessionId": session_id}
    ).json()
    check("计划已创建", state.get("plan") is not None and state["plan"].get("id"), str(state)[:80])
    plans = alice.http.get("/api/plans", params={"orgId": "acme", "userId": "alice"}).json()
    check("计划列表可查", any(p["sessionId"] == session_id for p in plans), str(len(plans)))
    off = alice.post(
        "/api/sessions/plan-mode",
        json={"orgId": "acme", "userId": "alice", "sessionId": session_id, "enabled": False},
    ).json()
    check("关闭计划模式", off.get("planMode") is False)

    # ---- 子 Agent 记录 ---------------------------------------------------
    subs = alice.http.get(
        "/api/sessions/subagents",
        params={"orgId": "acme", "userId": "alice", "sessionId": session_id},
    )
    check("子 Agent 列表可用", subs.status_code == 200, str(subs.status_code))

    # ---- 审批回放 -------------------------------------------------------
    globex = Client()
    globex.login("carol@globex.local", "Carol@123456")
    pending = globex.http.get("/api/approvals", params={"orgId": "globex"}).json()
    check("globex 有挂起审批", len(pending) >= 1, str(len(pending)))
    if pending:
        sid = pending[0]["sessionId"]
        messages = globex.http.get(
            "/api/sessions/messages", params={"orgId": "globex", "userId": "carol", "sessionId": sid}
        ).json()
        with_approval = [m for m in messages if m.get("approvals")]
        check("回放带出审批记录", bool(with_approval), str(len(with_approval)))
        if with_approval:
            approval = with_approval[0]["approvals"][0]
            check(
                "审批含状态与工具",
                approval["status"] in ("pending", "decided")
                and bool(approval.get("toolCalls")),
                approval["status"],
            )

    # ---- RBAC：普通成员不能改规则 ----------------------------------------
    bob = Client()
    bob.login("bob@acme.local", "Bob@123456")
    rule = bob.post(
        "/api/permissions/rules",
        json={"orgId": "acme", "toolName": "Bash", "behavior": "allow", "note": "x"},
    )
    check("成员不能加权限规则", rule.status_code == 403, str(rule.status_code))
    audit = bob.http.get("/api/audit", params={"orgId": "acme"})
    check("成员不能看审计", audit.status_code == 403, str(audit.status_code))

    # ---- 平台管理员 ------------------------------------------------------
    password = admin_password()
    if password is None:
        skip("平台管理员接口", "缺少 data/bootstrap-credentials.txt")
    else:
        admin = Client()
        landed = admin.login("admin@platform.local", password)
        check("平台管理员登录", landed["status"] == 200, str(landed.get("detail", ""))[:80])
        check("平台管理员标识", admin.account.get("isPlatformAdmin") is True)
        overview = admin.http.get("/api/admin/overview").json()
        check("平台总览", overview.get("orgs", 0) >= 3, str(overview.get("orgs")))
        all_orgs = admin.http.get("/api/admin/orgs").json()
        check("平台可列出全部组织", len(all_orgs) >= 4, str(len(all_orgs)))
        models = admin.http.get("/api/admin/models").json()
        check("平台可读模型清单", isinstance(models, list), str(len(models)))
        if models:
            check("模型清单不含明文密钥", "apiKey" not in models[0], str(list(models[0].keys())[:6]))
        new_model = admin.post(
            "/api/admin/models",
            json={
                "name": "smoke-临时模型",
                "provider": "openai_compatible",
                "model": "smoke-model",
                "baseUrl": "http://127.0.0.1:9/v1",
                "apiKey": "sk-smoke-000000",
                "note": "冒烟测试，结束后删除",
            },
        )
        check("平台可新增模型", new_model.status_code == 200, new_model.text[:80])
        if new_model.status_code == 200:
            model_id = new_model.json()["id"]
            patched = admin.put(
                f"/api/admin/models/{model_id}",
                json={
                    "name": "smoke-临时模型2",
                    "provider": "openai_compatible",
                    "model": "smoke-model",
                    "baseUrl": "http://127.0.0.1:9/v1",
                    "apiKey": None,
                    "enabled": False,
                },
            )
            check("平台可改模型", patched.status_code == 200 and patched.json()["name"] == "smoke-临时模型2")
            deleted = admin.http.delete(
                f"/api/admin/models/{model_id}", headers={"X-CSRF-Token": admin.csrf}
            )
            check("平台可删模型", deleted.status_code == 200, deleted.text[:80])
        # 分配：把现有模型只分给 acme，globex 的 catalog 应为空
        assign_target = models[0]["id"] if models else None
        if assign_target:
            assigned = admin.put(
                f"/api/admin/models/{assign_target}/assignments",
                json={"orgIds": ["acme"]},
                headers={"X-CSRF-Token": admin.csrf},
            )
            check("平台可分配模型给租户", assigned.status_code == 200, assigned.text[:80])
            carol = Client()
            carol.login("carol@globex.local", "Carol@123456")
            globex_catalog = carol.http.get("/api/models/catalog", params={"orgId": "globex"}).json()
            check(
                "未分配的租户看不到模型",
                all(row["id"] != assign_target for row in globex_catalog),
                str([row["name"] for row in globex_catalog]),
            )
            bound = carol.put(
                "/api/admin/org-settings",
                json={"orgId": "globex", "modelId": assign_target},
            )
            check("未分配模型不能绑定", bound.status_code == 400, str(bound.status_code))
            admin.put(
                f"/api/admin/models/{assign_target}/assignments",
                json={"assignAll": True},
                headers={"X-CSRF-Token": admin.csrf},
            )
        denied_model = alice.post(
            "/api/admin/models",
            json={"name": "x", "provider": "deepseek", "model": "x", "baseUrl": "https://a.b", "apiKey": "k"},
        )
        check("租户管理员不能建模型", denied_model.status_code == 403, str(denied_model.status_code))
        # 成员访问平台接口被拒
        denied = alice.http.get("/api/admin/orgs")
        check("租户管理员不能进平台管理", denied.status_code == 403, str(denied.status_code))

    # ---- 用量与配额 ------------------------------------------------------
    usage = alice.http.get("/api/admin/usage", params={"orgId": "acme"}).json()
    check("用量接口", "month" in usage and "quota" in usage, str(usage.get("month", {}).get("requests")))
    quota_set = alice.put(
        "/api/admin/org-settings",
        json={"orgId": "acme", "monthlyTokenQuota": 5_000_000, "monthlyCostQuota": 100},
    )
    check("配额可配置", quota_set.status_code == 200, quota_set.text[:60])
    quota = alice.http.get("/api/admin/usage", params={"orgId": "acme"}).json()["quota"]
    check("配额回读", quota["monthlyTokenQuota"] == 5_000_000, str(quota["monthlyTokenQuota"]))
    alice.put(
        "/api/admin/org-settings",
        json={"orgId": "acme", "monthlyTokenQuota": 0, "monthlyCostQuota": 0},
    )

    # ---- 知识库 / 向量 ---------------------------------------------------
    stats = alice.http.get("/api/admin/knowledge/stats", params={"orgId": "acme"}).json()
    check("知识库统计", "chunks" in stats and "backend" in stats, stats.get("backend"))
    reindex = alice.post("/api/admin/knowledge/reindex", params={"orgId": "acme"}).json()
    check("知识库可重建索引", reindex.get("documents", 0) >= 1, str(reindex.get("documents")))
    search = alice.http.get(
        "/api/admin/knowledge/search", params={"orgId": "acme", "q": "退款"}
    ).json()
    check("知识库可检索", bool(search.get("hits")), str(search.get("mode")))

    # ---- 审计导出 --------------------------------------------------------
    csv = alice.http.get("/api/audit/export", params={"orgId": "acme"})
    check("审计导出 CSV", csv.status_code == 200 and "时间" in csv.text[:40], str(csv.status_code))

    # ---- MCP ------------------------------------------------------------
    servers = alice.http.get("/api/mcp", params={"orgId": "acme"}).json()
    names = {s["name"] for s in servers}
    check("MCP 注册表含内置服务", "builtin_business" in names, str(sorted(names)))
    if "builtin_business" in names:
        builtin = next(s for s in servers if s["name"] == "builtin_business")
        result = alice.post(f"/api/mcp/{builtin['id']}/test", params={"orgId": "acme"}).json()
        check("内置 MCP 探测", result.get("ok") is True, result.get("error", "")[:80])
        if result.get("ok"):
            tool_names = [t["name"] for t in result.get("tools", [])]
            check("工具清单可读", any(n.endswith("order_summary") for n in tool_names), str(tool_names[:2]))

    # 清理本次冒烟创建的会话与计划，避免污染演示数据
    try:
        alice.http.request(
            "DELETE",
            "/api/sessions",
            params={"orgId": "acme", "userId": "alice", "sessionId": session_id},
            headers={"X-CSRF-Token": alice.csrf},
        )
        alice.http.delete(
            "/api/sessions",
            params={"orgId": "acme", "userId": "alice", "sessionId": "smoke-no-model"},
            headers={"X-CSRF-Token": alice.csrf},
        )
        for plan in alice.http.get("/api/plans", params={"orgId": "acme", "userId": "alice"}).json():
            if plan["sessionId"].startswith("smoke-"):
                alice.http.delete(
                    f"/api/plans/{plan['id']}",
                    params={"orgId": "acme"},
                    headers={"X-CSRF-Token": alice.csrf},
                )
    except Exception:
        pass

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed, {len(SKIP)} skipped")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())