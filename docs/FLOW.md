# 代码流程与 ReAct 说明

## 0. 登录与鉴权（请求进入业务逻辑之前）

```
浏览器 ──GET /api/auth/session──▶ 下发 ap_csrf Cookie，返回是否已登录
      ──POST /api/auth/login────▶ 校验 scrypt 口令 + 失败计数
                                  成功：写 ap_session（HttpOnly，12h），
                                        写 ap_csrf（可读），返回 csrfToken
      ──后续请求────────────────▶ Cookie 里的 ap_session → TokenRepository 校验摘要/过期/吊销
                                  写操作再校验 X-CSRF-Token == ap_csrf
                                  通过后 request.state.principal = Principal(account, role)
```

`_ctx()` 从 principal 派生 `TenantContext`：组织默认取账号所属组织，平台管理员可指定其它组织；
用户默认取本人，只有管理员能代他人操作；角色永远来自账号，不信任请求体。

RBAC 在路由层三档：`_guard_query_org`（query 里的 orgId 归属）、`_require_org_admin`、
`_require_platform_admin`。业务层不重复鉴权。

## 1. 结论先说

**有 ReAct，而且在 AgentScope 的 `Agent` 内部，不在平台层重复实现。**

平台做的是“装配 + 治理”：把租户、模型、工具、权限、状态、事件、审批串起来；真正一轮一轮的
`推理 → 调工具 → 看结果 → 再推理` 由 AgentScope 的 `Agent.reply_stream()` 驱动。

对应源码（AgentScope 2.0.12）：

| 环节 | 位置 |
|---|---|
| 回复主循环 | `agentscope/agent/_agent.py` → `_reply_impl()` |
| 推理（模型调用、产出 tool call） | 同上 → `_reasoning()` / `_reasoning_impl()` |
| 单次工具调用（校验、权限、执行） | 同上 → `_execute_tool_call()` |
| 权限决策 | `agentscope/permission/_engine.py` → `PermissionEngine.check_permission()` |
| 工具执行 | `agentscope/tool/_toolkit.py` → `Toolkit.call_tool()` |
| 上下文压缩 | 同上 → `_compress_context()`，由 `ContextConfig` 触发 |

平台代码：`app/runtime/harness.py`。

---

## 2. 一次对话请求的完整路径

```
浏览器
  │ POST /api/agent/chat  (JSON: orgId/userId/sessionId/message)
  ▼
app/main.py
  │ FastAPI lifespan: Platform.startup()
  │   ├─ Database.connect()           PostgreSQL / SQLite
  │   ├─ ModelConfigStore.load()      config/platform.yaml
  │   ├─ build_model()                DeepSeek / OpenAI 客户端
  │   ├─ build_state_store()          Redis / 文件
  │   └─ AgentRuntime(...)
  ▼
app/api/routes.py :: chat()
  │ _ctx() → TenantContext(org, user, agent, session)
  │   · id 正则校验，拒绝 ../、斜杠、超长
  ▼
app/api/sse.py :: sse_response()
  │ 后台任务把运行时事件塞进队列，HTTP 层每 12s 发一次 ": ping"
  ▼
app/runtime/harness.py :: AgentRuntime.stream_turn()
```

`stream_turn()` 内部按顺序做这些事：

1. **消息与模型检查**：空消息拒绝；`self.model is None` 直接发 `error(kind=model_not_configured)`，不进入任何后续逻辑。
2. **租户校验**：`TenantRepository.exists(org, user)`。
3. **准入控制**：`TenantRateLimiter.check(org)`，Redis 固定窗口 100/min，Redis 不可用退进程内计数。
4. **会话锁**：`asyncio.Lock`，同一个 `org:user:agent:session` 同时只允许一轮。
5. **会话元数据**：`SessionRepository.ensure/touch`，标题取首条消息，状态 `idle / awaiting_approval / error`。
6. **工作区**：`WorkspacePool.acquire()` → `LocalWorkspace(workdir=data/workspaces/{org}/{user})`，首次 `initialize()` 后复用。
7. **加载状态**：`StateStore.get("agent:{org}:{user}:{agent}:{session}")` → `AgentState.model_validate()`；每轮用数据库里最新的模式和规则重建 `PermissionContext`（所以控制台改规则立即生效）。
8. **挂起检查**：`state.get_awaiting_tool_calls("harness")` 非空说明上一轮还在等审批，拒绝新消息，返回 `session_parked`。
9. **构建 Agent**：见下一节。
10. **驱动事件流**：`agent.reply_stream(UserMsg(...), yield_final_msg=True)`，把 AgentScope 事件翻译成平台 SSE。
11. **收尾**：无论成功、挂起还是异常，`finally` 里 `agent.state.model_dump(mode="json")` 写回状态存储，更新会话元数据，写 `turn.end` 审计。

---

## 3. Agent 装配（`_build_agent`）

```python
builtin = await workspace.list_tools()          # Bash / Read / Write / Edit / Glob / Grep
custom  = build_enterprise_tools(ToolDeps(...)) # sql_query / skill_save
mcp     = await self._mcp_clients(ctx)          # 内置业务 MCP + 第三方 MCP
toolkit = Toolkit(
    tools=[*builtin, *custom],
    skills_or_loaders=[LocalSkillLoader(org_skill_dir, scan_subdir=True)],
    mcps=mcp,
)
return Agent(
    name="harness",
    system_prompt=await self._system_prompt(ctx),   # 租户信息 + 行为约束 + AGENTS.md
    model=self.model,
    toolkit=toolkit,
    state=state,                                    # 含 PermissionContext
    offloader=workspace,                            # 大工具结果落盘 + 工作区指令
    context_config=ContextConfig(
        trigger_ratio=compact_threshold / max_context_tokens,
        tool_result_limit=tool_result_eviction_chars,
        compression_fallback_to_truncation=True,
    ),
    react_config=ReActConfig(max_iters=agent_max_steps),
    injection_config=InjectionConfig(timezone="Asia/Shanghai"),
)
```

---

## 4. AgentScope 内部的 ReAct 循环

```
ReplyStartEvent
   │
   ├─ reasoning ──────────────────────────────────────────────┐
   │    组装 system prompt + runtime state + context           │
   │    ModelCallStartEvent → 模型返回 text / tool_calls       │
   │    ModelCallEndEvent                                      │
   │                                                           │
   ├─ acting（有 tool_calls 时）                                │
   │    for each tool_call:                                   │
   │      JSON Schema 校验                                      │
   │      PermissionEngine.check_permission()                  │
   │        ALLOW  → Toolkit.call_tool() → ToolResult 事件      │
   │        DENY   → 写 denied tool result，模型看到拒绝原因     │
   │        ASK    → RequireUserConfirmEvent，本轮挂起           │
   │      tool result 追加进 context                            │
   │                                                           │
   └─ 没有 tool_calls 或达到 max_iters → ReplyEndEvent ◄────────┘
```

这就是标准的 ReAct（reasoning + acting）：模型先推理，产生动作（工具调用），工具结果作为观察
回到上下文，再进入下一轮推理。区别只是 AgentScope 把这套循环拆成了类型化事件，平台能逐步转发，
而不是等整轮结束才拿到结果。

**平台没有自己写第二套 ReAct**，也没有在 `before/after` 钩子里重新实现工具调度。

---

## 5. 平台如何翻译事件

`harness._drive()` 消费 `AgentEvent`：

| AgentScope 事件 | 平台事件 | 说明 |
|---|---|---|
| `ReplyStartEvent` | `turn.start` / `turn.reply.start` | reply_id 从这里产生 |
| `TextBlockDeltaEvent` | `text.delta` | 增量文本 |
| `ThinkingBlockDeltaEvent` | `thinking.delta` | 折叠展示 |
| `ToolCallStart/End` | `tool.call.start/end` | 参数从 state 的 ToolCallBlock 回填 |
| `ToolResultStart/Delta/End` | `tool.result.*` | 输出、状态、耗时 |
| `ModelCallEndEvent` | `model.usage` | token 用量 |
| `RequireUserConfirmEvent` | `approval.required` | 平台在此写审批记录 |
| `ReplyEndEvent` | 并入 `turn.end` | 状态、耗时、上下文占用 |
| `ExceedMaxItersEvent` | `error(max_iters)` | 达到步数上限 |

---

## 6. 权限决策链（平台不重写）

`PermissionService.context_for(org, workspace)` 把数据库规则编译成 AgentScope `PermissionContext`：

```
1. deny 规则           → DENY
2. ask 规则            → ASK（附建议规则）
3. 只读快速通道         → ALLOW（Read/Glob/Grep、只读 Bash、标注 readOnlyHint 的 MCP 工具）
4. 工具自身安全检查      → ALLOW / DENY / 安全 ASK（不可被 allow 规则覆盖）
5. allow 规则           → ALLOW
6. 模式兜底             → EXPLORE: 写拒绝；DEFAULT: ASK；DONT_ASK: 工作区编辑放行，其余拒绝
```

模式映射：`EXPLORE→EXPLORE`、`ASK→DEFAULT`、`DONT_ASK→DONT_ASK`、`ACCEPT_EDITS→ACCEPT_EDITS`。
`BYPASS` 不暴露。

---

## 6.5 子 Agent 编排

```
父 Agent 调 agent_spawn(name, task, background?)
  ├─ 前台：SubagentService._run_blocking
  │    建 LocalWorkspace(child_dir) → 读/建子 AgentState（key 带 :sub:{id}）
  │    Toolkit = 内置工具（只读规格只给 Read/Glob/Grep）+ sql_query
  │    Agent(...) → reply(task) → 返回结构化摘要
  │    结果写入 plat_subagents，父 Agent 立即继续推理
  └─ 后台：spawn_background
       asyncio.create_task；父 Agent 本轮直接返回
       子 Agent 完成后写 plat_subagents(status=done)
       父 Agent 下一轮构建 system prompt 时读到未通知记录
       → 注入 <subagent-results> → 标记 notified=1
```

权限：子 Agent 继承租户规则，但只读规格强制 `EXPLORE`，其余降级 `DONT_ASK`（无人值守）。
编排工具本身对父 Agent 声明 `is_read_only=True`，所以 EXPLORE 模式下也能委派，而不会获得写权限。

## 6.6 Plan Mode

```
POST /api/sessions/plan-mode {enabled:true}
  → PlanRepository.create（若无计划）
  → SessionRepository.set_plan(plan_mode=1, plan_id)
下一轮 _build_agent：
  → plans.state() 读到 planMode
  → permission_context.mode = EXPLORE（硬只读）
  → 注入 <plan-mode> 规则 + 当前计划正文
  → 额外挂载 plan_read / plan_write / plan_finish
plan_write：
  → 解析 "- [ ]" 步骤 → plat_plans.steps_json
  → 写 workspace/plans/{id}.md
退出计划模式：plan_mode=0，计划保留可查
```

## 7. HITL 挂起与恢复

**挂起**（`_drive` 收到 `RequireUserConfirmEvent`）：

1. `ApprovalRepository.create()` 写 `plat_approvals`：reply_id、tool_calls 快照、建议规则、过期时间。
2. 发 `approval.required`。
3. AgentScope 生成一条“等待确认”的占位消息，`reply_stream` 结束。
4. `_finish()` 把 `AgentState` 写 Redis，会话状态改 `awaiting_approval`，发 `turn.end(status=awaiting_approval)`。
5. 进程可以退出；状态和审批都在外部存储里。

**恢复**（`POST /api/agent/approve` → `stream_resume`）：

1. 校验审批归属、状态、TTL。
2. 读 `AgentState`，重建 `PermissionContext` 和 Agent。
3. `state.get_awaiting_tool_calls()` 找到仍处于 `ASKING` 的 tool call。
4. 若用户勾选“记住”，把 `suggested_rules` 转成 `allow` 规则写数据库，并放进 `ConfirmResult.rules`。
5. 构造 `UserConfirmResultEvent(reply_id, confirm_results)` 喂回 `agent.reply_stream(event)`。
6. AgentScope 把 tool call 状态改为 `ALLOWED`，执行工具，继续 ReAct 循环；拒绝则写 `DENIED` 结果让模型解释。
7. 再次 `_finish()` 落盘。

恢复不重跑之前的推理，只从暂停点继续。

---

## 8. 状态与上下文

- `AgentState` 是一个 Pydantic 模型，字段：`session_id / summary / context / reply_context / permission_context / tool_context / tasks_context / middle_context`。
- 平台整包 JSON 化后写 Redis，key `agentplatform:state:agent:{org}:{user}:{agent}:{session}`，TTL 7 天；Redis 不可用写文件。
- 上下文压缩由 `ContextConfig` 负责：达到 `trigger_ratio` 时生成结构化摘要（Task Overview / Current State / Important Discoveries / Next Steps / Context to Preserve），大工具结果超过 `tool_result_limit` 落盘，压缩失败退化为截断。
- 平台不额外维护 MEMORY.md 或第二套历史，避免和压缩器配对逻辑冲突。

---

## 9. MCP 链路

**内置业务服务** `mcp_service/server.py`（独立进程，端口 9100）：

- 工具：`order_summary`、`recent_orders`、`order_detail`、`customer_lookup`、`service_health`
- 全部标注 `readOnlyHint`，AgentScope 生成的 `MCPTool.is_read_only=True`
- 租户身份从请求头 `X-Org-Id` 读取，由平台 `mcp_registry.build_client()` 在每轮注入
- 业务库查询复用 `sql_query` 的租户快照逻辑

**第三方示例服务** `mcp_service/partner.py`（独立进程，端口 9101）：

- 工具：`search_knowledge`、`list_sources`、`partner_health`
- Bearer 鉴权，平台注册表里配置 `Authorization` 头
- 平台通过同一个 `MCPClient` 接入，不写任何专用适配代码

**平台侧注册表**（`app/mcp_registry.py`）：

1. `seed_all()` 为每个租户写入 `builtin_business` 和 `partner_knowledge` 两条记录。
2. `AgentRuntime._mcp_clients()` 遍历注册表，`probe()` 带 5s 超时列出工具；不可达就跳过本轮，状态写回 `plat_mcp_servers`。
3. 可达服务构造 `MCPClient` 加入 Toolkit；工具名形如 `mcp__builtin_business__order_summary`。
4. 权限引擎按普通工具处理：内置只读工具已有 seed allow 规则，第三方工具默认 ASK。
5. 控制台「接入 → MCP」可以测试连接、看工具清单、添加/删除第三方服务。

---

## 9.5 技能后端与审批回放

技能：`SkillService` 先写 `plat_skills`，再按租户后端（`plat_org_settings.skill_backend`）落产物：

| 后端 | 产物 |
|---|---|
| `postgres` | 仅表记录 + 磁盘物化 |
| `git` | `data/skill-repo/{org}/{name}/SKILL.md` + `git commit`，`git log` 可查历史 |
| `configmap` | `data/skill-configmaps/{org}-skills.yaml`（K8s ConfigMap 清单） |

三种后端都会物化 `data/skills/{org}/{name}/SKILL.md`，因为 `LocalSkillLoader` 只读磁盘。

审批回放：`GET /api/sessions/messages` 额外把 `plat_approvals` 按 `reply_id`（回退按 tool_call id）
挂到消息的 `approvals` 字段，控制台据此渲染"审批记录"块。

## 9.8 每轮还会做什么（用量/记忆/通知）

```
stream_turn 开头：模型检查 → 配额检查（超限直接 quota_exceeded）
                         → 分布式会话锁（Redis SETNX，退进程内）
_drive 结束前：MCallEndEvent 累加 token → info["usage"]
_finish：
  ├─ 落 AgentState
  ├─ usage.record(...)        # 明细 + 按日聚合 + 单价计价
  ├─ memory.record_turn(...)  # 事实流水账，供 memory_search
  └─ audit(turn.end)
审批挂起时：approval.required → 后台任务发 webhook / 邮件（失败只记审计）
```

## 10. 大模型链路（多模型，无兜底）

```
plat_models（平台管理员在「大模型」里维护，可多条）
        │
        ├─ 租户绑定 plat_org_settings.model_id（且 enabled）
        ├─ 平台默认 plat_models.is_default（且 enabled）
        └─ 都没有 → ModelRegistry.client() 返回 None
                        │
                        └─ stream_turn / stream_resume 直接返回 model_not_configured
```

- `ModelRegistry.client(org_id)` 按 `(id, updated_at)` 缓存客户端；任何增删改/设默认
  都会 `invalidate`，下一轮重建，不用重启进程。
- 客户端构造走 `app/runtime/model.py::build_model`，provider 支持 deepseek / openai /
  openai_compatible（内部 vLLM、Ollama、OneAPI 都能接）。
- 子 Agent 与父 Agent 用同一个解析器，按同一租户取模型。
- 旧的 `config/platform.yaml` 只在注册表为空时导入一次，之后以数据库为准。
- 生产代码里不存在 stub / offline planner；`tests/fake_model.py` 只在测试进程里注入。

## 11. 关键文件索引

| 关注点 | 文件 |
|---|---|
| 请求入口 | `app/main.py`、`app/api/routes.py` |
| SSE 封装 | `app/api/sse.py` |
| 轮次驱动 / 事件翻译 / 审批 | `app/runtime/harness.py` |
| Agent 装配 | `app/runtime/harness.py::_build_agent` |
| 模型注册表 | `app/models_registry.py`、`app/store/repository.py::ModelRepository` |
| 模型客户端 | `app/runtime/model.py`（构造与连通性测试） |
| 权限映射 | `app/permission/service.py` |
| 工具 | `app/tools/enterprise.py` |
| MCP | `app/mcp_registry.py`、`mcp_service/` |
| 状态持久化 | `app/store/state.py` |
| 数据库与仓库 | `app/store/db.py`、`app/store/repository.py` |
| 控制台 | `app/web/` |