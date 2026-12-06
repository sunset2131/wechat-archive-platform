# 微信聊天归档平台

在现有 `wechat-cli` 基础上扩展的单机微信聊天归档系统。微信、PostgreSQL、Web 面板和后台采集 Worker 运行在同一台 Windows 主机上；其他设备可以通过浏览器、通道只读 API 或 PostgreSQL 只读视图读取归档。

> 默认不采集消息。只有创建并启用通道，且白名单中存在会话时，才会开始抓取。

## 功能

- 通道化采集：每个通道独立配置白名单、频率、时间段、启用状态。
- 白名单按最新联系人或群聊备注展示；支持“同步联系人”从微信读取最新备注。
- 首次抓取与增量抓取；按来源分库、来源表、`local_id` 和 `server_id` 去重。
- 定时任务、手动立即抓取、暂停/恢复、运行记录、结构化日志。
- 群聊/私聊分开的聊天气泡视图；日期分隔、发送者、系统消息、图片/文件/链接占位。
- 图片消息支持本机媒体关联、旧版 XOR 与微信 4.x AES/XOR/WXGF 解码、鉴权查看和按通道手动历史回填；图片保存在服务器本机媒体目录，PostgreSQL 仅保存引用元数据。
- 新通道默认复用 Web 主端口，每个通道使用自己的 `X-Channel-Token`；独立端口按需显式开启，仍在 Web 启动时绑定。
- 每通道独立 PostgreSQL 只读角色和 schema/视图；另有实例级只读角色脚本。
- 面板显示带时区的绝对时间、60 分钟内相对提示、任务状态（已暂停 / 未排程 / 已到期 / 等待执行）。
- 聊天记录向上滚动自动加载更早一页，动态高度虚拟列表保持视口锚点。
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
| `ARCHIVE_CHANNEL_BIND_HOST` | 独立端口绑定地址，默认 `127.0.0.1`（仅本机） |
| `ARCHIVE_CHANNEL_PUBLIC_URL` | 管理员明确配置的主端口对外地址，例如 `https://archive.example.test`；留空时面板使用当前访问地址 |
| `ARCHIVE_CHANNEL_PUBLIC_HOST` | 独立端口的对外主机名或 IP；留空时按绑定地址展示，通配监听显示占位符 |
| `ARCHIVE_CHANNEL_PUBLIC_SCHEME` | 配置独立端口对外主机名时使用的协议，默认 `http`。如代理负责 TLS，可设为 `https`；直接连接监听器使用 HTTP |
| `WECHAT_CLI_HOME` | 现有 CLI 状态目录，默认 `~/.wechat-cli` |
| `ARCHIVE_MEDIA_DIR` | 图片媒体目录；Windows 默认 `%LOCALAPPDATA%\WeChatArchive\media`，不得指向临时快照或 `web/dist` |
| `ARCHIVE_MAX_IMAGE_BYTES` | 单张图片解码与落盘上限，默认 `52428800`（50 MiB），上限 500 MiB |
| `ARCHIVE_ALLOW_PARTIAL_SNAPSHOT` | 设置页尚未保存快照策略时的默认值。设置页保存后以数据库中的开关为准。接受复制快照不会忽略 WAL 校验失败、缺失分片等错误 |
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

- 通道 API Token（主端口共享和独立端口共用，请求头均为 `X-Channel-Token`）
- PostgreSQL 只读角色名和密码（只读 `channel_<id>.v_messages` / `v_sources`）

创建结果与通道详情的「API 接入」会展示：

- 主端口入口 `/api/channel/v1`，使用管理员配置的 `ARCHIVE_CHANNEL_PUBLIC_URL`；未配置时使用面板当前访问地址。
- 独立端口的实际端口、绑定地址、可达范围、绑定状态和示例地址。
- 未绑定、监听关闭、端口冲突、需要重启 Web 等状态；这些状态与实际监听事实分别展示。
- 健康检查、会话列表、消息读取和复合游标分页示例。示例只使用占位符 Token，不嵌入真实秘密。

关闭凭据弹窗后不再显示，请立即保存；可在通道详情页轮换。轮换同样先显示一次性凭据，剪贴板受限时可手动选中文本。

## 端口与 API

### 默认接入：共享 Web 主端口

新建通道默认勾选「在主端口共享只读 API」，不会自动分配独立端口。原有客户端显式传入 `api_port` 且省略 `share_main_port` 时，继续只使用独立端口。调用方使用：

```text
GET {主端口}/api/channel/v1/health
GET {主端口}/api/channel/v1/sources
GET {主端口}/api/channel/v1/messages?conversation_id=<id>&limit=50
```

- 主入口地址优先使用 `ARCHIVE_CHANNEL_PUBLIC_URL`；未配置时面板使用当前访问地址（同源），不根据请求头猜测地址。
- 主端口的 `/sources` 直接返回会话数组。
- 关闭共享时，服务端会分配独立端口（也可显式指定）；编辑页要求至少保留一种接入方式。

### 按需接入：独立端口

- 独立端口需要显式开启，可指定端口或留空自动分配；默认候选范围 `ARCHIVE_CHANNEL_PORT_START`–`ARCHIVE_CHANNEL_PORT_END`。
- 独立端口仍在 Web 启动时绑定。新增、修改或移除端口后，面板会显示「需重启 Web 后绑定」；移除端口时还会提示重启后释放原端口。重启后刷新详情确认状态。
- 默认绑定 `ARCHIVE_CHANNEL_BIND_HOST=127.0.0.1`，面板明确标注「仅服务器本机」。需要其他机器访问时由管理员调整绑定地址或反向代理。
- 通配监听（`0.0.0.0` / `::`）在示例中使用 `<服务器地址>` 占位符，不猜测宿主机公网地址。
- 端口被其他进程占用时显示「端口冲突」及错误；释放端口后重启 Web。
- 独立端口路径为 `/v1/*`，`/v1/sources` 返回 `{ "sources": [...] }` 对象。

示例地址以管理员配置和实际绑定为准：

```text
# 主端口（同上）
https://archive.example.test/api/channel/v1

# 独立端口，仅本机
http://127.0.0.1:8801/v1
```

### 调用顺序与分页

```powershell
$base = "https://archive.example.test/api/channel/v1"
$env:WECHAT_ARCHIVE_CHANNEL_TOKEN = "<YOUR_CHANNEL_TOKEN>"
$headers = @{ "X-Channel-Token" = $env:WECHAT_ARCHIVE_CHANNEL_TOKEN }

Invoke-RestMethod "$base/health" -Headers $headers
$sources = Invoke-RestMethod "$base/sources" -Headers $headers
$conversationId = $sources[0].conversation_id
$page = Invoke-RestMethod "$base/messages?conversation_id=$conversationId&limit=50" -Headers $headers

# 更早一页：同时带上上一页的 next_before_id 与 next_before_time
$cursorTime = [uri]::EscapeDataString($page.next_before_time)
Invoke-RestMethod "$base/messages?conversation_id=$conversationId&limit=50&before_id=$($page.next_before_id)&before_time=$cursorTime" -Headers $headers
```

```bash
export WECHAT_ARCHIVE_CHANNEL_TOKEN="<YOUR_CHANNEL_TOKEN>"
BASE="https://archive.example.test/api/channel/v1"
curl -sS -H "X-Channel-Token: $WECHAT_ARCHIVE_CHANNEL_TOKEN" "$BASE/health"
curl -sS -H "X-Channel-Token: $WECHAT_ARCHIVE_CHANNEL_TOKEN" "$BASE/sources"
curl -sS -H "X-Channel-Token: $WECHAT_ARCHIVE_CHANNEL_TOKEN" \
  "$BASE/messages?conversation_id=<CONVERSATION_ID>&limit=50"
```

分页使用 `(create_time, id)` 复合游标；响应返回 `next_before_time` 和 `next_before_id`。`before_time` 必须连同 `before_id` 一起提交并做 URL 编码，保留 `+08:00` 等时区偏移。

### 时间显示

- 概览、通道列表、通道详情和运行记录以通道时区的完整日期时刻为主；运行开始与日志精确到秒。
- 距当前不足 60 分钟时补充相对提示（刚刚 / N 分钟前 / N 分钟后），并随页面刷新。
- 停用且无下次时间显示「已暂停」；启用但没有计划时间显示「未排程」；计划时间已过显示「已到期」；排队中的运行显示「等待执行」和排队时间。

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

- 图片归档会按消息图片 MD5 扫描微信账号目录下的 `temp`（包括 `RWTemp`、`InputTemp` 等子目录），找到已落盘且内容匹配的图片后自动解码并归档。微信内预览若尚未生成本地图片文件，扫描器不会模拟点击或主动触发微信下载，面板会显示“本机未找到”。普通图片 CDN 字段目前也未验证为可下载地址。
- 当前不会主动下载语音、视频或文件原件，只保存消息文本、结构化元数据和媒体元数据。
- 原始 XML 和媒体凭据保存在 `message_raw`，只给管理员 API/基表；公开视图和通道 API 不暴露。
- 复制快照默认标记 `partial`。可在设置页切换是否接受复制方式，也可在数据库尚未保存该策略时用 `ARCHIVE_ALLOW_PARTIAL_SNAPSHOT` 设定默认值。接受复制方式不会忽略 WAL 覆盖范围无法验证、分片缺失或密钥缺失等错误。WAL 校验失败时日志会列出受影响分片并保留原游标，待分片恢复后继续同步。
- 第一版单账号、单 Worker、串行采集；表结构支持多账号，但 UI 暂只展示已发现账号。
- 新通道默认共享主端口且不分配独立端口；独立端口按需启用，仍在 Web 启动时绑定，修改端口后需要重启 Web。
- 微信源库仍由微信管理。Windows 下的临时解密快照位于运行账号的 `%LOCALAPPDATA%\WeChatArchive\snapshots`。Worker 复用未变化分片，退出时清理缓存，后续启动可清理已遗弃的工作目录。
- 新建通道的 PostgreSQL 登录按数据库区分。旧通道在轮换数据库密码时会得到新的登录名，现有客户端应更新连接凭据。通道的只读视图仍位于 `channel_<id>`。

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
