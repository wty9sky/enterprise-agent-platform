# AgentScope 企业级 Agent 平台

基于 **AgentScope 2.0（Python）** 的多租户 Agent 平台：注册登录与角色权限、租户隔离、权限三态、人工审批（HITL）、子 Agent 编排、Plan Mode、状态外置、上下文压缩、技能仓库（Postgres/Git/ConfigMap）、自带 MCP 服务端与第三方 MCP 接入、审计与限流。

**没有本地模型兜底。** 平台可以启动、可以登录、可以回放历史会话、可以管理配置，但在 `config/platform.yaml`（或控制台「接入 → 模型」）里配置好服务商、模型名和 API Key 之前，对话入口直接返回 `model_not_configured`。

---

## 60 秒启动

```bash
cd enterprise-agent-platform
./scripts/dev.sh          # 自动建 venv，并同时拉起平台与两个自带 MCP 服务
# 平台：        http://127.0.0.1:8099
# 内置业务 MCP：http://127.0.0.1:9100/mcp
# 第三方知识库 MCP：http://127.0.0.1:9101/mcp
```

所有命令统一收在根目录 `package.json`：

| 命令 | 用途 |
|---|---|
| `npm run setup` | 建 Python venv、装前后端依赖 |
| `npm run dev` | 一条命令：构建控制台、启动平台 + MCP + 演示模型，就绪后自动打开页面（`dev:raw` 不自动打开） |
| `npm run build` | 构建控制台并打包出完整项目（`dist/` 目录与 `.tar.gz`） |
| `npm run docker:up` / `docker:down` / `docker:logs` | Docker Compose 启动、停止、看日志 |
| `npm run baota:pack` | 生成宝塔部署包；`baota:nginx` / `baota:services` 查看清单 |
| `npm run e2e` | 端到端冒烟测试 |

演示账号（口令见下表，首次登录建议改密）：

| 组织 | 账号 | 口令 | 角色 |
|---|---|---|---|
| acme | `alice@acme.local` | `Alice@123456` | 租户管理员 |
| acme | `bob@acme.local` | `Bob@123456` | 普通成员 |
| globex | `carol@globex.local` | `Carol@123456` | 租户管理员 |
| internal | `dev@internal.local` | `Dev@123456` | 租户管理员 |

平台管理员 `admin@platform.local` 的口令在首次启动时随机生成，写入 `data/bootstrap-credentials.txt`（权限 600），登录后请立即修改并删除该文件。也可以用 `BOOTSTRAP_ADMIN_PASSWORD` 指定。

配模型（**多模型，平台管理员统一管**）：

1. 用平台管理员登录 →「大模型」→ 新增模型：provider（DeepSeek / OpenAI / OpenAI 兼容）、模型名、Base URL、API Key →「测试连接」→ 保存 → 设为默认。
2. 可以配任意多个。**模型要分配给租户才可见**：在「大模型」卡片上点「分配」，选「全部租户」或指定组织；租户只能在分配给自己的模型里选一个绑定，未绑定就用该组织可用列表里的第一个（默认模型优先）。
3. 只是想先跑起来，也可以写一份 YAML 做一次性导入（启动时进入注册表，之后以控制台为准）：

```bash
cp config/platform.example.yaml config/platform.yaml
```

解析顺序：**租户绑定（已分配且启用）→ 该组织可用列表第一个 → 没有**。没有分配给该组织的模型时，对话入口直接拒绝，不做本地兜底。

依赖：Python 3.11+。PostgreSQL / Redis 可用就用（默认 `postgresql:///agentplatform`、`redis://127.0.0.1:6379/0`），不可用自动退到 SQLite + 文件状态存储。MCP 服务可以用 `SKIP_MCP=1 ./scripts/dev.sh` 跳过，或单独 `./scripts/mcp_servers.sh`。

![登录页](docs/assets/preview-login.png)

![大模型管理：注册表、测试连接与租户绑定](docs/assets/preview-models.png)

---

## 账号、角色与平台管理

三种角色，权限从高到低：

| 角色 | 能做什么 |
|---|---|
| `platform_admin` | 管理所有组织与账号、模型配置、技能后端、全局审计与指标；可切换查看任意租户 |
| `org_admin` | 管理本组织账号与邀请码、权限模式与规则、技能、MCP、租户特性开关 |
| `member` | 只能对话、看自己的会话与审批，权限/技能只读 |

- 登录：HttpOnly Cookie `ap_session`（12 小时），令牌只存 sha256 摘要；登出与改密会吊销旧令牌。
- 写操作需要 `X-CSRF-Token`（双提交 Cookie `ap_csrf`），缺失直接 403。
- 登录失败按「邮箱 + 来源 IP」计数，超过 5 次锁定 15 分钟。
- 自助注册：新建组织 + 首个租户管理员；也可凭邀请码加入既有组织。
- 租户隔离：`TenantContext` 从登录身份派生，客户端传的 `orgId` 必须与身份匹配，否则 403。

![平台管理：总览与组织表](docs/assets/preview-admin.png)

---

## 子 Agent 编排

规格是工作区里的 Markdown（`workspace/subagents/*.md`，带 YAML frontmatter），内置三份：

| 规格 | 只读 | 用途 |
|---|---|---|
| `researcher` | 是 | 查业务库、查知识库，输出结构化发现 |
| `writer` | 否 | 把结论写成 Markdown 落到自己的工作区 |
| `reviewer` | 是 | 只读审阅，产出问题清单 |

Agent 通过四个工具使用它们：`agent_spawn`（前台同步或后台异步）、`agent_send`（续聊同一子 Agent）、`agent_status`、`agent_list`。

- 子 Agent 有**独立工作区**（`.../agents/{agent}/subagents/{id}/`）与**独立 AgentState**（状态 key 带 `:sub:{id}`），互不污染。
- 权限继承父租户规则，但无人值守：只读规格强制 EXPLORE，其余 DONT_ASK（写操作只能落在自己的工作区）。
- 后台任务完成时写 `plat_subagents`，父 Agent **下一轮**通过 `<subagent-results>` 系统提醒收到结果（反向推送，不轮询）。
- 编排工具对父 Agent 声明为只读，因此 EXPLORE 模式下也能委派调研，而不会因此获得写权限。

控制台在会话内展示子 Agent 运行记录（状态、任务、结果）。

---

## Plan Mode

会话级开关（`plat_sessions.plan_mode`）：

1. 权限模式被强制为只读（EXPLORE），写操作一律被权限引擎拒绝；
2. 系统提示注入 `<plan-mode>` 规则，只允许产出计划；
3. 计划同时落库（`plat_plans`）与落盘（`workspace/plans/{id}.md`），步骤从 `- [ ]` 解析成结构化清单；
4. 退出计划模式后计划仍在，执行阶段可对照。

工具：`plan_read` / `plan_write` / `plan_finish`（对父 Agent 声明只读，因为只写平台自己的计划表，不碰租户业务数据）。

---

## 技能仓库：三种后端

| 后端 | 适用 | 实现 |
|---|---|---|
| `postgres` | 默认，多副本共享 | `plat_skills` 表，版本号自增 |
| `git` | 需要审计与回滚 | `data/skill-repo/{org}/{name}/SKILL.md`，每次保存一次提交，可 `git log` |
| `configmap` | 云原生挂载热更新 | 生成 `data/skill-configmaps/{org}-skills.yaml`（K8s ConfigMap 清单） |

无论哪种后端，都会物化到 `data/skills/{org}/{name}/SKILL.md`，因为 AgentScope 的 `LocalSkillLoader` 只认磁盘。后端按租户设置（`plat_org_settings.skill_backend`），平台管理员可在管理台切换。

---

## MCP：自带服务端 + 第三方接入

**自带服务端**（与本项目一起发布，独立进程）：

| 服务 | 端口 | 工具 |
|---|---|---|
| `mcp_service/server.py` | 9100 | `order_summary` `recent_orders` `order_detail` `customer_lookup` `service_health`（全部 `readOnlyHint`） |
| `mcp_service/partner.py` | 9101 | `search_knowledge` `list_sources` `partner_health`（Bearer 鉴权） |

内置服务的租户身份来自请求头 `X-Org-Id`，由平台在每轮 `mcp_registry.build_client()` 注入，模型无法篡改；查询复用 `sql_query` 的租户快照逻辑。

**第三方接入**：注册表（`plat_mcp_servers`）只存 URL、认证头与探测结果。添加/测试/每轮对话前都会用 5 秒超时 `list_tools()` 探测；失败写 `status=error` 并跳过本轮，不阻塞对话。工具名形如 `mcp__builtin_business__order_summary`。

![MCP 服务与工具清单](docs/assets/preview-mcp.png)

---

## 审批与回放

- 挂起：`RequireUserConfirmEvent` → 写 `plat_approvals` → 状态落 Redis → `turn.end(status=awaiting_approval)`。
- 恢复：`UserConfirmResultEvent` 从暂停点继续，不重跑推理；勾选「记住规则」会把建议规则转成 allow 规则入库。
- **回放**：`GET /api/sessions/messages` 现在会把审批记录挂到对应助手消息上（`approvals` 字段，含 decision / remember / toolCalls / 时间），已解决与仍挂起的都还原。

![挂起的人工审批](docs/assets/preview-approval.png)

---

## 有 ReAct 吗

有，在 AgentScope 的 `Agent.reply_stream()` 内部：

```
reasoning（模型调用、产生 tool_calls）
  → acting（Schema 校验 → PermissionEngine → Toolkit 执行）
  → tool result 写回 context
  → 下一轮 reasoning
  → 无 tool_calls / 达到 max_iters → ReplyEndEvent
```

平台只做装配与治理：租户上下文、模型、工具、权限规则、状态读写、事件翻译、审批挂起/恢复、子 Agent 编排、计划模式。完整调用链、事件映射见 [docs/FLOW.md](docs/FLOW.md)。

---

## 功能映射

| 文章里的问题 | 这里的实现 |
|---|---|
| 身份与权限 | 注册/登录/邀请码 + 三角色 RBAC + Cookie/CSRF + 登录锁定 |
| 多模型接入 | 平台级注册表（多个 + 默认 + 启用/停用）+ **按租户分配** + 租户绑定 + 客户端缓存与热失效 |
| 凭据加密 | 模型 Key 与 MCP 认证头 Fernet 加密入库，接口只回掩码，旧明文启动时自动迁移 |
| 分布式会话锁 | Redis `SET NX PX` + Lua 校验释放，无 Redis 退进程内 |
| 用量与配额 | 逐轮明细 + 按日聚合 + 模型单价计价 + 月度 token/费用配额拦截 |
| 审批通知 | Webhook + SMTP，按租户覆盖地址，失败只记审计不影响审批 |
| 结构化日志 | JSON 日志 + `request_id` 贯穿 + 响应头回写 |
| 三层记忆 | 会话上下文 + `MEMORY.md` 自主长期记忆 + `plat_facts` 事实流水账与 `memory_search` |
| 团队流水线 | `team_run` 按角色顺序接力（researcher → writer → reviewer） |
| 向量检索 | 向量模型注册表 + pgvector（SQLite 退 Python 余弦）+ 知识库分块入库 + 混合检索工具 |
| 平台管理 | 平台管理员管理组织、账号、模型、技能后端、全局审计 |
| 多租户隔离 | `TenantContext` 派生工作区、KV、快照槽、技能目录；业务查询按租户快照 |
| 权限三态 | AgentScope `PermissionEngine`（deny → ask → 工具安全检查 → allow → 模式兜底） |
| 人工审批 | `RequireUserConfirmEvent` 挂起 → 审批落库 → 从暂停点恢复 |
| 规则自学习 | 审批时把 `suggested_rules` 转成 allow 规则 |
| 子 Agent 编排 | 规格文件 + spawn/send/status + 后台结果反向推送 |
| Plan Mode | 只读强制 + 计划落库落盘 + 结构化步骤 |
| 技能仓库 | Postgres / Git / ConfigMap 三种后端 + 磁盘物化 |
| 长会话上下文 | `ContextConfig` 结构化压缩、工具结果落盘、压缩失败截断 |
| 状态持久化 | `AgentState` 整包序列化到 Redis，按 `org:user:agent:session` 寻址 |
| 无状态扩展 | 每轮从状态存储重建 Agent；工作区/技能/模型配置在共享存储 |
| 沙箱 | 默认 `LocalWorkspace`（路径 jail）；`WORKSPACE_BACKEND=docker` 切 `DockerWorkspace` |
| MCP | 自带两个服务端 + 注册表 + 探测 + 工具清单 |
| 事件流 | AgentScope 类型化事件 → SSE |
| 审计/限流 | `plat_audit`（含 auth/admin/plan/subagent 事件）+ 按 org 固定窗口 |

---

![用量与配额](docs/assets/preview-usage.png)

## 安全与运维

- **凭据加密**：`ENCRYPTION_KEY`（Fernet）或 `SECRET_KEY` 派生密钥，都没有时自动生成 `config/secret.key`（600）。历史明文在启动时迁移成 `enc:v1:` 密文；接口只回掩码。
- **会话锁**：多副本用 Redis 锁，健康检查 `backends.sessionLock` 会显示 `redis` / `memory`。
- **用量与配额**：`plat_usage` 逐轮明细 + `plat_usage_daily` 聚合；模型可配每百万 token 单价；租户可设月度 token / 费用上限，超限直接拒绝并返回 `quota_exceeded`。
- **审批通知**：`NOTIFY_ENABLED=true` 后挂起审批会推 webhook（支持租户级覆盖）和/或 SMTP 邮件；失败写 `notify.failed` 审计。
- **结构化日志**：默认 JSON（`LOG_FORMAT=text` 切人读），每行带 `request_id` 与 `org/user/session`，响应头回写 `X-Request-Id`。

## 记忆与团队

- **三层记忆**：会话上下文（AgentScope 压缩）+ `workspace/agents/{agent}/MEMORY.md`（`memory_save/read`，超 16KB 淘汰最旧段落）+ `plat_facts` 事实流水账（`memory_search` 关键词召回，跨会话按用户共享）。
- **团队流水线**：规格在 `workspace/teams/*.md`，内置 `research_report`（researcher → writer → reviewer）、`review_board`、`quick_lookup`；`team_run` 顺序执行，每步独立工作区与状态，步骤与耗时落 `plat_team_runs`。

## 向量检索

![向量模型与知识库](docs/assets/preview-knowledge.png)

- 平台管理员配向量模型（`/api/admin/embeddings`，OpenAI 兼容 `/embeddings` 接口）。
- `POST /api/admin/knowledge/reindex?orgId=` 把 `data/knowledge/*.md` 切块入库；PostgreSQL 用 pgvector（HNSW），SQLite 退 Python 余弦。
- Agent 侧工具 `knowledge_search` 做混合检索；没配向量模型时自动降级为关键词并标 `degraded`。
- 判断"要不要向量"的标准见 [docs/VECTOR.md](docs/VECTOR.md)。

## 文档索引

| 文档 | 内容 |
|---|---|
| [docs/PROJECT_INTRO.md](docs/PROJECT_INTRO.md) | 项目介绍（可直接对外，问答式讲清能力与边界） |
| [docs/DEPLOY.md](docs/DEPLOY.md) | 部署总入口：本地 / 宝塔 / Docker |
| [docs/API_CONTRACT.md](docs/API_CONTRACT.md) | 72 个接口与 SSE 事件契约 |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 架构、取舍、与文章逐条对应 |
| [docs/FLOW.md](docs/FLOW.md) | 一次请求的完整路径与 ReAct 位置 |
| [docs/DEMO.md](docs/DEMO.md) | 9 步演示走查与故障对照 |
| [docs/ROADMAP.md](docs/ROADMAP.md) | 未完成功能、优先级与排期 |
| [docs/BLOG_PROJECT.md](docs/BLOG_PROJECT.md) | 博客用项目档案（名称、简介、亮点、截图） |
| [docs/VECTOR.md](docs/VECTOR.md) | 什么时候需要向量 |

## 演示走查

![团队流水线](docs/assets/preview-teams.png)
![长期记忆](docs/assets/preview-memory.png)

完整演示脚本、人工讲解顺序、常见"看起来像坏了"的对照表见 [docs/DEMO.md](docs/DEMO.md)。

```bash
.venv/bin/python scripts/demo_flow.py    # 9 步自动走查，打印每一步证据
```

平台不再内置本地演示模型。请在「模型供应商」中添加真实供应商与 API Key，勾选模型后设为默认供应商并分配给租户。

## 测试与 CI

```bash
.venv/bin/python -m pytest -q            # 后端 104 项
.venv/bin/python scripts/smoke_test.py   # 真实 HTTP 链路 47 项
cd web && npm run build                                          # 控制台（React）构建
export npm_config_cache=$PWD/.npm-cache && npx playwright test   # 控制台 13 项（复用本机 Chrome）
```

`.github/workflows/ci.yml`：后端单测 + Ruff + 前端语法 + Playwright（chromium）。

## 关于向量 / RAG

当前主链路**不需要向量**：工具调用是精确参数，技能靠 `LocalSkillLoader` 把描述列进提示词，知识检索走第三方 MCP。需要语义检索（知识库上千篇、技能上百个、跨会话记忆）时再加，加在哪、怎么降级、成本多少写在 [docs/VECTOR.md](docs/VECTOR.md)。

## 代码地图

```
app/
├── main.py                 入口，lifespan 装配，路由挂载（公开/受保护）
├── platform.py             组合根：DB、Redis、模型配置、仓库、鉴权、运行时
├── config.py               环境变量
├── models_registry.py      大模型注册表：多模型、默认、租户绑定、客户端缓存
├── model_config.py         旧版单模型 YAML（仅用于一次性导入）
├── crypto.py               凭据加密与明文迁移
├── locks.py                Redis 会话锁（退进程内）
├── usage.py                用量记账与配额
├── notify.py               审批通知（webhook / 邮件）
├── logging_setup.py        JSON 日志与 request_id
├── memory.py               三层记忆（MEMORY.md + 事实流水账）
├── teams.py                多角色团队流水线
├── vector.py               向量模型 + 分块入库 + 混合检索
├── tenancy.py              TenantContext（四维寻址）
├── auth/
│   ├── models.py           Account / Principal / Role
│   ├── security.py         scrypt 口令、令牌摘要、弱口令检查
│   ├── service.py          注册、登录、邀请、RBAC、引导管理员
│   └── deps.py             Cookie/CSRF/依赖注入
├── api/
│   ├── routes.py           业务接口（全部要求登录）
│   ├── auth_routes.py      登录/注册/账号/邀请
│   ├── admin_routes.py     平台管理（组织与租户设置）
│   └── sse.py              SSE 封装与心跳
├── runtime/
│   ├── harness.py          轮次驱动、事件翻译、审批挂起/恢复、状态落盘
│   ├── model.py            模型工厂与连通性测试（无兜底）
│   └── workspace.py        LocalWorkspace / DockerWorkspace 池
├── subagents.py            子 Agent 规格、编排工具、前后台执行
├── plans.py                Plan Mode 服务与计划工具
├── skills.py               技能三后端与物化
├── mcp_registry.py         MCP 客户端构造与探测
├── permission/service.py   平台规则 → AgentScope PermissionContext
├── tools/enterprise.py     sql_query（租户快照）、skill_save
├── store/
│   ├── db.py               PostgreSQL / SQLite + 幂等迁移
│   ├── repository.py       租户、账号、令牌、邀请、规则、技能、计划、子 Agent、审计、审批、MCP
│   └── state.py            AgentState 的 Redis / 文件存储
├── governance/rate_limit.py 按 org 限流
└── web/                    白色控制台静态产物（由 web/ 构建）

web/                        控制台源码：React 18 + Vite + TypeScript
├── src/api.ts              接口封装（Cookie + CSRF + SSE）
├── src/state.tsx           账号/租户/会话上下文
├── src/components/         登录、骨架、对话时间线
├── src/panels/             接入/权限/技能/审计/运行/工作区/管理/平台/大模型
└── vite.config.ts          构建到 app/web

legacy-web/                 上一版原生控制台（备份）

mcp_service/
├── server.py               内置业务 MCP（9100）
├── partner.py              示例第三方 MCP（9101）
├── main.py / partner_main.py 两个入口

tests/                      56+ 用例：鉴权、RBAC、权限映射、SQL 越权、HITL、
                            计划模式、子 Agent、技能三后端、状态存储
```

数据表：`plat_usage`、`plat_usage_daily`、`plat_facts`、`plat_team_runs`、`plat_embedding_models`、`plat_chunks`、`plat_tenants`、`plat_users`、`plat_settings`、`plat_tokens`、`plat_invites`、`plat_models`、`plat_permission_rules`、`plat_skills`、`plat_audit`、`plat_approvals`、`plat_sessions`、`plat_plans`、`plat_subagents`、`plat_mcp_servers`、`plat_org_settings`。

---

## 配置要点

完整清单见 [.env.example](.env.example)：

| 变量 | 默认 | 说明 |
|---|---|---|
| `MODEL_CONFIG_PATH` | `config/platform.yaml` | 旧版单模型 YAML，仅在注册表为空时导入一次 |
| `MODEL_API_KEY` | 空 | 首次启动引导密钥（同样只在注册表为空时导入） |
| `AUTH_TOKEN_TTL_SECONDS` | 43200 | 登录有效期 |
| `BOOTSTRAP_ADMIN_EMAIL` | `admin@platform.local` | 平台管理员邮箱 |
| `BOOTSTRAP_ADMIN_PASSWORD` | 空 | 不填则随机生成并写文件 |
| `LOGIN_MAX_FAILURES` / `LOGIN_LOCKOUT_SECONDS` | 5 / 900 | 登录锁定 |
| `SKILL_BACKEND` | `postgres` | `postgres` / `git` / `configmap` |
| `SUBAGENT_TIMEOUT_SECONDS` | 180 | 子 Agent 单次运行上限 |
| `BUILTIN_MCP_URL` / `PARTNER_MCP_URL` | 9100 / 9101 | 自带 MCP 地址 |
| `AGENT_PERMISSION_MODE` | `EXPLORE` | 新租户默认模式 |
| `TENANT_QPS_LIMIT` | 100 | 每租户每分钟请求数 |
| `WORKSPACE_BACKEND` | `local` | `local` / `docker` |

接口契约见 [docs/API_CONTRACT.md](docs/API_CONTRACT.md)，架构与取舍见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

---

## 部署

两套清单都在 `deploy/`：Dockerfile、docker-compose（平台 + PostgreSQL + Redis + 两个 MCP 服务）、K8s 清单（含 MCP Deployment/Service、PVC、Ingress 关 SSE 缓冲），以及 `systemd/` 三个单元文件与 `nginx/` 反代示例。

- 模型配置、工作区、业务库、知识库都放共享卷 `/data`。
- 平台与 MCP 服务都无状态，可加副本；状态在 Redis / PostgreSQL。
- 生产请把 `BOOTSTRAP_ADMIN_PASSWORD`、`MODEL_API_KEY`、`PARTNER_MCP_TOKEN`、`ENCRYPTION_KEY` 换成 Secret，并开启 `AUTH_COOKIE_SECURE=true` + HTTPS。

---

## 边界

- **Docker 沙箱未实测**（本机没有 Docker）：`WORKSPACE_BACKEND=docker` 走 `DockerWorkspace`，代码路径已接好，需要你自己验证。
- 没有本地/离线模型兜底是刻意设计：注册表里没有启用模型，对话就拒绝。
- 凭据已做 Fernet 加密入库；密钥本身仍是文件/环境变量，生产应接 KMS。
- 用量配额按自然月与单日聚合；跨月清零由查询口径完成，没有定时任务。
- 通知是"尽力而为"：通道挂了不会阻塞审批，只在审计里留 `notify.failed`。
- 向量模型没配时检索会降级为关键词并标 `degraded`，不会假装有语义。
- 审批恢复要求工作区共享；多副本要挂共享存储。
- `LocalWorkspace` 是路径 jail，不是强安全边界；不可信代码请用 Docker/K8s/E2B。
- 子 Agent 后台任务在进程内运行；进程重启会丢未完成的运行记录（记录会停在 running，可人工清理）。
- 技能 Git 后端要求本机有 `git`；没有时保存会抛 `SkillBackendError`。
- 限流与登录失败计数在进程内/Redis 固定窗口，不是分布式令牌桶。
- 控制台只做了 Cookie + CSRF，没有 MFA、SSO、审计告警。