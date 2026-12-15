# 项目记录：AgentScope 企业级 Agent 平台

用于博客发布的项目档案：名称、简介、亮点、技术栈、可验证的数字、截图与边界。

---

## 一、名称

| 用途 | 建议 |
|---|---|
| 中文全名 | **AgentScope 企业级 Agent 平台** |
| 英文名 / 仓库名 | `enterprise-agent-platform` |
| 代号 | **AEP** |
| 博客标题 | 《用 AgentScope 2.0 搭一个能交付的企业级 Agent 平台：权限、审批、编排、记忆与用量》 |
| 备选标题 | 《不止是 ReAct：把 Agent 做成可运营的企业服务》 / 《从 Demo 到可演示：AgentScope 企业级平台落地记》 |

备选中文名（如果想要更短的产品感）：**智枢** / **枢机** / **AgentHub**。仓库名建议保持英文。

---

## 二、简介

### 一句话

基于 AgentScope 2.0 构建的多租户 Agent 平台：把身份、权限、人工审批、上下文、状态、编排、记忆、用量与审计收敛到同一套可运行的工程体系里。

### 50 字（列表页 / 卡片）

> 基于 AgentScope 2.0 的多租户 Agent 平台：RBAC、三态权限、人工审批、子 Agent 与团队编排、三层记忆、用量配额、可导出审计。

### 200 字（摘要）

> 大多数 Agent 项目停在"能跑 Demo"。这个项目把生产环境真正会卡住的部分补齐：注册登录与三角色 RBAC、工具调用的三态权限（允许/拒绝/审批）、挂起后可从暂停点恢复的人工审批、子 Agent 与多角色团队流水线、Plan Mode、三层记忆（上下文 / MEMORY.md / 事实流水账）、模型注册表与按租户分配、token 用量记账与月度配额、pgvector 知识库检索、结构化日志与审计导出。运行时完全交给 AgentScope 的 ReAct 循环与权限引擎，平台只做装配与治理，并用 104 个后端单测、47 项真实 HTTP 冒烟和 13 个 Playwright 用例守住。

### 500 字（正文开头）

> Agent 落地最难的从来不是"让它跑起来"，而是"让它安全、可控、可解释地长期跑"。一个能跑通的 ReAct 循环，放到企业里立刻会遇到四个问题：不同租户的数据怎么隔离？Agent 调工具谁来批？长会话上下文怎么不爆？进程重启或滚动发布时，在途会话怎么办？
>
> AgentScope 2.0 把这些问题做进了框架：`PermissionEngine` 负责三态决策与模式策略，`AgentState` 负责整包序列化，`ContextConfig` 负责结构化压缩与工具结果落盘，`RequireUserConfirmEvent` / `UserConfirmResultEvent` 负责把审批变成可恢复的暂停点。这个项目做的事，是把这些能力装配成一个真正的平台：登录与 RBAC、租户寻址、规则存储、状态外置、事件流、审批记录、审计、用量、通知，全部落在 PostgreSQL 与 Redis 上，进程本身无状态。
>
> 项目里也有取舍：没有本地模型兜底，没有配置就拒绝对话；权限严格按 AgentScope 的真实语义跑（`EXPLORE` 会拒绝一切非只读工具，且不受 allow 规则影响）；审批恢复要求工作区共享。这些"不假装"的地方，反而让它更像一个可以交付的系统。

---

## 三、标签

`AgentScope` `ReAct` `多租户` `Agent 平台` `RBAC` `HITL` `人工审批` `权限引擎` `子 Agent` `Plan Mode` `MCP` `pgvector` `FastAPI` `PostgreSQL` `Redis` `企业级` `可观测`

---

## 四、可验证的规模（写进博客的数字）

| 指标 | 数值 |
|---|---|
| 后端 Python | 53 个文件，约 10.1k 行（不含测试与脚本） |
| 控制台 | React 18 + Vite + TypeScript，`web/src` 约 9.8k 行（TS/TSX + CSS），构建产物 400KB |
| HTTP 接口 | 72 个（含公开与受保护） |
| 数据表 | 22 张（租户、账号、令牌、规则、技能、审批、计划、子 Agent、团队、记忆、用量、模型、向量、审计…） |
| 后端测试 | 104 项（pytest） |
| HTTP 冒烟 | 47 项（真实 Cookie 会话 + SSE） |
| 端到端 | 13 项（Playwright，`channel=chrome`，约 13 秒） |
| 运行时 | AgentScope 2.0.12 / FastAPI 0.165 / Pydantic 2.14 / Python 3.11 |
| 前端 | React 18 / Vite 5 / TypeScript 5（无 UI 组件库，复用自研 CSS token） |
| 自带服务 | 2 个 MCP 服务端 |

---

## 五、一句话亮点（放简介 / 卡片用）

- **权限内置**：工具调用的允许、拒绝、待审批由 AgentScope 权限引擎裁决，平台只编译规则。
- **审批可恢复**：挂起即落库，换进程/换副本都能从暂停点继续，不重跑推理。
- **多模型可分配**：一个平台多套模型，管理员按租户发放，租户只能在自己那份里选。
- **两种编排**：`agent_spawn` 派活给专家，`team_run` 让角色接力，各有独立工作区与状态。
- **三层记忆**：上下文压缩、`MEMORY.md` 长期事实、事实流水账可检索，各管一段。
- **用量可核算**：逐轮 token 与金额、自然月配额、超限在推理前拦住。
- **检索有降级**：pgvector 优先，没配向量模型就退回关键词并标明降级，不假装有语义。
- **工程化配套**：凭据加密、分布式会话锁、结构化日志、审批通知、审计与会话导出。

---

## 六、亮点详解（博客段落，每条 150–250 字）

> 写作用法：每节 150–250 字，先讲"问题"，再讲"做法"，最后一句给"证据"（文件或测试名）。
> 代码块是占位，发布时贴 5–15 行关键实现即可，不要整段搬运。

### 6.1 权限不是外挂，而是引擎内生的

企业最怕的不是 Agent 说错话，而是它悄悄执行了一条 `rm -rf`。常见做法是在工具外层套一层 if-else，但一旦和框架自己的语义冲突，就会出现"配了 allow 规则为什么还是被拒"这类问题。这里的做法是把决策权完整交回 AgentScope 的 `PermissionEngine`：规则表存在 PostgreSQL，平台只把它编译成 `PermissionContext`，决策顺序（deny → ask → 只读快通道 → 工具自身检查 → allow → 模式兜底）由框架执行。连"EXPLORE 模式会拒绝一切非只读工具、且不受 allow 规则影响"这种反直觉行为也照做——然后通过"把计划与编排工具声明为只读"的方式，让它们在只读模式下依然可用。

```python
# app/permission/service.py（节选）
context = PermissionContext(
    mode=to_agentscope_mode(mode_name),
    working_directories={str(workspace): AdditionalWorkingDirectory(path=str(workspace), source="tenant")},
)
for rule in rows:
    context.allow_rules.setdefault(rule.tool_name, []).append(...)
```

证据：`app/permission/service.py`、`tests/test_permission.py`。

### 6.2 审批是"可恢复的暂停点"，不是内存里等

Demo 里的审批往往是"协程挂起等用户点一下"，进程一重启就没了。企业场景里，审批可能要等几十分钟，期间会滚动发布、会扩缩容。所以挂起时只序列化三样东西：`reply_id`、处于 `ASKING` 的工具调用、审批记录（含建议规则与过期时间）。进程可以退出，状态在 Redis 里。恢复时把 `UserConfirmResultEvent` 喂回 `reply_stream`，AgentScope 校验工具调用仍在等待，然后从暂停点继续执行，不重新推理。用户勾"记住规则"时，把引擎给出的 `suggested_rules` 转成 allow 规则入库，下一次同类操作自动放行。

```python
# app/runtime/harness.py（节选）
event = UserConfirmResultEvent(reply_id=approval["replyId"], confirm_results=confirm_results)
async for item in agent.reply_stream(event):
    ...
```

证据：`app/runtime/harness.py` 的 `_park` / `stream_resume`；`tests/test_harness_flow.py` 里"审批后规则生效、下一轮不再弹"的用例。

### 6.3 多模型：平台级资源，按租户发放

一个平台只绑一个模型，很快就会遇到"这个租户想用便宜的、那个租户要私有化部署"。这里把模型做成注册表：管理员可以配多个、指定默认、测试连接、设单价，再**按租户分配**。租户只能看到分配给自己的清单，绑定也必须在清单内（否则 400）。解析顺序是"租户绑定 → 该租户可用列表第一个 → 没有"；没有就拒绝对话，不做兜底。客户端按 `(id, updated_at)` 缓存，改配置下一轮自动失效。

```python
# app/models_registry.py（节选）
eligible = await self.models.eligible_for_org(org_id)   # 已分配且启用
if not eligible: return None                            # 没有就拒绝对话
bound = (await self.org_settings.get(org_id)).get("modelId")
return next((m for m in eligible if m["id"] == bound), eligible[0])
```

证据：`app/models_registry.py`、`plat_model_assignments` 表、`tests/test_models_registry.py`。

### 6.4 三层记忆：短期压缩、中期自维护、长期可检索

把所有历史塞进 prompt 是最省事也最快爆掉的做法。这里分三层：第一层是 AgentScope 的会话上下文与结构化压缩（保留目标/状态/发现/下一步）；第二层是工作区里的 `MEMORY.md`，由 Agent 通过 `memory_save` 自己维护，超过 16KB 淘汰最旧段落，每轮摘 2KB 注入系统提示；第三层是 `plat_facts` 事实流水账，每轮写一条（用户说了什么、回答了什么、用了哪些工具），由 `memory_search` 按关键词跨会话召回。三层各管一段，谁也不越界。

```python
# app/memory.py（节选）
def prompt_section(self, ctx):
    text = self.read_memory(ctx)
    return f"\n\n<memory>\n{text[-2000:]}\n</memory>" if text else ""
```

证据：`app/memory.py`、`tests/test_memory.py`。

### 6.5 两种编排：派活给专家，还是让角色接力

"把一件事交给一个专家"和"一个任务按角色流水"是两种不同编排需求。前者是 `agent_spawn`：可以前台同步等结果，也可以后台异步跑，完成时写库、下一轮通过系统提醒回推，不轮询。后者是 `team_run`：按 `researcher → writer → reviewer` 顺序执行，上游输出即下游输入，每一步都有独立工作区与独立状态。两者共用同一套隔离能力，关键约束是：子 Agent 不能继承父级的写权限——只读规格强制 EXPLORE，可写规格降级 DONT_ASK，写操作只能落在自己的工作区。

```python
# app/teams.py（节选）
for index, role in enumerate(spec.roles, start=1):
    step_task = self._compose(task, material, role, index, len(spec.roles))
    result = await self.subagents._execute(ctx, role_spec, f"{run_id}-{index}", step_task, "team")
    material = result.text
```

证据：`app/subagents.py`、`app/teams.py`、`tests/test_subagents.py`、`tests/test_teams.py`。

### 6.6 用量与配额：先算清楚，再谈商业化

企业采购第一句往往不是"模型多强"，而是"一个月花多少钱、超了会怎样"。这里把用量做成两层记录：`plat_usage` 逐轮明细（谁、哪个会话、哪个模型、多少 token、多少钱），`plat_usage_daily` 按天聚合。模型可以配每百万 token 单价，金额自动换算。租户可以设自然月 token/费用上限，超限在**推理之前**直接拒绝，返回 `quota_exceeded` 与已用/额度，而不是等模型跑完再说。

```python
# app/usage.py（节选）
cost = input_tokens / 1_000_000 * price_in + output_tokens / 1_000_000 * price_out
...
return {"allowed": kind is None, "reason": kind, "usedTokens": used_tokens, "quota": {...}}
```

证据：`app/usage.py`、`tests/test_usage.py`。

### 6.7 向量检索：要有，但不能假装有

知识库一多，关键词检索就不够用；但向量化会引入新的失败模式（没配模型、索引陈旧、维度不匹配）。这里的取舍是：PostgreSQL 用 pgvector（HNSW）排序，SQLite 退 Python 余弦；没配向量模型、或向量检索没结果时，自动退回关键词并标 `degraded=true`。宁可告诉用户"这是关键词结果"，也不给一个看起来有语义、实际是空的答案。

```python
# app/vector.py（节选）
hits = await self._pgvector_search(org_id, vector, limit)
if hits: return {"hits": hits, "degraded": False, "mode": "vector"}
...
return {"hits": keyword_hits, "degraded": True, "mode": "keyword", "reason": "向量索引为空"}
```

证据：`app/vector.py`、`docs/VECTOR.md`、`tests/test_vector.py`。

### 6.8 那些"不算功能"但少一个就上不了线的部分

凭据 Fernet 加密入库（含历史明文自动迁移，接口只回掩码）；会话锁从进程内升级到 Redis `SET NX PX` + Lua 校验删除；日志默认 JSON 一行一条，带 `request_id` 与 `org/user/session`，响应头回写 `X-Request-Id`；审批挂起时按租户配置发 webhook 与邮件，失败只记审计、不阻塞审批；审计可以导 CSV，会话可以导 Markdown/JSON。这些都不是"亮点功能"，但缺任何一项，评审时都会被追问"这怎么上线"。

```python
# app/crypto.py（节选）
def encrypt(plain: str) -> str:
    return _PREFIX + _box().encrypt(plain.encode()).decode()
```

证据：`app/crypto.py`、`app/locks.py`、`app/logging_setup.py`、`app/notify.py`。

---

## 七、仓库结构（写进博客的代码地图）

```
app/                 FastAPI 后端
├── auth/            登录、令牌、RBAC、邀请
├── api/             路由 / SSE / 请求模型
├── runtime/         轮次驱动、事件翻译、模型工厂、工作区
├── permission/      规则 → PermissionContext
├── store/           数据库、仓库、状态存储
├── crypto / locks / usage / notify / memory / teams / vector / logging_setup
└── web/             白色系控制台（原生 HTML/CSS/JS）
mcp_service/         自带业务 MCP + 示例第三方 MCP
deploy/              Dockerfile、compose、K8s、systemd、nginx
e2e/                 Playwright 用例
docs/                架构、流程、API 契约、部署、演示、向量、路线图
tests/               104 项后端测试
```

---

## 八、截图清单（发布时按顺序放）

| 文件 | 场景 |
|---|---|
| `docs/assets/preview-login.png` | 登录页（注册 / 邀请码加入） |
| `docs/assets/preview-chat.png` | 控制台：计划卡、时间线、接入 |
| `docs/assets/preview-approval.png` | 挂起的人工审批 |
| `docs/assets/preview-models.png` | 大模型：多模型 + 租户分配 |
| `docs/assets/preview-teams.png` | 团队流水线步骤 |
| `docs/assets/preview-memory.png` | MEMORY.md 长期记忆 |
| `docs/assets/preview-usage.png` | 用量与配额 |
| `docs/assets/preview-knowledge.png` | 向量模型 + 知识库检索 |
| `docs/assets/preview-admin.png` | 平台管理总览 |
| `docs/assets/preview-mcp.png` | MCP 服务与工具清单 |

---

## 九、快速验证（读者想复现时）

```bash
git clone <repo> && cd enterprise-agent-platform
./scripts/dev.sh                      # 平台 + 两个 MCP
# 打开 http://127.0.0.1:8099
# 平台管理员：admin@platform.local，口令在 data/bootstrap-credentials.txt
# 租户：alice@acme.local / Alice@123456
.venv/bin/python scripts/demo_flow.py # 9 步自动走查
```

---

## 十、边界与诚实声明（建议保留在文章里）

- 没有本地模型兜底是刻意设计；没有配置默认模型时对话入口直接拒绝。
- Docker 沙箱代码路径已接好，但本机没有 Docker，未实测。
- 子 Agent 后台任务在进程内，重启会丢未完成记录。
- 限流是 Redis 固定窗口，不是分布式令牌桶。
- 控制台只有 Cookie + 双提交 CSRF，没有 MFA / SSO。
- 向量检索是可选能力，默认走关键词。

---

## 十一、博客大纲建议

1. 引子：Demo 与生产之间隔着什么
2. AgentScope 2.0 给我的三样东西（权限引擎 / AgentState / 事件流）
3. 租户寻址：一个 `TenantContext` 贯穿到底
4. 权限与审批：三态决策与可恢复的暂停点
5. 编排：子 Agent、团队流水线与 Plan Mode
6. 记忆与上下文：三层各管一段
7. 模型、用量与配额：多模型与按租户分配
8. 检索：什么时候需要向量，什么时候不需要
9. 工程化：加密、锁、日志、通知、导出
10. 测试与演示：104 + 47 + 13 是怎么守住的
11. 没做完的事与排期（链接路线图）
12. 结语：企业级的"级"在工程，不在模型