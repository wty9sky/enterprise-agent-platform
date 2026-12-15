# Docker 部署

适用场景：Linux 服务器装好 Docker + Compose 插件，一条命令起全套（平台 + PostgreSQL + Redis + 两个自带 MCP 服务）。

## 0. 准备

```bash
# 需要 Docker 20.10+ 与 Compose v2
docker --version
docker compose version
```

服务器要求：2 核 4G 起步（模型走外部 API，本机不做推理）。磁盘 20G 以上，工作区与知识库都落在 `/data`。

## 1. 拿到代码并配置

```bash
git clone <repo> agent-platform && cd agent-platform/enterprise-agent-platform
cp .env.example .env
```

编辑 `.env`，至少要改这几项：

```ini
# 模型密钥（也可以留空，启动后在控制台「大模型」里加）
MODEL_API_KEY=
# 平台管理员初始口令（不填会随机生成并写到 data/bootstrap-credentials.txt）
BOOTSTRAP_ADMIN_PASSWORD=换成你自己的强口令
# 第三方 MCP 示例服务的 Bearer（生产必须换）
PARTNER_MCP_TOKEN=换成随机串
# 走 HTTPS 后打开
AUTH_COOKIE_SECURE=true
```

模型也可以不在 `.env` 里配：启动后用平台管理员登录控制台 →「大模型」→ 新增模型（支持多个，选一个设为默认）。

## 2. 起服务

```bash
docker compose -f deploy/docker-compose.yml up -d --build
docker compose -f deploy/docker-compose.yml ps
```

三个容器都健康后再访问 `http://服务器IP:8099`。

```bash
# 看日志
docker compose -f deploy/docker-compose.yml logs -f platform
# 看 MCP 服务
curl http://127.0.0.1:9100/healthz   # 容器内端口，宿主机默认未映射
```

> compose 里 MCP 服务只在内网暴露（`mcp-business:8080`、`mcp-partner:8080`），宿主机不发布端口。要本机调试再临时加 `ports`。

## 3. 首次登录

- 平台管理员：`admin@platform.local`，口令见 `data/bootstrap-credentials.txt`（容器内路径 `/data/bootstrap-credentials.txt`）。
- 演示租户：`alice@acme.local / Alice@123456`（租户管理员）、`bob@acme.local / Bob@123456`（成员）。
- 登录后第一件事：账号菜单改密，并删除 `bootstrap-credentials.txt`。

```bash
docker compose -f deploy/docker-compose.yml exec platform cat /data/bootstrap-credentials.txt
```

## 4. 数据与卷

| 卷 | 内容 | 说明 |
|---|---|---|
| `pgdata` | PostgreSQL 数据 | 账号、规则、技能、审计、审批、计划、子 Agent、模型注册表 |
| `platform-data` | `/data` | 工作区、会话状态兜底文件、技能物化、模型配置、业务库、知识库、快照 |

备份：

```bash
# 数据库
docker compose -f deploy/docker-compose.yml exec postgres \
  pg_dump -U agent agentplatform | gzip > backup-$(date +%F).sql.gz
# 文件
docker run --rm -v enterprise-agent-platform_platform-data:/data -v "$PWD":/backup alpine \
  tar czf /backup/data-$(date +%F).tar.gz -C /data .
```

恢复时先停 `platform`，导入 SQL、解开 tar，再启动。

## 5. 升级

```bash
git pull
docker compose -f deploy/docker-compose.yml build platform
docker compose -f deploy/docker-compose.yml up -d platform
```

- 表结构变更由应用启动时的幂等迁移完成（`ALTER TABLE ... ADD COLUMN` 逐条执行并忽略已存在）。
- 升级期间在途会话会优雅关闭；已挂起的审批在数据库里，重启后可继续恢复。

## 6. 接 Nginx / HTTPS

用 `deploy/nginx/agent-platform.conf`，把 `proxy_pass` 指到 `127.0.0.1:8099`。SSE 三件套必须保留：`proxy_buffering off`、`proxy_read_timeout 3600s`、`proxy_http_version 1.1`。

配好证书后把 `.env` 里的 `AUTH_COOKIE_SECURE=true` 打开并重启，否则 Cookie 在 HTTPS 下会带上 Secure 标记但对 HTTP 不生效——反过来在 HTTPS 站点用 `false` 也能跑，只是安全性差。

## 7. 排障

| 现象 | 原因 | 处理 |
|---|---|---|
| 页面一直转「未登录」 | Cookie 被 Secure 挡住（HTTP 访问 + `AUTH_COOKIE_SECURE=true`） | 改成 false 或上 HTTPS |
| 对话流一次性返回 | Nginx 开了 `proxy_buffering` | 按上面的配置关闭缓冲 |
| 403 CSRF 校验失败 | 前端没带 `X-CSRF-Token`，或代理吞了 Cookie | 检查代理是否转发 Cookie；刷新页面重新取 |
| `model_not_configured` | 没有任何启用模型 | 平台管理员在「大模型」里新增并启用 |
| MCP 卡片 `error` | 容器名/端口写错，或服务未起 | `docker compose ps`；确认 `BUILTIN_MCP_URL=http://mcp-business:8080/mcp` |
| 502 | 平台容器未就绪 | `docker compose logs platform` 看启动异常 |

## 8. 生产检查清单

- [ ] `BOOTSTRAP_ADMIN_PASSWORD` 已换成强口令，`bootstrap-credentials.txt` 已删除
- [ ] `PARTNER_MCP_TOKEN` 不是默认值，或直接下线示例第三方服务
- [ ] `AUTH_COOKIE_SECURE=true` + HTTPS
- [ ] `.env` 不进版本库，权限 600
- [ ] `pgdata` 与 `platform-data` 有定时备份
- [ ] `platform` 只监听内网，公网只开 80/443
- [ ] PostgreSQL / Redis 不发布宿主机端口（compose 里默认就没发布）