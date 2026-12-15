# 部署文档（总入口）

三种部署方式，选一种即可：

| 方式 | 适用 | 用时 | 详细文档 |
|---|---|---|---|
| **本地部署** | 开发、演示、单机试跑 | 5 分钟 | 本文第 1 节 |
| **宝塔面板（不用 Docker）** | 已有云服务器 + 宝塔，想用原生进程托管 | 30 分钟 | [DEPLOY_BAOTA.md](DEPLOY_BAOTA.md) |
| **Docker Compose** | 想一口气起平台 + 数据库 + Redis + MCP | 10 分钟 | [DEPLOY_DOCKER.md](DEPLOY_DOCKER.md) |

三套方式跑的是同一份代码，环境变量名一致，切换不需要改代码。

---

## 0. 共同前置

**运行环境**：Python 3.11+。PostgreSQL 与 Redis 可选——没有时自动退到 SQLite + 文件状态存储（健康检查里会标出来），但生产不要这么做。

**端口**：

| 服务 | 端口 | 是否对外 |
|---|---|---|
| 平台（uvicorn） | 8099 | 只给反代，不对外 |
| 内置业务 MCP | 9100 | 不对外 |
| 示例第三方 MCP | 9101 | 不对外 |
| Nginx / Ingress | 80 / 443 | 对外 |

**首次启动会做的事**：

1. 建表（幂等迁移，老库自动补列）；
2. 写入三个演示租户与账号；
3. 创建平台管理员，口令写到 `data/bootstrap-credentials.txt`（权限 600）；
4. 生成凭据加密密钥 `config/secret.key`（没配 `ENCRYPTION_KEY`/`SECRET_KEY` 时）；
5. 导入 `config/platform.yaml`（仅在模型注册表为空时，一次性）。

**默认账号**：

| 用途 | 账号 | 口令 |
|---|---|---|
| 平台管理员 | `admin@platform.local` | 见 `data/bootstrap-credentials.txt` |
| acme 租户管理员 | `alice@acme.local` | `Alice@123456` |
| acme 普通成员 | `bob@acme.local` | `Bob@123456` |
| globex（ASK 模式） | `carol@globex.local` | `Carol@123456` |
| internal（ACCEPT_EDITS） | `dev@internal.local` | `Dev@123456` |

**第一次登录后要做的事**：改平台管理员口令、删除 `bootstrap-credentials.txt`、在「大模型」里配一个模型并分配给租户。

---

## 1. 本地部署

```bash
cd enterprise-agent-platform
cp .env.example .env          # 可选；不写也能跑（默认值可工作）
./scripts/dev.sh              # 自动建 venv、构建控制台，并拉起平台 + 2 个 MCP
```

控制台现在是 **React 18 + Vite + TypeScript**，构建产物输出到 `app/web/`，由 FastAPI 的静态目录直接提供。改了前端要重新构建：

```bash
cd web && npm install && npm run build
```

看到这三行就绪日志即可：

```
[dev] 内置业务 MCP 就绪：http://127.0.0.1:9100/healthz
[dev] 第三方知识库 MCP 就绪：http://127.0.0.1:9101/healthz
[dev] 平台：http://127.0.0.1:8099
```

打开 `http://127.0.0.1:8099`，用平台管理员登录，然后：

1. 「模型供应商」→ 添加供应商并填写真实 API Key，勾选模型、设为默认供应商并分配租户。
2. 「平台」→ 向量模型（可选）：按实际向量服务配置 → 「知识库」重建索引。
3. 用 `alice@acme.local` 登录，走一遍 [DEMO.md](DEMO.md)。

**只要平台、不要 MCP**：

```bash
SKIP_MCP=1 ./scripts/dev.sh
```

**手工启动（不用脚本）**：

```bash
python3.11 -m venv .venv && .venv/bin/pip install -e ".[dev]"
DB_BACKEND=postgres STATE_BACKEND=redis PG_DSN=postgresql:///agentplatform \
  .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8099
```

**自检**：

```bash
curl -s localhost:8099/api/health | python3 -m json.tool | head -20
.venv/bin/python -m pytest -q            # 104 项
.venv/bin/python scripts/smoke_test.py   # 47 项
export npm_config_cache=$PWD/.npm-cache && npx playwright test   # 13 项
.venv/bin/python scripts/demo_flow.py    # 9 步演示走查
```

**重置演示数据**：

```bash
./scripts/reset_demo.sh    # 清工作区、会话、规则、模型、审计（会二次确认）
```

---

## 2. 宝塔面板部署（不用 Docker）

完整步骤、每步截图级说明与排障表见 [DEPLOY_BAOTA.md](DEPLOY_BAOTA.md)，这里只列主干：

1. 宝塔软件商店装 **Python 项目管理器**（3.11）、**PostgreSQL**、**Redis**、**Nginx**；
2. 建库 `agentplatform`，记下连接串；
3. 代码传到 `/opt/agent-platform`，`python3.11 -m venv .venv && .venv/bin/pip install -e .`；
4. 复制 `.env.example` 为 `.env`（600），改 `PG_DSN`、`REDIS_URL`、`BOOTSTRAP_ADMIN_PASSWORD`、`PARTNER_MCP_TOKEN`；
5. 手工跑一次 `uvicorn app.main:app` 确认「平台就绪」，再交给托管；
6. 托管：宝塔「Python 项目」或 `deploy/systemd/*.service`（三个进程：平台、MCP 业务、MCP 伙伴）；
7. 建站 → 反向代理到 `127.0.0.1:8099`，**必须**关缓冲、超时 3600s（配置见 `deploy/nginx/agent-platform.conf`）；
8. SSL → 强制 HTTPS → `.env` 里 `AUTH_COOKIE_SECURE=true` → 重启；
9. 首次登录初始化（改密、配模型、分配租户）；
10. 备份与升级见文档第 13 节。

宝塔部署只放行 80/443；8099/9100/9101 不要对外。

---

## 3. Docker 部署

完整说明（镜像、卷、备份、升级、排障）见 [DEPLOY_DOCKER.md](DEPLOY_DOCKER.md)。

```bash
cp .env.example .env      # 至少改 BOOTSTRAP_ADMIN_PASSWORD、PARTNER_MCP_TOKEN
docker compose -f deploy/docker-compose.yml up -d --build
docker compose -f deploy/docker-compose.yml ps
```

compose 里包含：`platform`、`postgres`、`redis`、`mcp-business`、`mcp-partner`。数据在 `pgdata` 与 `platform-data` 两个卷里。

```bash
# 平台管理员口令
docker compose -f deploy/docker-compose.yml exec platform cat /data/bootstrap-credentials.txt
# 备份
docker compose -f deploy/docker-compose.yml exec postgres pg_dump -U agent agentplatform | gzip > backup-$(date +%F).sql.gz
```

K8s 清单在 `deploy/k8s.yaml`（平台 + 两个 MCP + PVC + Ingress，Ingress 已关 SSE 缓冲）。

---

## 4. 环境变量（三种方式通用）

完整清单见 [.env.example](../.env.example)，最常改的：

| 变量 | 默认 | 说明 |
|---|---|---|
| `PG_DSN` | `postgresql:///agentplatform` | 数据库；`DB_BACKEND=sqlite` 时不用 |
| `REDIS_URL` | `redis://127.0.0.1:6379/0` | 状态存储 + 会话锁 + 限流 |
| `DB_BACKEND` / `STATE_BACKEND` | `auto` | 自动探测，失败退 SQLite / 文件 |
| `SECRET_KEY` / `ENCRYPTION_KEY` | 空 | 凭据加密密钥；都为空时生成 `config/secret.key` |
| `BOOTSTRAP_ADMIN_EMAIL` / `_PASSWORD` | 见 .env.example | 首次启动创建平台管理员 |
| `AUTH_COOKIE_SECURE` | `false` | HTTPS 下必须 `true` |
| `NOTIFY_ENABLED` / `NOTIFY_WEBHOOK_URL` | `false` / 空 | 审批通知 |
| `SMTP_*` | 空 | 邮件通道 |
| `LOG_FORMAT` | `json` | `text` 可切人读日志 |
| `BUILTIN_MCP_URL` / `PARTNER_MCP_URL` | 9100 / 9101 | 自带 MCP 地址 |
| `TENANT_QPS_LIMIT` | 100 | 每租户每分钟请求数 |
| `WORKSPACE_BACKEND` | `local` | 换 `docker` 用容器隔离（未实测） |

---

## 5. 上生产检查清单

- [ ] `AUTH_COOKIE_SECURE=true` + HTTPS；只放行 80/443
- [ ] 平台管理员口令已改，`bootstrap-credentials.txt` 已删
- [ ] `PARTNER_MCP_TOKEN`、`MODEL_API_KEY`、`ENCRYPTION_KEY` 走 Secret，不进版本库
- [ ] `.env`、`config/platform.yaml`、`config/secret.key` 权限 600
- [ ] 数据库与 `data/` 有定时备份（保留 ≥7 份）
- [ ] Nginx/Ingress 关闭 SSE 缓冲，读超时 ≥3600s
- [ ] Prometheus/ELK 接上 `/api/metrics` 与 JSON 日志（当前未内置 exporter）
- [ ] 限流按租户核对（当前固定窗口）；配额按租户设置
- [ ] 沙箱：跑不可信代码前把 `WORKSPACE_BACKEND` 切到 docker/k8s 并验证

---

## 6. 常见问题

| 现象 | 原因 | 处理 |
|---|---|---|
| 启动报连不上 PostgreSQL | `PG_DSN` 错或库不存在 | `createdb agentplatform`；或 `DB_BACKEND=sqlite` |
| 页面一直回登录页 | HTTPS 站点用了 `AUTH_COOKIE_SECURE=true` 但访问是 HTTP（或反之） | 统一协议与开关 |
| 对话流一次性返回 | 反代开了缓冲 | `proxy_buffering off; proxy_read_timeout 3600s;` |
| 403 CSRF | 前端没带 `X-CSRF-Token`，或代理吞 Cookie | 刷新页面；检查代理是否转发 Cookie |
| `model_not_configured` | 没有启用模型，或没分配给该租户 | 大模型里新增/启用/分配 |
| `quota_exceeded` | 本月 token/费用配额用尽 | 管理 → 用量与配额改成 0 或不限 |
| MCP 卡片 `error` | MCP 服务没起或地址写错 | `curl :9100/healthz`；核对 `BUILTIN_MCP_URL` |
| 写文件被拒 | 租户是 EXPLORE 只读模式 | 权限 tab 切 ASK / ACCEPT_EDITS |
| 知识库检索总是「降级」 | 没配向量模型 | 平台 → 向量模型里新增，再重建索引 |
| 视频/图片上传不了 | 尚未支持多模态上传 | 见路线图 P2 |

---

## 7. 相关文档

- [API 契约](API_CONTRACT.md) —— 72 个接口与 SSE 事件
- [架构与取舍](ARCHITECTURE.md)
- [请求全流程 / ReAct 位置](FLOW.md)
- [演示走查](DEMO.md)
- [向量检索判断](VECTOR.md)
- [未完成功能与路线图](ROADMAP.md)
- [项目档案（博客用）](BLOG_PROJECT.md)