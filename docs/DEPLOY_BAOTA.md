# 宝塔面板部署（不用 Docker）

适用场景：CentOS 7+ / Ubuntu 20.04+ / Debian 11+ 的云服务器，已装宝塔面板，不希望引入 Docker。
下面按「软件商店装依赖 → 传代码 → 建 venv → 配环境变量 → 用宝塔 Python 项目托管 → 反代 → 起 MCP 服务」的顺序走。

## 0. 端口规划

| 服务 | 端口 | 是否对外 |
|---|---|---|
| 平台（uvicorn） | 8099 | 只给 Nginx 反代，不对外 |
| 内置业务 MCP | 9100 | 不对外 |
| 示例第三方 MCP | 9101 | 不对外 |
| Nginx | 80 / 443 | 对外 |

宝塔 →「安全」里只放行 80、443（以及你自己的 SSH 端口）。8099/9100/9101 不要放行。

## 1. 软件商店装依赖

宝塔「软件商店」搜索并安装：

1. **Python 项目管理器**（有的版本叫「Python项目」）—— 后面用它托管进程。
2. **PostgreSQL**（选 14 或 16）—— 记下端口（默认 5432）、库名、用户名、密码。
3. **Redis** —— 默认 6379，建议在「配置修改」里设置 `requirepass`。
4. **Nginx**（一般已装）。

没有 Python 3.11 的话，用宝塔的「Python 项目管理器 → 版本管理」装 3.11；或者在终端用系统包管理器装：

```bash
# Debian/Ubuntu
apt update && apt install -y python3.11 python3.11-venv python3.11-dev build-essential libpq-dev git curl ripgrep
# CentOS/RHEL
yum install -y python3.11 python3.11-devel gcc gcc-c++ make postgresql-devel git curl ripgrep
```

> 平台依赖 `asyncpg`（需要 libpq-dev）、`agentscope`（纯 Python 为主），`ripgrep` 供 AgentScope 的 Grep 工具使用，建议装上。

## 2. 建数据库与账号

宝塔 → 数据库 → PostgreSQL → 添加数据库：

- 数据库名：`agentplatform`
- 用户名：`agent`
- 密码：自己定，稍后写进 `.env`
- 访问权限：本地服务器

连接串形如 `postgresql://agent:密码@127.0.0.1:5432/agentplatform`。

Redis 若设了密码，连接串是 `redis://:密码@127.0.0.1:6379/0`。

## 3. 上传代码

用宝塔「文件」把项目传到 `/www/wwwroot/agent-platform`（或 `/opt/agent-platform`，下面统一用 `/opt/agent-platform`）：

```bash
mkdir -p /opt/agent-platform
cd /opt/agent-platform
git clone <repo> .        # 或上传 zip 后解压
```

目录结构确认：

```
/opt/agent-platform
├── app/                后端
├── mcp_service/        自带 MCP 服务
├── deploy/             部署清单（systemd / nginx）
├── pyproject.toml
└── .env.example
```

## 4. 建虚拟环境并装依赖

```bash
cd /opt/agent-platform
python3.11 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -e .
```

国内网络慢就换源：

```bash
.venv/bin/pip install -e . -i https://mirrors.aliyun.com/pypi/simple/
```

装完检查：

```bash
.venv/bin/python -c "import agentscope, fastapi, asyncpg, redis; print(agentscope.__version__)"
```

## 5. 配环境变量

```bash
cp .env.example .env
chmod 600 .env
vi .env
```

最少改这些：

```ini
PG_DSN=postgresql://agent:你的密码@127.0.0.1:5432/agentplatform
REDIS_URL=redis://:你的密码@127.0.0.1:6379/0
DB_BACKEND=postgres
STATE_BACKEND=redis

BOOTSTRAP_ADMIN_EMAIL=admin@your-domain.com
BOOTSTRAP_ADMIN_PASSWORD=换成强口令
PARTNER_MCP_TOKEN=换成随机串
AUTH_COOKIE_SECURE=true          # 配好 HTTPS 后打开

BUILTIN_MCP_URL=http://127.0.0.1:9100/mcp
PARTNER_MCP_URL=http://127.0.0.1:9101/mcp

WORKSPACE_ROOT=/opt/agent-platform/data/workspaces
SKILLS_ROOT=/opt/agent-platform/data/skills
SNAPSHOT_ROOT=/opt/agent-platform/data/snapshots
BUSINESS_DB_PATH=/opt/agent-platform/data/business.db
MODEL_CONFIG_PATH=/opt/agent-platform/config/platform.yaml
HOST=127.0.0.1
PORT=8099
```

模型不用写在 `.env`：启动后用平台管理员登录 →「大模型」→ 新增模型（支持配多个、指定默认、按租户绑定）。

## 6. 先手工启动一次（验证数据库连通）

```bash
cd /opt/agent-platform
set -a && source .env && set +a
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8099
```

看到 `平台就绪：数据库=postgres 状态=redis 模型=未配置` 说明通了。首次启动会：

- 建表（幂等迁移）；
- 写入演示租户与账号；
- 生成平台管理员口令到 `data/bootstrap-credentials.txt`。

```bash
cat /opt/agent-platform/data/bootstrap-credentials.txt
```

Ctrl+C 停掉，进入下一步托管。

## 7. 用宝塔「Python 项目管理器」托管

宝塔 → 网站 → Python 项目 → 添加项目：

| 字段 | 填写 |
|---|---|
| 项目名称 | agent-platform |
| 路径 | `/opt/agent-platform` |
| Python 版本 | 3.11 |
| 框架 | 其他 / uvicorn |
| 启动方式 | uvicorn |
| 启动命令 | `app.main:app` |
| 端口 | 8099 |
| 运行用户 | `www`（或新建的 `agent`） |
| 环境变量 | 从 `.env` 导入，或直接选「加载 .env」 |
| 是否开机自启 | 是 |

保存后宝塔会生成 supervisor 配置并拉起进程。日志在 `/www/server/panel/plugin/python/...` 或项目目录的 `logs/`。

### 备选：用 systemd 托管（不依赖宝塔的 Python 管理器）

```bash
useradd -r -m -d /opt/agent-platform -s /usr/sbin/nologin agent || true
chown -R agent:agent /opt/agent-platform
cp /opt/agent-platform/deploy/systemd/*.service /etc/systemd/system/
# 改一下 EnvironmentFile 路径与端口（如需）
systemctl daemon-reload
systemctl enable --now agent-platform mcp-business mcp-partner
systemctl status agent-platform --no-pager
journalctl -u agent-platform -f
```

`agent-platform.service` 默认 `--host 127.0.0.1 --port 8099`，只监听本地，由 Nginx 反代。

## 8. 起两个 MCP 服务

内置业务 MCP 与示例第三方 MCP 都要独立进程：

```bash
cd /opt/agent-platform
set -a && source .env && set +a
nohup .venv/bin/uvicorn mcp_service.main:app --host 127.0.0.1 --port 9100 > logs/mcp-business.log 2>&1 &
nohup .venv/bin/uvicorn mcp_service.partner_main:app --host 127.0.0.1 --port 9101 > logs/mcp-partner.log 2>&1 &
```

长期跑用第 7 步的 systemd 单元（`mcp-business.service` / `mcp-partner.service`）或宝塔 Python 项目各加一个。

验证：

```bash
curl http://127.0.0.1:9100/healthz
curl http://127.0.0.1:9101/healthz
```

平台控制台「接入 → MCP 服务」里两张卡应该是 `connected` 并列出工具。

## 9. 宝塔建站 + 反向代理

宝塔 → 网站 → 添加站点（纯静态即可，PHP 选「纯静态」）：

- 域名：`agent.example.com`
- 根目录：随便（不会用到）
- 不要勾选 FTP/数据库

站点建好后 →「反向代理」→ 添加反向代理：

| 字段 | 填写 |
|---|---|
| 代理名称 | agent-platform |
| 目标 URL | `http://127.0.0.1:8099` |
| 发送域名 | `$host` |

然后点「配置文件」，把下面几行补进 `location /`（宝塔默认会生成，但不会关缓冲）：

```nginx
proxy_http_version 1.1;
proxy_set_header Host $host;
proxy_set_header X-Real-IP $remote_addr;
proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
proxy_set_header X-Forwarded-Proto $scheme;
proxy_set_header Connection "";

# SSE 必须关缓冲，否则对话会攒满才返回
proxy_buffering off;
proxy_cache off;
gzip off;
proxy_read_timeout 3600s;
proxy_send_timeout 3600s;
```

完整示例见 `deploy/nginx/agent-platform.conf`。

## 10. HTTPS

站点 →「SSL」→ Let's Encrypt 申请证书 → 开启「强制 HTTPS」。

然后把 `.env` 里的 `AUTH_COOKIE_SECURE=true` 打开并重启进程：

```bash
systemctl restart agent-platform    # 或宝塔里点「重启」
```

## 11. 首次登录与初始化

1. 打开 `https://agent.example.com`，用 `BOOTSTRAP_ADMIN_EMAIL` + `data/bootstrap-credentials.txt` 里的口令登录。
2. 账号菜单 → 修改口令；改完删除 `data/bootstrap-credentials.txt`。
3. 「大模型」→ 新增模型：填 provider、模型名、Base URL、API Key → 测试连接 → 设为默认。
4. 「平台」→ 组织表里按需改模式/状态；「管理」里给租户加账号、发邀请码。
5. 「接入 → MCP」确认两张卡 `connected`。

## 12. 目录权限与文件

```bash
mkdir -p /opt/agent-platform/{data/workspaces,data/skills,data/snapshots,data/knowledge,logs,config}
chown -R agent:agent /opt/agent-platform/data /opt/agent-platform/logs /opt/agent-platform/config
chmod 600 /opt/agent-platform/.env
```

- `.env`、`config/platform.yaml`、`data/bootstrap-credentials.txt` 都应该是 600。
- 如果运行用户是 `www` 而不是 `agent`，把上面 `chown` 换成 `www:www`。

## 13. 备份与升级

**备份**

```bash
# 数据库
PGPASSWORD=你的密码 pg_dump -h 127.0.0.1 -U agent agentplatform | gzip > /www/backup/agent-$(date +%F).sql.gz
# 文件（工作区、技能、业务库、知识库）
tar czf /www/backup/agent-data-$(date +%F).tar.gz -C /opt/agent-platform data config
```

宝塔「计划任务」里加两个 Shell 任务，每天跑一次，保留 7 份。

**升级**

```bash
cd /opt/agent-platform
systemctl stop agent-platform            # 或宝塔里停
git pull
.venv/bin/pip install -e .
systemctl start agent-platform
```

表结构由启动时的幂等迁移处理；已挂起审批与在途状态都在 PostgreSQL/Redis 里，重启不丢。

## 14. 排障对照表

| 现象 | 排查方向 |
|---|---|
| 启动报 `asyncpg` 编译失败 | 缺 `libpq-dev`/`postgresql-devel`，装上重装 |
| 启动报连不上 PostgreSQL | `.env` 的 `PG_DSN` 密码/端口；宝塔里 PostgreSQL 是否放行本地连接 |
| 页面能开但一直跳登录 | `AUTH_COOKIE_SECURE` 与访问协议不匹配；或 Nginx 没转发 Cookie |
| 对话一闪就断 | 反代缓冲没关、读超时太短；看 `proxy_buffering off` 与 3600s |
| `403 CSRF 校验失败` | 前端未带 `X-CSRF-Token`；检查是否有代理改写 Cookie 域 |
| `model_not_configured` | 平台管理员还没在「大模型」里加模型，或添加了但没启用 |
| MCP 卡片 `error` | `BUILTIN_MCP_URL` 指向 9100，服务是否在跑；`curl /healthz` |
| 上传大文件 413 | Nginx `client_max_body_size` 调大 |
| 中文目录名导致路径异常 | 工作区路径别用中文，`.env` 里 `WORKSPACE_ROOT` 用绝对路径 |

## 15. 生产检查清单

- [ ] 只放行 80/443；8099/9100/9101 不对外
- [ ] `.env`、`config/platform.yaml`、`bootstrap-credentials.txt` 权限 600 且不进版本库
- [ ] 平台管理员口令已改，临时凭证文件已删
- [ ] `PARTNER_MCP_TOKEN` 已换；不需要示例服务就停掉 `mcp-partner`
- [ ] HTTPS + `AUTH_COOKIE_SECURE=true`
- [ ] 每日备份（数据库 + data/config）
- [ ] Redis 设了 `requirepass`，PostgreSQL 不对公网开放
- [ ] 日志轮转（宝塔「计划任务」或 logrotate），`logs/` 别爆盘