# 架构说明

## 0. 技术栈

| 层 | 选型 | 备注 |
|---|---|---|
| Agent 运行时 | AgentScope 2.0.12 | ReAct、权限引擎、AgentState、事件流 |
| 后端 | Python 3.11 + FastAPI 0.165 | 72 个接口，SSE 流式 |
| 存储 | PostgreSQL（pgvector 可选）+ Redis | 无外部依赖时退 SQLite + 文件 |
| 控制台 | React 18 + Vite 5 + TypeScript 5 | 无 UI 组件库；`web/src` 构建到 `app/web` |
| MCP | mcp 2.x SDK | 自带业务服务 + 示例第三方 |
| 测试 | pytest / 自研 HTTP 冒烟 / Playwright | 104 + 47 + 13 |

## 1. 一句话

**AgentScope 负责智能体运行时，平台负责治理边界。** ReAct 循环、上下文压缩、权限引擎、工具执行、HITL 挂起全部用 AgentScope 2.0 的原生实现；平台层只做租户寻址、规则存储、状态持久化、事件翻译、审计与限流。

这不是“照文章抄一遍”，文章里的 API 形状和 AgentScope 2.0.12 的真实接口对不上（例如 `RedisSession`、`toolkit.register_tool_function`、`ContextOverflow` 兜底重试都不是这个版本的东西）。实现以安装后的源码为准，功能语义按文章落地。

**ReAct 在哪里：** AgentScope `Agent.reply_stream()` 内部完成 `reasoning → acting → observation → reasoning` 循环，平台只做装配与治理。完整调用链与源码位置见 [FLOW.md](FLOW.md)。

---

## 2. 分层

```
                        浏览器控制台（原生 JS，SSE）
                                  │
┌─────────────────────────────────▼──────────────────────────────────┐
│ 接入层  FastAPI                                                    │
│  POST /api/agent/chat · /api/agent/approve · 控制台 REST · SSE      │
│  租户从 body 或 X-Org-Id/X-User-Id/X-Session-Id 解析                │
└─────────────────────────────────┬──────────────────────────────────┘
                                  │ TenantContext(org,user,agent,session)
┌─────────────────────────────────▼──────────────────────────────────┐
│ 平台运行时  AgentRuntime                                           │
│  会话锁 · 限流 · 状态读取/写回 · 事件翻译 · 审批记录 · 审计         │
└───────┬─────────────────┬───────────────────────┬──────────────────┘
        │                 │                       │
┌───────▼───────┐ ┌───────▼────────┐ ┌────────────▼──────────────────┐
│ AgentScope     │ │ 规则/技能/审批  │ │ 状态与存储                     │
│ Agent          │ │ PostgreSQL      │ │ Redis: AgentState              │
│ ├ Permission   │ │ plat_* 表       │ │ 文件: 降级后端                 │
│ ├ ContextConfig│ └────────────────┘ │ DB: 审计/技能/规则/审批/会话   │
│ ├ Toolkit      │                    └────────────────────────────────┘
│ ├ Workspace    │
│ └ Events       │
└────────────────┘
```

进程内只有三样东西：连接池、模型客户端、工作区实例池。会话、规则、技能、审批、审计都不在进程里，副本随时可以死。

---

## 3. 一次 turn 的完整路径

1. **解析租户**：body/header → `TenantContext`。id 过正则，拒绝 `..`、`/`、超长，路径穿越在入口就死。
2. **准入**：租户存在性 → Redis 固定窗口计数（org 维度，100/min）→ 同会话 `asyncio.Lock`，防止同一 session 并发两轮。
3. **准备状态**：`state_store.get("agent:{org}:{user}:{agent}:{session}")`。有就走 `AgentState.model_validate`，没有就新建。`permission_context` 每轮按数据库里最新的模式和规则重建，所以控制台改规则下一轮就生效。
4. **准备运行环境**：`WorkspacePool` 按 org/user 复用 `LocalWorkspace`；`Toolkit` 每轮组装（内置六个工具 + `sql_query` + `skill_save` + MCP client + skill loader）。工作区实例跨 session 共享，工具清单每轮重建，避免把上一个 session 的 tenant 闭包带进来。
5. **构建 Agent**：`Agent(name="harness", state=..., toolkit=..., offloader=workspace, context_config=..., react_config=...)`。
6. **驱动事件**：`agent.reply_stream(inputs)` 逐条产出 AgentScope 事件，平台翻译成统一 SSE 事件。文本增量、工具开始/参数/结果、模型用量、权限挂起全部在这条流里。
7. **挂起或结束**：
   - 出现 `RequireUserConfirmEvent` → 写 `plat_approvals`（reply_id + tool_call 快照 + 建议规则 + 过期时间）→ 发 `approval.required` → `turn.end.status=awaiting_approval`。
   - 正常结束 → 发 `turn.end`。
8. **落盘**：`finally` 里无条件 `agent.state.model_dump(mode="json")` 写回状态存储，更新 `plat_sessions`（标题/预览/状态），写审计。请求断开导致生成器取消时同样会走 finally。

**关键点**：Agent 对象不跨请求存活。挂起时停的是 `AgentState` 里的 tool call 状态（`ASKING`），不是进程里的协程。恢复时新副本加载 state，把 `UserConfirmResultEvent` 喂给 `reply_stream`，AgentScope 从暂停点继续执行工具，不重跑推理。

---

## 3.2 身份、角色与平台管理

`plat_users` 从"租户成员表"升级为"账号表"：新增 `email / password_hash / status /
must_change_password / last_login_at`，保留 `(org_id, user_id)` 作为寻址键，因此历次会话、
审计、工作区路径都不需要迁移。

| 角色 | 管理范围 | 落点 |
|---|---|---|
| `platform_admin` | 所有组织、模型配置、技能后端、全局审计 | `plat_tenants` 中 `platform` 虚拟组织 |
| `org_admin` | 本组织账号/邀请/规则/技能/MCP/模式 | 各业务组织 |
| `member` | 自己的会话与审批 | 同上 |

鉴权实现要点：

- 口令 scrypt（n=2^14, r=8, p=1），存 `scrypt$n$r$p$salt$hash`；
- 令牌是 32 字节随机串，库里只存 sha256 摘要，支持按用户吊销、改密保留当前会话；
- Cookie `ap_session` 为 HttpOnly + SameSite=Lax；CSRF 用双提交（`ap_csrf` Cookie + `X-CSRF-Token` 头）；
- 登录失败按「邮箱 + 来源」计数，5 次锁 15 分钟；
- 首次启动创建平台管理员，口令落 `data/bootstrap-credentials.txt`（600）。

管理接口分两层：`/api/auth/*`（账号与邀请，租户管理员可用）与 `/api/admin/*`（组织、
租户特性开关、平台总览，仅平台管理员）。租户管理员只能管自己的组织，校验在路由层完成。

## 3.4 多模型注册表

模型从"一份 YAML"升级为"一张表 + 一个解析器"：

```
plat_models:            模型本身（provider / model / base_url / api_key / enabled / is_default）
plat_model_assignments: 模型 × 租户（org_id="*" 表示全平台可用）
plat_org_settings:      model_id = 该租户绑定的模型

解析顺序（ModelRegistry.resolve_raw）：
  ① eligible = 已分配给该租户（含 "*"）且 enabled 的模型；为空 → 直接判定无模型
  ② 租户绑定落在 eligible 内 → 用绑定的
  ③ 否则用 eligible 的第一个（默认模型排最前）
  ④ eligible 为空 → 对话入口返回 model_not_configured
```

"分配"是硬门槛：没有分配的租户在 catalog 里看不到、也绑定不了（400），
这比"能看到但用不了"更符合商业化产品的租户边界。

- 写入只允许平台管理员（`/api/admin/models/*`）；租户管理员只能从 `/api/models/catalog`
  里选一个绑定（`PUT /api/admin/org-settings {modelId}`）或恢复默认。
- 客户端按 `(模型 id, updated_at)` 缓存；任何增删改都会 `invalidate`，下一轮重建。
- 旧的 `config/platform.yaml` 只在注册表为空时导入一次，避免升级后模型丢失。
- 子 Agent 与父 Agent 用同一解析器，按同一租户取模型。
- 健康检查只暴露 `configured / total / name / provider`，接口永远不回明文密钥。

## 3.5 模型配置：没有兜底

`config/platform.yaml` 是模型配置的唯一事实来源：

```
ModelConfigStore.load_or_bootstrap()
  ├─ 文件存在 → ModelConfig.model_validate
  ├─ 文件不存在 + MODEL_API_KEY → 固化成 YAML（chmod 600）
  └─ 都没有 → model = None
```

`Platform.startup()` 只有拿到完整配置（provider / name / base_url / api_key）才 `build_model()`。
`AgentRuntime.stream_turn()` 和 `stream_resume()` 第一步检查 `self.model is None`，直接返回
`model_not_configured`，不创建 Agent、不读状态、不写审计。

控制台「接入 → 模型」调用 `PUT /api/model/config`：先构造客户端，成功后才原子写 YAML 并热替换
`runtime.model`。`POST /api/model/test` 会发一次最小请求验证密钥/地址/模型名，不落盘。

生产代码里不存在 stub / offline planner；`tests/fake_model.py` 只在测试进程里注入。

## 4. 多租户寻址

`TenantContext` 是唯一寻址源，四个维度都参与 key：

| 用途 | 派生 |
|---|---|
| 工作区 | `data/workspaces/{org}/{user}/`（`LocalWorkspace.workdir`） |
| Agent 私有区 | `.../agents/{agent}/`（技能、计划） |
| 状态 | `agent:{org}:{user}:{agent}:{session}` |
| 快照槽 | `{org}/{user}/{session}` |
| 技能 | PostgreSQL `(org, name)` + 物化到 `data/skills/{org}/{name}/SKILL.md` |
| SQL | 工具内按 `org_id` 复制临时表，agent 的连接里根本没有别的租户的行 |

工作区共享给同一 org/user 的所有 session；session 级的隔离落在状态 key 与 `workspace/sessions/` 的 offload 目录。`agent` 维度单独分区，为后续子 Agent 留位。

---

## 5. 权限：不重写引擎

平台规则表存的是 AgentScope 原生三元组：`tool_name + rule_content + behavior(allow/deny/ask)`。

`PermissionService.context_for()` 把模式与规则编译成 `PermissionContext`，注入 `AgentState.permission_context`；`Agent` 在构造时建立 `PermissionEngine`。决策顺序由引擎负责：

```
1. deny 规则        → DENY
2. ask 规则         → ASK（附建议规则）
3. 只读快速通道      → ALLOW（Read/Glob/Grep、只读 Bash）
4. 工具自身安全检查  → ALLOW / DENY / 安全 ASK（不可被 allow 规则覆盖）
5. allow 规则        → ALLOW
6. 模式兜底          → EXPLORE: 写拒绝；DEFAULT: ASK；DONT_ASK: DENY
```

文章里的三态（ALLOW/DENY/ASK）、模式（EXPLORE/DONT_ASK）、内置检查（危险路径、`rm -rf /`、命令注入）都在引擎里，含 `bypass_immune` 语义。

平台额外做两件事：

- **模式映射**：`EXPLORE→EXPLORE`、`ASK→DEFAULT`、`DONT_ASK→DONT_ASK`、`ACCEPT_EDITS→ACCEPT_EDITS`。`BYPASS` 不暴露给控制台。
- **规则学习**：`RequireUserConfirmEvent.tool_calls[].suggested_rules` 是引擎生成的建议。审批通过且用户勾选“记住”时，这些规则转成 `allow` 写入 `plat_permission_rules(source='learned')`，同时塞进本次 `ConfirmResult.rules`。下一次 `context_for` 就会带上它。

注意 AgentScope 的 `DONT_ASK` 不是“全拒”：工作区内编辑会自动放行（无人值守版的 ACCEPT_EDITS），越界才拒。控制台文案和测试按这个真实语义写。

---

## 6. HITL 状态机

```
user msg ──► reasoning ──► tool_call(Write)
                              │
                     permission = ASK
                              │
                    RequireUserConfirmEvent
                              │
             ┌────────────────┴────────────────┐
             │ 平台：写审批记录（reply_id,       │
             │ tool_calls, suggested_rules, TTL）│
             │ turn.end: awaiting_approval      │
             └────────────────┬────────────────┘
                              │  （进程可以退出，Redis 里 state 保留）
        POST /agent/approve    │
                              ▼
                  UserConfirmResultEvent(reply_id, ConfirmResult[])
                              │
                     AgentScope 校验 tool_call 仍在 ASKING
                              │
                  允许：执行工具 → 继续 ReAct
                  拒绝：写 DENIED tool result → 继续 ReAct（模型会解释）
```

恢复只依赖三样：`AgentState`（含 `reply_context.reply_id` 与处于 `ASKING` 的 tool call）、审批记录里的 tool_call id、`UserConfirmResultEvent`。所以跨副本恢复可行，前提是工作区目录共享。

审批超时（默认 3600s）在恢复入口惰性判断；没有额外定时任务。

---

## 7. 上下文与记忆

AgentScope 的 `ContextConfig` 已经实现文章描述的三层防线，平台只负责把阈值翻译过去：

| 文章说法 | AgentScope 实现 | 这里的配置 |
|---|---|---|
| 上下文 token 预算 | `model.context_size` | `AGENT_MAX_CONTEXT_TOKENS=80000` |
| 结构化压缩触发 | `trigger_ratio` | `AGENT_COMPACT_THRESHOLD / AGENT_MAX_CONTEXT_TOKENS ≈ 0.75` |
| 压缩摘要结构 | 固定 `summary_template`：Task Overview / Current State / Important Discoveries / Next Steps / Context to Preserve | 默认模板，不改 |
| 大工具结果落盘 | `tool_result_limit` + Workspace offloader | `TOOL_RESULT_EVICTION_CHARS=80000`，落 `workspace/sessions/` |
| 溢出兜底 | `compression_fallback_to_truncation=True` | 开 |

平台不做第二套 MEMORY.md / 事实流水账。文章里的“三层记忆”在 2.0 里由 `AgentState.summary + context`、workspace 技能、审计流水三件东西共同承担；强行加一层反而会绕过压缩器的配对逻辑。

---

## 8. 工具生态

| 来源 | 工具 | 权限特征 |
|---|---|---|
| `LocalWorkspace.list_tools()` | Bash / Read / Write / Edit / Glob / Grep | 工具自带 `check_permissions`：危险路径、危险命令、工作区判断 |
| `app/tools/enterprise.py` | `sql_query` | 只读；租户过滤在工具内部完成，不依赖模型自觉 |
| 同上 | `skill_save` | 写技能表 + 物化；名字正则限制，不能路径穿越 |
| `Toolkit(skills_or_loaders=...)` | `skill_viewer` | AgentScope 内置，读取 `SKILL.md` 全文 |
| `mcp_service/server.py` | 内置业务 MCP：订单汇总、最近订单、订单详情、客户查询、健康检查 | 独立进程 9100；租户头由平台注入；全部 `readOnlyHint` |
| `mcp_service/partner.py` | 示例第三方 MCP：知识库检索、文档目录、健康检查 | 独立进程 9101；Bearer 鉴权 |
| `McpRepository` + `MCPClient` | 任意第三方 MCP 工具 | 控制台注册/测试/删除；每轮探测，不可达跳过 |

`sql_query` 的隔离方式：`ATTACH` 业务库到内存库 → 按 `org_id` 把每张表复制成临时表 → `DETACH` → `PRAGMA query_only=ON` → 执行单条 SELECT。成本是每次查询复制该租户的行；生产上更合适的是数据库行级安全（RLS）或按租户分库，接口不变。

`FunctionTool` 不设静态权限，所以 `sql_query` / `skill_save` 也走规则表。种子规则里给了 allow（读查询、受控技能写入），删掉规则后它们同样会弹审批。

---

## 9. 状态、恢复与扩容

`AgentState` 是一个 Pydantic 模型，包含 `session_id / summary / context / reply_context / permission_context / tool_context / tasks_context / middle_context`。平台把它整体 JSON 化：

```
Redis: agentplatform:state:agent:{org}:{user}:{agent}:{session}   TTL 7d
文件:  data/state/{safe}.{sha256[:24]}.json（原子替换写入）
```

副本无状态的含义是：

- 同一 key 在任意副本上 `model_validate` 后得到等价 Agent；
- 状态里不含进程内句柄（工具句柄由 Toolkit 重建，工作区由磁盘重建）；
- 滚动发布时老副本写回、新副本读取，挂起中的审批不丢。

限制：`LocalWorkspace` 的文件在宿主机，多个副本必须挂同一份共享存储；否则就要用 `DockerWorkspace` 并把快照/工作区放到对象存储。`deploy/docker-compose.yml` 用 volume 演示单机；K8s 清单里留了 PVC 位置。

---

## 8.5 安全、用量与通知

**凭据加密**（`app/crypto.py`）：Fernet 对称加密，密钥来源优先级
`ENCRYPTION_KEY` → `SECRET_KEY`（SHA256 派生）→ 自动生成 `config/secret.key`(600)。
密文带 `enc:v1:` 前缀；启动时 `migrate_plaintext_secrets()` 把历史明文就地加密；
仓库层对外只回掩码，内部用 `get_raw()` 拿解密值构造客户端。

**分布式会话锁**（`app/locks.py`）：`SET NX PX` + Lua 校验删除；Redis 抖动或不可用
时降级进程内 `asyncio.Lock`，健康检查 `backends.sessionLock` 明示当前后端。

**用量与配额**（`app/usage.py`）：`plat_usage` 逐轮明细、`plat_usage_daily` 按
(租户, 日, 模型) 聚合；金额=输入/1e6×单价+输出/1e6×单价。配额是自然月口径，
0 表示不限；`stream_turn` 在模型检查之后、建会话之前拦截，返回 `quota_exceeded`。

**审批通知**（`app/notify.py`）：webhook（租户可覆盖平台默认）+ SMTP；后台任务发送，
失败只写 `notify.failed` 审计，不影响审批挂起/恢复。

**结构化日志**（`app/logging_setup.py`）：JSON 一行一条，字段固定 + `request_id` +
`org/user/session`；HTTP 中间件生成并回写 `X-Request-Id`。

## 8.6 三层记忆与团队流水线

- 第一层：`AgentState.context` + 结构化压缩（AgentScope）；
- 第二层：`workspace/agents/{agent}/MEMORY.md`，通过 `memory_save/memory_read` 读写，
  超 16KB 淘汰最旧段落，每轮摘 2KB 注入系统提示；
- 第三层：`plat_facts` 事实流水账，每轮结束写一条（用户/回答/工具），
  `memory_search` 按关键词跨会话召回。

团队流水线（`app/teams.py`）：`workspace/teams/*.md` 声明 `roles: [researcher, writer, reviewer]`，
`team_run` 顺序执行，每一步复用子 Agent 的独立工作区与状态，上游输出作为下游输入，
步骤与耗时写 `plat_team_runs`。

## 9.0 关于向量检索

已实现可选向量检索（`app/vector.py`）：向量模型注册表（平台管理员配置）、
知识库按标题/长度切块、PostgreSQL + pgvector（HNSW，余弦）排序，SQLite 退
Python 余弦；Agent 侧工具 `knowledge_search` 做混合检索。
没配向量模型时自动降级为关键词并标 `degraded=true`，不假装有语义。
判断"要不要上向量"的标准仍见 [VECTOR.md](VECTOR.md)。

## 9.1 团队流水线

`team_run` 与 `agent_spawn` 的分工：前者是固定角色的接力（researcher → writer → reviewer），
后者是"把一件事交给一个专家"。两者共用子 Agent 的隔离能力（独立工作区、独立 AgentState、
继承租户规则），团队只是多了一层"上游输出作为下游输入"的编排。

## 9.2 子 Agent、Plan Mode、技能后端

**子 Agent**（`app/subagents.py`）：规格文件在 `workspace/subagents/*.md`，运行时用独立的
`LocalWorkspace` + 独立 `AgentState`（key `...:sub:{id}`）装配子 Agent。前台阻塞返回，
后台 `asyncio.create_task` 并写 `plat_subagents`，父 Agent 下一轮读到未通知记录后注入
`<subagent-results>`（反向推送）。只读规格只给 Read/Glob/Grep + sql_query，权限强制
EXPLORE；可写规格降级 DONT_ASK（写只能落在自己的工作区）。

**Plan Mode**（`app/plans.py`）：会话级 `plan_mode` 开关 + `plat_plans` 计划表 + 磁盘
`workspace/plans/{id}.md`。开启时权限模式硬压到 EXPLORE，系统提示注入计划规则，额外挂载
`plan_read/write/finish`。计划工具声明 `is_read_only=True`，因为 EXPLORE 会拒绝一切非只读
工具且不受 allow 规则影响，而计划工具只写平台自己的表与文档。

**技能后端**（`app/skills.py`）：`SkillService` 在 `plat_skills` 之外按租户后端落产物
（postgres / git / configmap），始终物化 `data/skills/{org}/{name}/SKILL.md` 供
`LocalSkillLoader` 读取。Git 后端每次保存一次提交，`git_history()` 可查版本。

## 9.5 MCP 双引擎

**内置服务**：`mcp_service/server.py` 是独立进程，通过 Streamable HTTP 暴露 5 个只读工具。
平台在 `_mcp_clients()` 里按注册表构造 `MCPClient`，对内置服务额外注入
`X-Org-Id / X-User-Id / X-Agent-Id`。服务端每个工具都从请求头取租户，查询复用
`sql_query` 的租户快照，模型无法通过参数越权。

**第三方服务**：注册表只存 URL、认证头和状态。`mcp_registry.probe()` 在添加、手动测试、
每轮对话前用 5 秒超时列出工具；失败写 `status=error` 并跳过本轮，不阻塞对话。
第三方工具默认走普通权限规则（ASK），要放行需在控制台加 allow 规则。

工具名由 AgentScope 生成：`mcp__{client_name}__{tool_name}`，因此 client name 固定为
`builtin_business` / `partner_knowledge`，规则可以跨租户复用。

## 10. 事件、审计与可观测

AgentScope 事件 → 平台事件（SSE）的映射：

| AgentScope | SSE | 说明 |
|---|---|---|
| `ReplyStartEvent` | `turn.start` / `turn.reply.start` | reply_id 从这里开始贯穿 |
| `TextBlockDeltaEvent` | `text.delta` | 直接转发增量 |
| `ThinkingBlockDeltaEvent` | `thinking.delta` | 控制台折叠 |
| `ToolCallStart/End` | `tool.call.start/end` | 参数从 state 里的 ToolCallBlock 补 |
| `ToolResult*` | `tool.result.start/delta/end` | 输出截断 6000 字符给前端，完整内容在 state/offload |
| `ModelCallEndEvent` | `model.usage` | 逐次 token |
| `RequireUserConfirmEvent` | `approval.required` | 平台在这里落审批记录 |
| `ReplyEndEvent` | （并入 `turn.end`） | 平台汇总 duration/usage/context |
| `ExceedMaxItersEvent` | `error(max_iters)` | |
| `HintBlockEvent` | `hint` | 过滤 runtime-state 的系统注入，避免污染 UI |

审计表 `plat_audit` 记录：`tool.result`、`permission.deny`、`permission.ask`、`approval.allow/deny`、`tool.sql`、`skill.save`、`turn.end`。字段包括 org/user/session/agent、工具、action、target、decision、stage、耗时、detail。控制台的“审计”页就是这张表。

指标来自审计聚合 + sessions/approvals 计数，不做独立 Prometheus 导出；要接监控就在 `/api/metrics` 外面套 exporter。

---

## 11. 治理

- **限流**：Redis `INCR` + `EXPIRE` 固定窗口，key 按 org 和分钟；Redis 不可用自动退进程内计数。文章写的是令牌桶，行为等价、实现更简单，接 Lua 可以无缝替换。
- **健康检查**：`/api/health` 返回 DB/状态存储/限流后端/模型/AgentScope 版本与各项阈值，K8s readiness 直接用。
- **会话锁**：单进程内的 `asyncio.Lock`，只防同副本并发；跨副本并发要靠 Redis 锁（未做，控制台单用户场景够用）。
- **审批 TTL**：3600s，惰性过期；`plat_approvals` 保留记录用于审计。

---

## 12. 与 NestJS 对照实现的关系

文章用 NestJS 做“平台门面与治理”的对照实现。这里的对应关系：

| NestJS 侧 | 这里 |
|---|---|
| `AgentModule` / 配置工厂 | `app/platform.py` + `app/config.py` |
| `Guard` 解析租户 | `_ctx()` + `TenantContext` |
| `@nestjs/throttler` | `TenantRateLimiter`（Redis 固定窗口） |
| `@nestjs/terminus` | `/api/health` |
| TypeORM `agent_skills` | `SkillRepository` + `plat_skills` |
| `ContextManager`（Redis 列表） | 直接存 `AgentState`，不做第二套历史 |
| `DockerSandbox` | `LocalWorkspace` / `DockerWorkspace` |
| `McpRegistry` | `McpRepository` + `Toolkit(mcps=...)` |
| SSE Controller | `sse_response()` |

没有做 NestJS 服务本身：文章的主实现是 Python，NestJS 是治理对照；这里把治理做进了同一个 Python 进程，接口边界（REST/SSE、环境变量名）保持一致，将来拆成独立网关不需要改 Agent 侧。

---

## 12.5 审批回放

`plat_approvals` 保留已处理记录（`status=decided`、decision、remember、decidedAt）。
`/api/sessions/messages` 按 `reply_id` 把审批记录挂回对应助手消息，`reply_id` 缺失时用
tool_call id 兜底匹配。控制台据此在回放里渲染审批记录块，已解决的不再可点。

## 13. 已知取舍

1. **审批恢复要求工作区共享**。状态在 Redis 里，但如果工作区是本机盘，另一个副本恢复后写文件会写到自己盘上。compose 用共享 volume，K8s 需要 PVC/OSS。
2. **`LocalWorkspace` 不是硬隔离**。Bash 工具在宿主机执行，路径 jail 只能挡“误操作”，挡不住刻意逃逸。生产必须 Docker/K8s/E2B；本机没有 Docker，`DockerWorkspace` 路径未实测。
3. **SQL 租户过滤是复制快照**。数据量小时最简单、最不容易漏；大表要换 RLS 或分库，工具签名可以保留。
4. **审计同步写**。每轮 3~5 条 insert，PostgreSQL 下没问题；高并发应改成队列批量写。
5. **单副本会话锁**。同一 session 在两个副本并发请求，最后写入者赢。要严格串行得加 Redis 分布式锁。
6. **子 Agent / Plan Mode / 技能多后端**未实现。AgentScope 有 `pipeline`、task 工具、`SkillLoaderBase` 抽象，接进来是增量，不是架构问题。
7. **MCP 的可用性依赖服务进程**。本机用 `scripts/dev.sh` 一起拉起两个服务；生产是独立 Deployment，挂了本轮自动跳过，不影响主链路。
8. **Docker 沙箱未实测**。`WORKSPACE_BACKEND=docker` 走 `DockerWorkspace`，代码路径已接好，本机没有 Docker，需要自行验证。
9. **平台管理员口令落在本地文件**。演示可用；生产应改成外部 IdP / Secret Manager。
10. **模型配置是明文 YAML**。文件权限 600，生产应换成 Secret Manager / KMS，或把 API Key 放在网关侧，平台只保留短期凭证。
8. **限流是固定窗口**，不是令牌桶；突发流量允许一个窗口内的尖峰。
9. **控制台无鉴权**。演示绑定 127.0.0.1；生产要在前面放网关（JWT/OAuth2），平台侧已经只认 `X-Org-Id/X-User-Id`。