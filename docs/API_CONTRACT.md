# Console API 契约

Base URL `http://127.0.0.1:8099`，前缀 `/api`。除公开接口外全部要求登录：
HttpOnly Cookie `ap_session` + 写操作头 `X-CSRF-Token`（值与可读 Cookie `ap_csrf` 相同）。

未登录：`401 {"detail":"未登录"}`；无权限：`403`；CSRF 失败：`403 {"detail":"CSRF 校验失败…"}`。

## 公开接口

`GET /api/health`
```json
{"status":"ok","agentscopeVersion":"2.0.12",
 "backends":{"database":"postgres","state":"redis","rateLimiter":"redis","sessionLock":"redis","workspace":"local"},
 "checks":{"database":true,"stateStore":true},
 "model":{"configured":false,"provider":null,"name":null,"model":null,"total":0,"offline":false},
 "limits":{"tenantRequestsPerMinute":100,"maxContextTokens":80000,"compactionThreshold":60000,
           "toolResultEvictionChars":80000,"maxSteps":8}}
```

`GET /api/auth/session` → 同时下发 `ap_csrf` Cookie
```json
{"authenticated":false,"csrfToken":"...","authEnabled":true}
{"authenticated":true,"csrfToken":"...","authEnabled":true,
 "account":{"orgId":"acme","userId":"alice","name":"Alice Chen","role":"org_admin",
            "email":"alice@acme.local","status":"active","mustChangePassword":false,
            "lastLoginAt":"...","createdAt":"...","tokenId":"...","expiresAt":"...",
            "isPlatformAdmin":false}}
```

`POST /api/auth/login` `{"email","password"}` → 同上（含 account），并轮换 CSRF Cookie。
`POST /api/auth/register` `{"orgName","slug","email","password","displayName"}`
`POST /api/auth/join` `{"code","email","password","displayName"}`

## 账号

`POST /api/auth/logout` → `{"ok":true}`
`GET /api/auth/me` → account
`POST /api/auth/password` `{"oldPassword","newPassword"}` → `{"ok":true,"note":"..."}`

`GET /api/auth/accounts?orgId=` → 管理员；平台管理员不传 orgId 时返回全平台账号。
`POST /api/auth/accounts` `{"orgId?","email","name","role","password?"}` → `{"account":{...},"initialPassword":"..."}`
`PATCH /api/auth/accounts/{userId}?orgId=` `{"role"?,"status"?}` → account

`GET /api/auth/invites?orgId=` → `[{"code","orgId","role","createdBy","createdAt","expiresAt","usedAt","usedBy"}]`
`POST /api/auth/invites` `{"orgId?","role","ttlHours"}` → `{"code","orgId","role","expiresAt"}`

## 平台管理（仅 platform_admin）

`GET /api/admin/overview`
```json
{"authEnabled":true,"model":{"configured":false,"provider":null,"name":null},
 "orgs":3,"accounts":4,"admins":3,"disabledAccounts":0,
 "backends":{"database":"postgres","state":"redis","rateLimiter":"redis","skillBackend":"postgres"},
 "planModeDefault":false}
```
`GET /api/admin/orgs` → `[{"orgId","name","slug","status","plan","mode","createdAt","users":[...],"settings":{...}}]`
`POST /api/admin/orgs` `{"orgId","name","mode","adminEmail?","adminName?"}` → `{"org":{...},"admin":{"account":{...},"initialPassword":"..."}|null}`
`PATCH /api/admin/orgs/{orgId}` `{"name"?,"status"?,"mode"?}` → org
`GET /api/admin/org-settings?orgId=` → `{"orgId","planModeDefault","subagentEnabled","skillBackend","modelId"}`
`PUT /api/admin/org-settings` `{"orgId","planModeDefault"?,"subagentEnabled"?,"skillBackend"?,"modelId"?,"clearModel"?}`（skillBackend 仅平台管理员）

## 大模型（多模型，仅平台管理员可写）

模型是平台级资源，一个平台可配置多个；`isDefault` 指定默认模型，租户可在自己的
租户设置里绑定其中一个（`plat_org_settings.model_id`）。解析顺序：租户绑定 → 平台默认 → 无。

`GET /api/admin/models`（平台管理员）
```json
[{"id":"m-5c4a0c6f07","name":"DeepSeek 主力","provider":"deepseek","model":"deepseek-chat",
  "baseUrl":"https://api.deepseek.com","timeoutSeconds":90,"maxRetries":2,
  "enabled":true,"isDefault":true,"note":"","hasApiKey":true,"apiKeyMasked":"sk-t…7890",
  "createdBy":"admin@platform.local","createdAt":"...","updatedAt":"..."}]
```

`POST /api/admin/models`
```json
{"name":"DeepSeek 主力","provider":"deepseek","model":"deepseek-chat",
 "baseUrl":"https://api.deepseek.com","apiKey":"sk-...","timeoutSeconds":90,
 "maxRetries":2,"note":"","makeDefault":true,
 "priceInputPerMtok":2,"priceOutputPerMtok":8}
```
`priceInputPerMtok` / `priceOutputPerMtok` 是每百万 token 单价（元），用于用量计价；0 表示不计算金额。
`provider` = `deepseek` / `openai` / `openai_compatible`。首次必须提供 apiKey；名称唯一。

`PUT /api/admin/models/{id}` body 同上（`apiKey` 留空表示沿用原密钥）
`DELETE /api/admin/models/{id}` → `{"deleted":true}`（绑定了该模型的租户自动回落默认）
`POST /api/admin/models/{id}/test` → `{"ok":true,"reply":"OK","elapsedSeconds":1.2}` 或 `{"ok":false,"error":"..."}`
`POST /api/admin/models/{id}/default` → 该模型记录（同时强制 enabled=true）

**分配（新增）**：只有分配给租户的模型，租户才看得到、用得上。

`PUT /api/admin/models/{id}/assignments`（平台管理员）
```json
{"assignAll": false, "orgIds": ["acme", "globex"]}
```
→ `{"modelId":"m-...","assignedOrgs":["acme","globex"],"assignedAll":false}`
`assignAll=true` 等价于写入 `org_id="*"`（全平台可用）。分配的租户失去分配后，其绑定自动失效。

`GET /api/admin/models` 每项新增 `assignedOrgs` / `assignedAll` / `assignedCount`。

`GET /api/models/catalog?orgId=`（租户管理员）→ **只返回分配给该组织且启用的模型**
```json
[{"id","name","provider","model","isDefault"}]
```
`GET /api/models/current?orgId=` → `{"orgId","configured","total","model":{...},"boundModelId","available":[...],"managedBy"}`

租户绑定：`PUT /api/admin/org-settings` `{"orgId":"acme","modelId":"m-..."}`（必须是已分配给该组织的模型，否则 400），
或 `{"clearModel":true}` 回落到该组织可用列表里的第一个（默认模型优先）。

没有可用模型时对话/审批接口返回：
`{"type":"error","kind":"model_not_configured","message":"模型未配置，无法发起对话。..."}`

## 用量与配额

`GET /api/admin/usage?orgId=&days=30`（该组织管理员）
```json
{"orgId":"acme",
 "month":{"month":"2026-11","requests":12,"inputTokens":84562,"outputTokens":3120,"cost":0.0123,
          "byModel":[{"modelId":"m-1","modelName":"deepseek-chat","requests":12,"inputTokens":84562,"outputTokens":3120,"cost":0.0123}]},
 "daily":[{"day":"2026-11-25","requests":3,"inputTokens":12000,"outputTokens":800,"cost":0.003}],
 "recent":[{"id":"...","ts":"...","userId":"alice","sessionId":"s-1","modelId":"m-1","modelName":"deepseek-chat","inputTokens":1234,"outputTokens":56,"cost":0.0004}],
 "quota":{"monthlyTokenQuota":0,"monthlyCostQuota":0,"usedTokens":87682,"usedCost":0.0123,
          "tokenRemaining":null,"costRemaining":null,"exceeded":null}}
```
`exceeded` = `null | "token" | "cost"`；配额 0 表示不限。

配额与通知配置走租户设置：
`PUT /api/admin/org-settings` `{"orgId":"acme","monthlyTokenQuota":2000000,"monthlyCostQuota":50,"notifyWebhook":"https://..."}`
`GET /api/admin/org-settings?orgId=` 会一并返回这三个字段。

配额用尽时对话接口返回：
`{"type":"error","kind":"quota_exceeded","message":"租户月度配额已用尽…","quota":{...}}`

## 向量模型与知识库

`GET /api/admin/embeddings`（平台管理员）
```json
[{"id":"e-...","name":"bge-m3","provider":"openai_compatible","model":"bge-m3",
  "baseUrl":"http://127.0.0.1:8000/v1","dim":1024,"enabled":true,"isDefault":true,
  "hasApiKey":true,"apiKeyMasked":"sk-b…0001","createdAt":"...","updatedAt":"..."}]
```
`POST /api/admin/embeddings` `{"name","provider","model","baseUrl","apiKey","dim","isDefault"}`
`DELETE /api/admin/embeddings/{id}`

`POST /api/admin/knowledge/reindex?orgId=`（组织管理员）→
`{"orgId","documents":3,"chunks":12,"embedded":12,"degraded":false,"reason":""}`
（没配向量模型时 `degraded=true`，只切块不向量化）

`GET /api/admin/knowledge/search?orgId=&q=&limit=5` →
`{"hits":[{"source":"refund.md","docId":"...","chunkNo":0,"content":"...","score":0.83}],
  "degraded":false,"mode":"vector|keyword"}`
`GET /api/admin/knowledge/stats?orgId=` → `{"chunks","documents","embeddingModels":[...],"configured","backend"}`

Agent 侧对应工具：`knowledge_search`（只读，混合检索）。

## 租户与会话

`GET /api/tenants` → 平台管理员看全部，其他只看自己组织。

`GET /api/sessions?orgId=&userId=` → `[{"sessionId","title","status","preview","planMode","planId","createdAt","updatedAt"}]`
`POST /api/sessions` `{"orgId","userId","agentId?","sessionId?","title?"}` → session（成员只能给自己建）
`DELETE /api/sessions?orgId=&userId=&sessionId=`
`GET /api/sessions/messages?orgId=&userId=&sessionId=`
```json
[{"replyId":"...","role":"user","name":"alice","createdAt":"...","text":"...","toolCalls":[],"toolResults":[]},
 {"replyId":"...","role":"assistant","text":"...",
  "toolCalls":[{"id":"call_x","name":"sql_query","input":"{\"sql\":\"...\"}","state":"allowed"}],
  "toolResults":[{"id":"call_x","name":"sql_query","state":"success","output":"..."}],
  "approvals":[{"id":"...","status":"decided","decision":"allow","remember":true,"decidedAt":"...",
                "expiresAt":"...","mode":"ASK",
                "toolCalls":[{"id":"call_x","name":"Write","input":"{...}","target":"/abs/path","suggestedRules":[...]}]}]}]
```
`status`：`pending`（仍挂起）/ `decided`。`approvals` 只出现在有审批的消息上。

## 计划模式

`POST /api/sessions/plan-mode` `{"orgId","userId","sessionId","enabled"}` → `{"planMode":true,"plan":{...}}`
`GET /api/sessions/plan?orgId=&userId=&sessionId=` → `{"planMode","plan"}`
`GET /api/plans?orgId=&userId=` → `[{"id","orgId","userId","sessionId","title","status","content","steps":[{text,done}],"createdAt","updatedAt"}]`
`GET /api/plans/{planId}?orgId=` → plan
`DELETE /api/plans/{planId}?orgId=` → `{"deleted":true,"planId":"..."}`（本人或管理员）

## 团队流水线 / 长期记忆 / 会话导出

`GET /api/teams?orgId=&userId=` → 团队规格
```json
[{"name":"research_report","description":"调研 → 成稿 → 审阅","roles":["researcher","writer","reviewer"]}]
```

`GET /api/sessions/teams?orgId=&userId=&sessionId=` → 运行记录
```json
[{"id":"team-...","team":"research_report","task":"...","status":"done|error|running",
  "steps":[{"index":1,"role":"researcher","status":"done","elapsedMs":1234,"output":"...","toolCalls":[...]}],
  "result":"...","error":"","createdAt":"...","finishedAt":"..."}]
```

`GET /api/agents/memory?orgId=&userId=&agentId=default`
```json
{"agentId":"default","content":"# 长期记忆\n...","size":1234,"updatedAt":1764200000,"limit":16000}
```
`PUT /api/agents/memory` `{"orgId","userId","agentId","content"}`（组织管理员）→ 同上

`GET /api/sessions/export?orgId=&userId=&sessionId=&format=md|json`
- `md`：`text/markdown` 附件，含会话元信息、计划、消息（文本/工具调用/工具结果/审批）、团队运行；
- `json`：`{"session","messages","plan","teams"}` 附件。

## 审批

`POST /api/agent/chat` `{"orgId","userId","sessionId","agentId?","message"}` → SSE
`POST /api/agent/approve` `{"orgId","userId","sessionId","approvalId","decision":"allow|deny","remember":bool}` → SSE
`GET /api/approvals?orgId=&userId=` → 仅 pending

## 子 Agent

`GET /api/sessions/subagents?orgId=&userId=&sessionId=`
```json
[{"id":"sub-xxxx","name":"researcher","task":"...","status":"running|done|error",
  "result":"...","error":"","notified":true,"parentReplyId":"","createdAt","finishedAt"}]
```
子 Agent 规格来自 `workspace/subagents/*.md`，内置 researcher / writer / reviewer。

## 权限

`GET /api/permissions?orgId=` → `{"orgId","mode","modes":[{id,label,description}],"toolNames":[...],"rules":[...]}`
`PUT /api/permissions` `{"orgId","mode"}`（管理员）
`POST /api/permissions/rules` `{"orgId","toolName","ruleContent"?,"behavior","note"}`（管理员）
`DELETE /api/permissions/rules?orgId=&ruleId=`（管理员）
规则 behavior = `allow/deny/ask`；`ruleContent=null` 表示工具级规则。

## 技能

`GET /api/skills?orgId=` → `[{"orgId","name","description","content","version","backend","createdBy","updatedAt"}]`
`POST /api/skills` `{"orgId","name","description","content"}`（管理员）
`DELETE /api/skills?orgId=&name=`（管理员）
后端由租户设置决定：`postgres` / `git` / `configmap`，都会物化 `data/skills/{org}/{name}/SKILL.md`。

## 审计与指标

`GET /api/audit?orgId=&limit=&offset=`（管理员）→ `[{"id","ts","userId","sessionId","agentId","event","toolName","action","target","decision","stage","ok","elapsedMs","detail"}]`
事件：`tool.result` / `permission.deny` / `permission.ask` / `approval.allow` / `approval.deny` / `tool.sql` / `skill.save` / `turn.end` / `plan.mode` / `subagent.finish` / `subagent.error` / `auth.*` / `admin.*`
`GET /api/audit/export?orgId=` → CSV（管理员）
`GET /api/metrics?orgId=`（管理员）→ `{"orgId","mode","sessions","pendingApprovals","skills","audit":{...},"limits":{...}}`

## MCP

`GET /api/mcp?orgId=` → `[{"id","name","url","transport","authHeader","enabled","builtin","headers","status","tools":[{"name","description","parameters","readOnly"}],"lastError","lastChecked","createdAt"}]`
`POST /api/mcp` `{"orgId","name","url","transport?","authHeader?"}`（管理员）→ 服务对象 + `{"ok","error","tools"}`
`POST /api/mcp/{id}/test?orgId=`（管理员）→ `{"ok","error","tools","server"}`
`DELETE /api/mcp?orgId=&id=`（管理员；内置服务不可删）

## 工作区

`GET /api/workspace/tree?orgId=&userId=&maxDepth=2` → `{"root","entries":[{"path","type","size","modifiedAt"}]}`
`GET /api/workspace/file?orgId=&userId=&path=` → `{"path","content","size"}`
`POST /api/workspace/snapshot?orgId=&userId=` → `{"created","snapshot"}`

## SSE 事件（对话 / 审批续流）

| type | 关键字段 |
|---|---|
| `turn.start` | orgId,userId,sessionId,model,resumed |
| `turn.reply.start` | replyId |
| `text.delta` / `text.end` | blockId,delta / text |
| `thinking.delta` | blockId,delta |
| `hint` | text,source |
| `tool.call.start` / `tool.call.end` | toolCallId,name / input,target |
| `tool.result.start` / `delta` / `end` | toolCallId,name,input,target / delta / state,output,elapsedMs |
| `model.usage` | inputTokens,outputTokens |
| `approval.required` | approvalId,replyId,toolCalls[],expiresAt |
| `approval.resolved` | approvalId,decision,remember,learnedRules[] |
| `turn.end` | status(`completed/awaiting_approval/error`),replyId,approvalId,durationMs,usage,context,text |
| `error` | kind,message |
| `stream.end` | — |