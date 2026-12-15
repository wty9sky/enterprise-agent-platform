# 演示脚本（Demo 走查）

目标：20 分钟内把「多租户 + 权限 + 审批 + 计划 + 编排 + 记忆 + 用量 + 导出」跑一遍，每一步都能看到证据。

## 0. 前置条件

1. 平台已启动：`./scripts/dev.sh`（会一起拉起两个 MCP 服务）。
2. 平台管理员在「模型供应商」里添加一个真实供应商和 API Key，勾选模型、设为默认供应商，并分配给 `acme`、`globex`。
3. 向量检索同理：按实际向量服务配置向量模型，再点「重建索引」。

> 平台不会自带兜底：没有配置默认模型时，对话入口直接拒绝（`model_not_configured`）。

账号：

| 用途 | 账号 | 口令 |
|---|---|---|
| 平台管理员 | `admin@platform.local` | `data/bootstrap-credentials.txt` |
| acme 租户管理员 | `alice@acme.local` | `Alice@123456` |
| acme 普通成员 | `bob@acme.local` | `Bob@123456` |
| globex 租户管理员（ASK 模式） | `carol@globex.local` | `Carol@123456` |
| internal 租户管理员（ACCEPT_EDITS） | `dev@internal.local` | `Dev@123456` |

## 1. 自动跑一遍（推荐先跑）

```bash
.venv/bin/python scripts/demo_flow.py
```

脚本会按顺序验证 8 步，并打印每一步的实际结果：

```
[身份] Alice Chen · org_admin · acme
[模型] DeepSeek 主力（deepseek-chat）
[1/8] 对话 + 租户隔离查询
  PASS  一轮对话完成  (状态 completed)
  PASS  调用了 sql_query  (sql_query)
  PASS  记录了 token 用量  ({"inputTokens": 139, "outputTokens": 131})
...
结果：N 通过 / M 跳过（模型自主决策）/ 0 失败
```

- **PASS**：确定性链路，失败就是真问题。
- **SKIP**：取决于模型是否选择某个工具（比如它没调 `team_run`），不算故障，可去控制台审计页确认模型实际做了什么。

导出的会话会落在 `data/demo-export.md`。

## 2. 人工走查（讲解顺序）

### 2.1 身份与隔离（1 分钟）

1. 用 `alice` 登录：右上角显示 `Alice Chen · org_admin · acme`，tab 有「管理」，没有「大模型 / 平台」。
2. 切到 `bob`：只剩「接入 / 权限 / 技能 / 工作区」，权限页只读，不能加规则。
3. 用平台管理员登录：多出「大模型」「平台」，组织选择器里有 4 个组织；切到别的租户会出「代管视图」提示条。

看什么：同一个界面，不同角色能看到的入口不同；后端是 403 兜底，不是前端藏按钮。

### 2.2 对话 + 工具 + 数据权限（2 分钟）

1. 用 `alice` 新建会话，问「帮我查一下最近的订单」。
2. 时间线里出现工具卡 `sql_query`，结果是 acme 的订单（`SO-24…`），看不到 globex 的 `GO-31…`。
3. 底部状态条：耗时、token、上下文占用。

讲解点：`sql_query` 在每次查询时把业务库复制成只含当前租户的内存快照，模型写错 SQL 也越不过租户。

### 2.3 审批与规则学习（3 分钟，重点）

1. 用 `carol`（globex，ASK 模式）在会话里说「帮我写一个报告到工作区」。
2. 出现琥珀色审批卡：工具、目标路径、建议规则、有效期。
3. 勾「记住这条规则」→「允许执行」：工具立刻执行，卡片变成「已处理」，会话状态回到 idle。
4. 再说一次同样的话：这次不再弹审批（规则生效）。
5. 切到「权限」tab：规则表里多了一条 `learned` 来源的 allow 规则。

讲解点：挂起时状态落 Redis，进程重启/换副本也能从暂停点恢复，不重跑推理。

### 2.4 Plan Mode（2 分钟）

1. 用 `alice` 开一个会话，打开「计划模式」开关（标题旁）。
2. 说「先规划一下：核对最近 30 天订单与退款」。
3. 时间线顶部出现计划卡：标题、状态、正文、可勾选步骤。
4. 试着让它写文件：会被权限引擎拒绝（计划模式强制只读）。

讲解点：计划同时落 `plat_plans` 与 `workspace/plans/{id}.md`，关掉开关后仍可查。

### 2.5 子 Agent 与团队（3 分钟）

1. 说「把最近订单的调研委派给子 Agent」：出现 `agent_spawn` 工具卡，时间线顶部「子 Agent 记录」加一。
2. 说「用 research_report 团队做一次订单调研并成稿」：出现 `team_run`，步骤按 researcher → writer → reviewer 展示。
3. 展开「TEAMS 团队流水线」：每一步的状态、耗时、输出。

讲解点：子 Agent 有独立工作区与独立状态；团队是固定角色的接力，上游输出作为下游输入。

### 2.6 记忆（1 分钟）

1. 「工作区」tab →「长期记忆 / MEMORY.md」：能看到 Agent 自己攒下来的事实。
2. 用 `alice` 编辑一段「退款超过 5000 要财务复核」，保存后再回读。
3. 回到对话里问「以前我们约定退款怎么处理」，模型可以 `memory_search` 找到事实流水账。

讲解点：三层记忆——会话上下文、MEMORY.md、`plat_facts` 流水账。

### 2.7 用量与配额（1 分钟）

1. 「管理」tab →「用量与配额」：本月请求数、token、费用、配额使用率、近 30 天柱状图、最近调用。
2. 给 acme 设一个月度 token 配额（比如 100），再发一条消息：会返回 `quota_exceeded`，不进模型。
3. 把配额改回 0（不限）。

### 2.8 审计与导出（1 分钟）

1. 「审计」tab：筛选「权限 / 审批」，能看到 `permission.ask`、`approval.allow`、`tool.result`。
2. 审计页「导出 CSV」。
3. 会话标题旁「导出」→ Markdown：拿到一份完整会话（消息、工具调用、审批、计划、团队）。

### 2.9 平台视角（1 分钟）

1. 平台管理员 →「平台」：组织数、账号数、模型数、后端类型。
2. 「大模型」：多模型、分配、单价、设为默认、测试连接。
3. 「平台」→ 向量模型 + 知识库：新增向量模型 → 重建索引 → 检索试跑（未配置时是关键词模式，会标「降级」）。

## 3. 常见"看起来像坏了"的情况

| 现象 | 其实是什么 | 怎么办 |
|---|---|---|
| 输入框是灰的，placeholder 提到模型 | 没有可用模型 / 没分配给该租户 | 大模型里新增并分配 |
| 发消息立刻返回 `model_not_configured` | 同上 | 同上 |
| `quota_exceeded` | 本月配额用尽 | 管理 → 用量与配额改为 0 |
| 写文件被拒绝 | 租户是 EXPLORE（只读）模式 | 权限 tab 切到 ASK / ACCEPT_EDITS |
| 对话没有弹审批 | 之前「记住规则」了 | 权限 tab 删掉那条 learned 规则 |
| 团队/子 Agent 步骤没出现 | 模型没选择那个工具 | 审计页确认，或换个说法再试 |
| MCP 卡片 `error` | MCP 服务没起 | `curl :9100/healthz`；`./scripts/dev.sh` 会一起起 |
| 知识库检索标「降级」 | 没配向量模型 | 平台 → 向量模型里新增，再重建索引 |

## 4. 演示前 30 秒自检

```bash
curl -s localhost:8099/api/health | python3 -m json.tool | head -20
curl -s localhost:9100/healthz
curl -s localhost:9101/healthz
.venv/bin/python scripts/demo_flow.py | tail -5
```

四个都正常，就可以开始讲了。