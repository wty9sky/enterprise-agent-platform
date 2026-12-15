# 项目介绍：AgentScope 企业级 Agent 平台

一份可以直接发给同事、评审或客户看的项目简介。看代码看 [README](../README.md)，看流程看 [FLOW](FLOW.md)，看部署看 [DEPLOY](DEPLOY.md)。

---

## 1. 这是什么

一个基于 **AgentScope 2.0** 的多租户 Agent 平台。它不是又一个 Agent Demo，而是把企业里真正会卡住的部分补齐：身份与权限、人工审批、上下文与状态、编排、记忆、用量、审计。

- 运行时：AgentScope 的 `Agent`（ReAct 循环）、`PermissionEngine`、`AgentState`、`ContextConfig`、事件流；
- 平台层：注册登录与 RBAC、租户寻址、规则与审批、模型注册表、记忆、团队、用量、通知、日志、审计；
- 形态：FastAPI 后端 + React 18（Vite + TS）白色控制台 + 两个自带 MCP 服务。

一句话：**Agent 运行时交给框架，治理与运营交给平台。**

---

## 2. 解决什么问题

| 企业会问 | 这个项目怎么答 |
|---|---|
| 不同租户的数据怎么隔离？ | 一个 `TenantContext(org, user, agent, session)` 贯穿到底：工作区路径、状态 key、快照槽、技能目录、SQL 过滤快照全从它派生 |
| Agent 调工具谁来批？ | 三层决策：规则表（deny/ask/allow）、模式（EXPLORE/ASK/DONT_ASK/ACCEPT_EDITS）、工具自带安全检查，由 AgentScope 权限引擎执行 |
| 审批要等很久，进程重启怎么办？ | 挂起即落库（`plat_approvals`）+ 状态落 Redis；恢复时喂 `UserConfirmResultEvent`，从暂停点继续，不重跑推理 |
| 长会话上下文怎么不爆？ | 结构化压缩 + 工具结果落盘 + 压缩失败退截断（AgentScope `ContextConfig`） |
| 几个月后模型换了几轮，效果怎么比？ | 用量与审计能回溯每轮的模型、token、工具与决策；评测集在路线图 P2-2 |
| 一个月花多少钱？超了会怎样？ | `plat_usage` 逐轮记账 + 按日聚合 + 模型单价换算；自然月配额超限在推理前拒绝 |
| 一个平台能配几套模型？ | 多模型注册表，管理员配多个、定默认、按租户分配；租户只能在分配给自己的清单里选 |
| 能不能有更复杂的编排？ | `agent_spawn`（派活给一个专家）与 `team_run`（角色接力），子 Agent 独立工作区与状态 |
| 它记得住之前说过什么吗？ | 三层记忆：会话上下文、`MEMORY.md` 自维护事实、`plat_facts` 事实流水账（可检索） |
| 知识库能不能语义检索？ | 可选：pgvector + 向量模型；没配就退回关键词并标"降级"，不假装有语义 |

---

## 3. 能力清单

**身份与权限**
- 注册 / 登录 / 邀请码加入；平台管理员、租户管理员、普通成员三角色
- HttpOnly Cookie + 双提交 CSRF；登录失败锁定；改密吊销其它会话
- 凭据（模型 Key、MCP 认证头）Fernet 加密入库，接口只回掩码

**Agent 运行时**
- ReAct 循环由 AgentScope 驱动；工具：文件/Shell、`sql_query`（租户过滤快照）、`skill_save`、MCP 工具、记忆工具、编排工具、知识库检索
- 三态权限 + 四种模式；危险路径与命令由工具自带检查拦住（bypass-immune）
- 人工审批挂起/恢复 + 规则自学习
- 子 Agent（前台/后台/续聊）与团队流水线（顺序接力）
- Plan Mode：强制只读 + 计划落库落盘 + 结构化步骤

**平台治理**
- 多模型注册表（多个 / 默认 / 启用停用 / 测试连接 / 单价 / 按租户分配）
- 技能仓库三种后端（Postgres / Git / ConfigMap）+ 磁盘物化
- 用量与配额；按租户限流；Redis 分布式会话锁
- 审计（工具、权限、审批、计划、子 Agent、团队、认证、管理动作）+ CSV 导出
- 审批通知（webhook / 邮件）；结构化 JSON 日志 + `request_id`
- 会话导出（Markdown / JSON）

**可观测与运维**
- `/api/health`：数据库、状态存储、限流、会话锁、模型状态
- `/api/metrics`：会话数、待审批、技能数、审计聚合
- 部署：本地脚本 / 宝塔（systemd 或 Python 管理器）/ Docker Compose / K8s 清单

---

## 4. 架构一眼

```
浏览器（控制台）
   │  Cookie 会话 + CSRF，SSE 接收事件
   ▼
FastAPI 接入层  ── 认证 / 租户解析 / 限流 / 会话锁
   │
   ▼
平台运行时（AgentRuntime）
   ├─ AgentState 读写（Redis / 文件）
   ├─ AgentScope Agent（ReAct + 权限引擎 + 压缩）
   ├─ 审批挂起与恢复、事件翻译
   └─ 用量、记忆、审计、通知
   │
   ├─ PostgreSQL：租户/账号/规则/技能/审批/计划/子 Agent/团队/事实/用量/模型
   ├─ Redis：AgentState、会话锁、限流
   └─ MCP：自带业务服务 + 示例第三方服务
```

细节见 [ARCHITECTURE.md](ARCHITECTURE.md) 与 [FLOW.md](FLOW.md)。

---

## 5. 怎么跑起来

```bash
cd enterprise-agent-platform
./scripts/dev.sh        # 平台 + 两个 MCP（首次会自动建 venv、构建控制台）
# http://127.0.0.1:8099
```

控制台是 React 构建产物：改前端后 `cd web && npm run build`。

- 平台管理员：`admin@platform.local`，口令在 `data/bootstrap-credentials.txt`
- 租户管理员：`alice@acme.local` / `Alice@123456`
- 演示前需在「模型供应商」中配置真实 API Key，并将对应供应商设为默认。

三种部署方式见 [DEPLOY.md](DEPLOY.md)；9 步演示走查见 [DEMO.md](DEMO.md)。

---

## 6. 怎么验证它不是"演示 PPT"

| 层 | 命令 | 数量 |
|---|---|---|
| 后端单元/集成 | `pytest -q` | 104 项 |
| 真实 HTTP 冒烟（含 SSE、审批、导出） | `scripts/smoke_test.py` | 47 项 |
| 控制台端到端（React 版） | `npx playwright test` | 13 项 |
| 演示流程 | `scripts/demo_flow.py` | 9 步，21 项断言 |

CI 配置在 `.github/workflows/ci.yml`（后端 + 前端 + Playwright）。

---

## 7. 当前状态与边界

**状态**：`v0.1.0-demo`，功能链路完整可演示，未做商业化与生产加固。

**已知边界**（写清楚，避免误解）：
- 没有本地模型兜底；没有配置默认模型时对话入口直接拒绝。
- Docker 沙箱代码路径已接好，但本机没 Docker，未实测；默认 `LocalWorkspace` 是路径 jail，不是硬隔离。
- 子 Agent 后台任务在进程内，重启会丢未完成记录。
- 限流是固定窗口；会话锁是 Redis 单锁。
- 控制台只有 Cookie + CSRF，没有 MFA / SSO。
- 向量检索是可选能力，没配就降级为关键词。

**没做完的事与排期**：见 [ROADMAP.md](ROADMAP.md)（P0 演示验证 / P1 敢上线 / P2 产品化 / P3 有余力）。

---

## 8. 适合谁看

- 想把 Agent 从 Demo 推进到内部试点的团队：可以直接拿它当骨架；
- 正在选型 Agent 框架的架构师：能看到 AgentScope 的权限、状态、事件流在真实平台里怎么用；
- 需要向业务方解释"Agent 能做什么、不能做什么、出事怎么兜"的人：第 2 节的问答表可以直接用；
- 想复现或二次开发的人：第 5、6 节给了最短路径与验证方式。

---

## 9. 文档地图

| 想知道 | 看 |
|---|---|
| 项目档案、博客素材 | [BLOG_PROJECT.md](BLOG_PROJECT.md) |
| 接口与事件契约 | [API_CONTRACT.md](API_CONTRACT.md) |
| 架构与取舍 | [ARCHITECTURE.md](ARCHITECTURE.md) |
| 一次请求的完整路径 | [FLOW.md](FLOW.md) |
| 部署（本地/宝塔/Docker） | [DEPLOY.md](DEPLOY.md) |
| 演示走查 | [DEMO.md](DEMO.md) |
| 未完成功能与排期 | [ROADMAP.md](ROADMAP.md) |
| 要不要上向量 | [VECTOR.md](VECTOR.md) |