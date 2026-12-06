# 微信聊天归档平台

在现有 `wechat-cli` 基础上扩展的单机微信聊天归档系统。微信、PostgreSQL、Web 面板和后台采集 Worker 运行在同一台 Windows 主机上；其他设备可以通过浏览器、通道只读 API 或 PostgreSQL 只读视图读取归档。

> 默认不采集消息。只有创建并启用通道，且白名单中存在会话时，才会开始抓取。

## 功能

- 通道化采集：每个通道独立配置白名单、频率、时间段、启用状态。
- 白名单按最新联系人或群聊备注展示；支持“同步联系人”从微信读取最新备注。
- 首次抓取与增量抓取；按来源分库、来源表、`local_id` 和 `server_id` 去重。
- 定时任务、手动立即抓取、暂停/恢复、运行记录、结构化日志。
- 群聊/私聊分开的聊天气泡视图；日期分隔、发送者、系统消息、图片/文件/链接占位。
- 每通道独立 HTTP 端口 + 唯一 token，只读返回该通道白名单内的消息。
- 每通道独立 PostgreSQL 只读角色和 schema/视图；另有实例级只读角色脚本。
- 失败邮件通知：连续失败阈值、冷却时间、SMTP 配置；未配置 SMTP 时记录 skipped 事件。
- 管理 API、只读 API、API 令牌管理。

## 环境要求

- Windows 10/11
- Python 3.11
- Node.js 22 / npm 10
- PostgreSQL 14+（本机或可访问实例）
- 微信 4.x 已登录，且已经用 `wechat-cli init` 初始化过 `~/.wechat-cli`

## 首次启动

```powershell
cd D:\All\xinju\wechat-cli
copy .env.example .env
# 编辑 .env：DATABASE_URL、ARCHIVE_SECRET_KEY、ARCHIVE_ADMIN_PASSWORD
.\start.ps1
```

`start.ps1` 会：

1. 创建 `.venv311` 并安装后端依赖；
2. 安装前端依赖并构建 `web/dist`；
3. 执行数据库迁移和只读视图；
4. 启动 Web + Worker。

打开 `http://127.0.0.1:8787`，使用 `.env` 中的 `ARCHIVE_ADMIN_USERNAME` / `ARCHIVE_ADMIN_PASSWORD` 登录。

### `.env` 关键项

| 变量 | 说明 |
|---|---|
| `DATABASE_URL` | `postgresql+psycopg://user:pass@host:5432/wechat_message` |
| `TEST_DATABASE_URL` | 测试库，迁移/测试使用 |
| `ARCHIVE_SECRET_KEY` | 会话签名与 SMTP 密码加密密钥，至少 32 字符 |
| `ARCHIVE_ADMIN_USERNAME` / `ARCHIVE_ADMIN_PASSWORD` | 首次启动创建管理员 |
| `ARCHIVE_HOST` / `ARCHIVE_PORT` | Web 监听地址，默认 `127.0.0.1:8787` |
| `ARCHIVE_CHANNEL_PORT_START/END` | 通道独立端口范围，默认 8801–8899 |
| `ARCHIVE_CHANNEL_BIND_HOST` | 通道端口绑定地址，默认 `127.0.0.1` |
| `WECHAT_CLI_HOME` | 现有 CLI 状态目录，默认 `~/.wechat-cli` |
| `ARCHIVE_ALLOW_PARTIAL_SNAPSHOT` | 复制快照默认使运行 partial；设为 1 显式接受后 success |
| `ARCHIVE_MAX_MESSAGES_PER_RUN` | 每个会话本轮最多读取条数，测试时使用；生产留空 |
| `ARCHIVE_SHARD_FILTER` | 开发/测试只处理指定分片，如 `message_6.db`；生产留空 |

## 使用流程

1. 登录面板。
2. 进入「通道」→「新建通道」。
3. 选择微信账号；如果白名单为空，点「同步联系人」。
4. 勾选私聊/群聊；设置频率、时间段、星期和启用状态。
5. 保存并启用。Worker 会按计划执行；也可以点「立即抓取」。
6. 在通道详情查看会话、聊天气泡、运行记录和日志。
7. 在「设置」配置 SMTP、创建/撤销 API 令牌。

通道创建成功后会显示一次：

- 通道 API Token（用于该通道独立端口或主端口共享 API）
- PostgreSQL 只读角色名和密码（只读 `channel_<id>.v_messages` / `v_sources`）

关闭弹窗后不再显示，请立即保存；可在通道详情页轮换。

## 端口与 API

- Web/管理 API：`ARCHIVE_PORT`（默认 8787）
- 每通道独立只读端口：`channels.api_port`（默认 8801 起）
- 主端口共享只读 API：通道勾选「在主端口共享只读 API」后，使用 `/api/channel/v1/*`

示例：

```bash
# 独立端口
curl -H "X-Channel-Token: <token>" http://127.0.0.1:8801/v1/sources
curl -H "X-Channel-Token: <token>" "http://127.0.0.1:8801/v1/messages?conversation_id=325&limit=50"

# 主端口共享
curl -H "X-Channel-Token: <token>" http://127.0.0.1:8787/api/channel/v1/health

# 管理 API 登录（浏览器同源需要 Origin + CSRF）
```

分页使用 `(create_time, id)` 复合游标；响应返回 `next_before_time` 和 `next_before_id`。

## PostgreSQL 只读视图

每个通道自动生成：

```text
channel_<id>.v_sources
channel_<id>.v_messages
```

只包含该通道当前白名单内的会话和消息，不包含 `message_raw`、媒体密钥、SMTP 密码或 API token。

实例级只读角色：

```powershell
psql "$env:DATABASE_URL" -f sql/readonly_views.sql
psql "$env:DATABASE_URL" -f sql/readonly_role.sql
```

`sql/readonly_role.sql` 中的密码占位符需要先替换。

## 数据与限制

- 第一版只归档消息文本、结构化元数据和媒体元数据，不下载图片/语音/视频/文件原件。
- 原始 XML 和媒体凭据保存在 `message_raw`，只给管理员 API/基表；公开视图和通道 API 不暴露。
- 复制快照默认标记 `partial`；显式设置 `ARCHIVE_ALLOW_PARTIAL_SNAPSHOT=1` 才显示 success。VSS 快照尚未实现。
- 第一版单账号、单 Worker、串行采集；表结构支持多账号，但 UI 暂只展示已发现账号。
- 每通道独立端口在 Web 启动时绑定；修改端口后需要重启 Web。
- 微信源库仍由微信管理；后台使用专用 SQLite 解密缓存。

## 测试

```powershell
.\.venv311\Scripts\python.exe -m pytest tests/archive -q
.\.venv311\Scripts\python.exe -m unittest discover -s tests -v
npm.cmd --prefix web run build
```

真实数据联调建议设置：

```powershell
$env:ARCHIVE_SHARD_FILTER="message_6.db"
$env:ARCHIVE_MAX_MESSAGES_PER_RUN="5"
$env:ARCHIVE_ALLOW_PARTIAL_SNAPSHOT="1"
.\.venv311\Scripts\python.exe -m wechat_archive --worker-only
```

这样只处理指定小分片和少量消息。生产环境请清空这些变量。

## 目录

```text
wechat_cli/                现有 CLI（读取/解密/导出）
wechat_archive/            后端：DB、采集、调度、API
  api/                     管理 API、通道 API、端口监听
  archive/                 原始读取写入、去重、游标、元数据
  collector/               快照、WAL、解析
  worker/                  调度、执行、租约
web/                       Vue 3 + TailwindCSS + DaisyUI
migrations/                Alembic
sql/                       只读视图/角色
tests/archive/             后端与 API 测试
```

## 安全建议

- 不要把 `.env`、`all_keys.json`、`~/.wechat-cli` 或数据库备份提交到 Git。
- 面板默认只监听 `127.0.0.1`；局域网访问请改 `ARCHIVE_HOST`，并配置防火墙/HTTPS。
- 通道只读端口默认绑定 `127.0.0.1`；需要其他机器访问时改 `ARCHIVE_CHANNEL_BIND_HOST`，并限制网段。
- 使用独立、最小权限的 PostgreSQL 只读账号；不要把 postgres 超级用户交给外部程序。
- 邮件通知只发送状态和错误摘要，不包含聊天正文。
