# 微信与中移办公聊天归档平台（WeChat & Mobile Office Archive）

单机聊天归档平台与本地命令行工具。微信客户端、移动办公客户端、PostgreSQL、FastAPI 服务、后台采集 Worker 与 Web 管理面板运行在同一台 Windows 主机上；其他设备或脚本可通过浏览器、通道只读 HTTP API 或 PostgreSQL 只读视图读取已归档内容。

> 后台 Worker 按已启用通道的白名单与排程采集，管理员也可在暂停排程时手动触发「立即抓取」。聊天数据与密钥在本机处理。请妥善保管 `.env`、`~/.wechat-cli/` 中的密钥文件，以及可选的移动办公凭据覆盖文件。

## 目录

- [核心能力](#核心能力)
- [部署（Windows 单机）](#部署windows-单机)
  - [1. 前置环境](#1-前置环境)
  - [2. 安装 Python、Node.js 与 PostgreSQL](#2-安装-pythonnodejs-与-postgresql)
  - [3. 创建业务数据库](#3-创建业务数据库)
  - [4. 复制并填写 .env](#4-复制并填写-env)
  - [5. 安装 CLI](#5-安装-cli)
  - [6. 初始化两个来源并用 CLI 验证](#6-初始化两个来源并用-cli-验证)
  - [7. 启动服务](#7-启动服务)
  - [8. 创建通道、同步白名单、立即抓取与定时采集](#8-创建通道同步白名单立即抓取与定时采集)
  - [9. 管理员密码](#9-管理员密码)
- [收藏通道、筛选与范围导出](#收藏通道筛选与范围导出)
- [只读接入与 API 调用](#只读接入与-api-调用)
- [命令行工具](#命令行工具)
- [图片归档与历史回填](#图片归档与历史回填)
- [数据边界与安全建议](#数据边界与安全建议)
- [更新与运维](#更新与运维)
- [测试与开发联调](#测试与开发联调)
- [故障排查](#故障排查)
- [许可证与上游归属](#许可证与上游归属)

---

## 核心能力

- **双来源账号**：微信账号由 `wechat-cli` 初始化本机数据库配置与密钥；移动办公账号由 `mobile-office-cli init` 自动探测数据目录、验证凭据并保存状态，读取时以 SQLCipher 只读句柄打开本机客户端数据库。通道绑定其中一个账号。
- **通道化白名单采集**：每个通道独立维护会话白名单、采集频率、允许时段、运行星期、通道时区与启停状态；首次与增量同步按来源分片、来源表、表代际、`local_id` 和 `server_id`（移动办公为来源字符串消息 ID）幂等去重。
- **任务排程与可观测性**：定时排程、手动「立即抓取」、暂停/恢复、运行记录与结构化运行日志；页面以通道时区的绝对时间为主展示，状态明确区分「已暂停 / 未排程 / 已到期 / 等待执行」。
- **在线归档阅读**：私聊/群聊分离的聊天气泡视图，虚拟列表、向上滚动自动加载更早一页、图片缩略图/原图预览与灯箱查看。
- **图片归档与历史回填**：微信支持本机附件解码和客户端辅助补采。移动办公优先使用本机缓存，缺少可用原图时由后台从 `d.andfx.net` 补取。两种来源均支持鉴权预览、原图下载和按通道暂停、继续回填。
- **分级只读接入**：单通道默认共享 Web 主端口（`/api/channel/v1`，`X-Channel-Token`），即建即用；按需开启独立监听端口（`/v1`）；每通道自动创建隔离的 PostgreSQL 只读角色与 `channel_<id>` Schema 视图，另有实例级只读角色 SQL 脚本；管理级全局只读接口 `/api/v1/reader`（`Authorization: Bearer`）。
- **告警与快照策略**：SMTP 失败告警（连续失败阈值、冷却时间、失败/部分成功触发；未配置 SMTP 时记录 `skipped` 事件，邮件仅含状态与错误摘要，不含聊天正文）；设置页可切换是否接受复制快照。

---

## 部署（Windows 单机）

以下步骤面向首次在 Windows 10/11 上部署的读者，按顺序执行即可完成从裸机到定时采集的全流程。

### 1. 前置环境

| 组件 | 要求 | 说明 |
|---|---|---|
| 操作系统 | Windows 10 / 11（64 位） | 启动脚本与微信密钥初始化针对 Windows 验证 |
| Python | Python 3.11（含 `py` 启动器） | `start.ps1` 用 `py -3.11` 创建 `.venv311`；仅使用 `wechat-cli` 时需 Python ≥ 3.10；移动办公读取要求 64 位 Python |
| Node.js / npm | Node.js 22 / npm 10 | 用于构建 `web/dist` 前端静态资源 |
| PostgreSQL | PostgreSQL 14+ | 需允许创建数据库、表、Schema、`pg_trgm` 扩展及按通道管理只读角色 |
| 微信客户端 | Windows 微信 4.x（已登录） | 密钥初始化已验证 `4.1.8.x` 系列 |
| 移动办公客户端 | 本机已安装并登录的移动办公 Windows 客户端 | 只读读取基线在 `2.3.2000` 客户端运行中的主机上验证；未部署移动办公时可跳过相关步骤 |
| 可选工具 | `ffmpeg` / `wxkey` | WXGF 图片转换与微信 4.x 动态图片密钥，详见[图片归档与历史回填](#图片归档与历史回填) |

微信初始化要求本机登录微信并在管理员 PowerShell 中运行；移动办公初始化运行 `mobile-office-cli init`，自动探测数据目录、使用随包 SQLCipher DLL 并逐账号验证凭据（见第 6 节）。移动办公凭据在读取时由本机账号目录名推导，不落盘；个别部署环境可用覆盖文件替换。

### 2. 安装 Python、Node.js 与 PostgreSQL

三者在官方安装包中均可默认选项安装；已装过的组件跳过即可。

1. **Python 3.11**：从 <https://www.python.org/downloads/windows/> 下载安装。安装器自带 `py` 启动器，安装完成后在 PowerShell 验证：

   ```powershell
   py -3.11 --version
   ```

2. **Node.js 22 LTS**：从 <https://nodejs.org/> 下载 LTS 安装包，验证：

   ```powershell
   node -v
   npm -v
   ```

3. **PostgreSQL 14+**：从 <https://www.postgresql.org/download/windows/> 指向的安装器（如 EDB）安装，记住安装时设置的超级用户密码。安装后验证：

   ```powershell
   psql --version
   ```

   `psql` 不在 PATH 时使用完整路径，如 `& "C:\Program Files\PostgreSQL\16\bin\psql.exe" --version`。

### 3. 创建业务数据库

用超级用户连接本机实例并创建业务库（运行后端集成测试时一并创建测试库）：

```sql
CREATE DATABASE wechat_message;
-- 可选：运行 tests/archive 集成测试时使用
CREATE DATABASE wechat_message_test;
```

权限说明：

- 首次迁移会自动执行 `CREATE EXTENSION IF NOT EXISTS pg_trgm`。
- 创建/删除/轮换通道时，后端会在目标库中创建 `channel_<id>` Schema 并管理该通道的只读登录角色（`CREATE ROLE` / `ALTER ROLE` / `DROP ROLE` 及必要时终止旧会话）。`.env` 中 `DATABASE_URL` 使用的数据库账号需要相应权限：本机单机部署直接使用 `postgres`，或使用具备 `CREATEROLE` 且已预装 `pg_trgm` 的专用管理角色。
- 请勿将 `DATABASE_URL` 的管理账号交给外部只读程序。外部读取使用每通道自动生成的只读角色或只读 HTTP API。

### 4. 复制并填写 .env

在项目根目录复制 [`.env.example`](.env.example) 为 `.env`：

```powershell
cd D:\path\to\wechat-mobile-office-archive
copy .env.example .env
```

至少替换所有含 `CHANGE_ME` 的占位符。后端启动校验会拒绝保留 `CHANGE_ME` 的 `DATABASE_URL` / `ARCHIVE_SECRET_KEY`，并拒绝弱口令 `ARCHIVE_ADMIN_PASSWORD`：

- `DATABASE_URL`：使用 `postgresql+psycopg://` 前缀，例如 `postgresql+psycopg://postgres:<YOUR_PG_PASSWORD>@127.0.0.1:5432/wechat_message`
- `ARCHIVE_SECRET_KEY`：至少 32 个字符且包含至少 8 种不同字符。可用 PowerShell 生成随机十六进制串：

  ```powershell
  -join ((1..32) | ForEach-Object { '{0:x2}' -f (Get-Random -Max 256) })
  ```

- `ARCHIVE_ADMIN_USERNAME` / `ARCHIVE_ADMIN_PASSWORD`：管理员账号及初始密码。密码至少 8 个字符、最多 72 个 UTF-8 字节，避免使用 `password` / `admin` / `admin123` / `12345678`。

关键配置项一览：

| 变量 | 默认值 / 示例 | 说明 |
|---|---|---|
| `DATABASE_URL` | `postgresql+psycopg://postgres:<PASS>@127.0.0.1:5432/wechat_message` | 必填，业务 PostgreSQL 连接串 |
| `TEST_DATABASE_URL` | `postgresql+psycopg://postgres:<PASS>@127.0.0.1:5432/wechat_message_test` | 可选，供 `pytest tests/archive` 使用 |
| `ARCHIVE_SECRET_KEY` | 至少 32 字符随机密钥 | 必填，用于会话签名、SMTP/通道 DB 密码加密，并派生移动办公账号 ID |
| `ARCHIVE_ADMIN_USERNAME` | `admin` | 首次启动创建的管理员用户名 |
| `ARCHIVE_ADMIN_PASSWORD` | 至少 8 个字符、最多 72 个 UTF-8 字节 | 必填，首次启动使用。修改值后重启可重置管理员密码 |
| `ARCHIVE_HOST` / `ARCHIVE_PORT` | `127.0.0.1` / `8787` | Web 与主端口 API 监听地址及端口（不可落在通道端口范围内） |
| `ARCHIVE_CHANNEL_PORT_START` / `END` | `8801` / `8899` | 独立端口自动分配范围 |
| `ARCHIVE_ENABLE_CHANNEL_PORTS` | `1` | 是否在 Web 启动时绑定各通道配置的独立端口（`0` 关闭） |
| `ARCHIVE_CHANNEL_BIND_HOST` | `127.0.0.1` | 通道独立端口绑定地址，默认仅限服务器本机 |
| `ARCHIVE_CHANNEL_PUBLIC_URL` | 留空（示例 `https://archive.example.test`） | 主端口对外访问基址（仅 `http(s)`，不可含凭据、查询参数或片段）；留空时面板使用当前浏览器 origin |
| `ARCHIVE_CHANNEL_PUBLIC_HOST` | 留空 | 独立端口对外展示的主机名或 IP；留空时按绑定地址展示，通配监听（`0.0.0.0` / `::`）显示 `<服务器地址>` 占位符 |
| `ARCHIVE_CHANNEL_PUBLIC_SCHEME` | `http` | 配置 `ARCHIVE_CHANNEL_PUBLIC_HOST` 时独立端口示例使用的协议（`http` 或 `https`）；直连监听器本身为 HTTP |
| `ARCHIVE_COOKIE_SECURE` | `0` | 是否给管理员会话 Cookie 启用 `Secure` 标志；经 HTTPS 反代访问时建议设为 `1` |
| `ARCHIVE_TIMEZONE` | `Asia/Shanghai` | 默认时区 |
| `ARCHIVE_LOG_LEVEL` | `INFO` | 日志级别（日志默认输出到 `.runtime\logs\archive.log`，可用 `ARCHIVE_LOG_DIR` 覆盖） |
| `ARCHIVE_ALLOW_PARTIAL_SNAPSHOT` | `0` | 设置页尚未保存快照策略时的回退默认值；设置页保存后以数据库配置为准 |
| `WECHAT_CLI_HOME` | `~/.wechat-cli` | 归档服务扫描微信 CLI 配置的目录 |
| `MOBILE_OFFICE_DATA_DIR` | 留空 | 移动办公数据根目录；默认取 `mobile-office-cli init` 状态文件，未初始化时自动探测，见第 6 节 |
| `MOBILE_OFFICE_SQLCIPHER_DLL` | 留空 | x64 SQLCipher DLL 路径；默认取 init 状态文件，再回落到随包 DLL（`wechat_mobile_office_archive/mobile_office/bin/e_sqlcipher_x64.dll`） |
| `MOBILE_OFFICE_KEYS_FILE` | 留空 | 可选覆盖文件（UTF-8 JSON，键为移动办公不透明账号 ID，值为该账号的 SQLCipher 凭据）；仅当推导凭据打不开账号时使用 |
| `ARCHIVE_MEDIA_DIR` | Windows 默认 `%LOCALAPPDATA%\WeChatArchive\media` | 归档图片落盘目录；请勿指向临时快照目录或 `web/dist` |
| `ARCHIVE_MAX_IMAGE_BYTES` | `52428800`（50 MiB） | 单张图片解码与落盘上限，允许范围 1 MiB–500 MiB |
| `ARCHIVE_MAX_MESSAGES_PER_RUN` | 留空 | 开发/联调时限制单会话本轮扫描条数；生产请留空 |
| `ARCHIVE_SHARD_FILTER` | 留空 | 开发/联调时仅处理指定分片（如 `message_6.db`，支持逗号分隔）；生产请留空 |

### 5. 安装 CLI

两种方式任选其一。

**方式 A（推荐，部署平台时使用）**：在项目目录运行 [start.ps1](start.ps1) 的准备模式。它会创建 `.venv311`、安装 Python 依赖、构建前端并升级数据库，然后停止（不启动服务）：

```powershell
.\start.ps1 -PrepareOnly
```

**方式 B（仅准备命令行环境）**：手动创建虚拟环境并安装：

```powershell
py -3.11 -m venv .venv311
.\.venv311\Scripts\python.exe -m pip install -e .
```

安装完成后，`.venv311\Scripts\` 下有三个入口：

| 入口 | 用途 |
|---|---|
| `wechat-cli` | 微信数据查询与导出（也负责微信来源初始化） |
| `wechat-mobile-office-archive` | 平台进程：Web + 采集 Worker（`db upgrade` 数据库升级） |
| `mobile-office-cli` | 移动办公只读查询（`init` 也负责移动办公来源初始化） |

仅使用 `wechat-cli`（不部署平台）时，安装 `pip install -e .` 即可，无需 `server` 附加依赖。

`.env` 寻址差别（影响 `mobile-office-cli` 与平台）：

- 平台命令 `wechat-mobile-office-archive` 始终读取项目根目录的 `.env`。
- `mobile-office-cli` 以模块入口（本仓库可编辑安装的 `.venv311` 脚本或 `python -m wechat_mobile_office_archive.mobile_office`）运行时，读取项目根目录的 `.env`；以 PyInstaller 打包的独立 EXE（如 `.artifacts/dist/mobile-office-cli/mobile-office-cli.exe` 或 [wechat-mobile-office-archive-dist](wechat-mobile-office-archive-dist) 中的版本）运行时，读取 EXE 同目录下的 `.env`。
- 两种入口下，系统中已设置的同名环境变量优先于 `.env`。
- `wechat-cli` 读取 `~/.wechat-cli` 状态目录，不读取 `.env`。

### 6. 初始化两个来源并用 CLI 验证

平台采集前，先初始化需要接入的来源，再用对应的 CLI 验证。

#### 微信来源

后台 Worker 与 Web 面板依赖 `wechat-cli init` 保存的本机微信数据库配置与密钥。

1. 启动并登录 Windows PC 版微信。
2. 以**管理员身份**打开 PowerShell，在项目目录执行初始化：

   ```powershell
   # 自动检测本机微信数据目录（单账号）
   .\.venv311\Scripts\wechat-cli.exe init
   ```

3. 若本机微信数据目录被重定向或自动识别失败，显式传入新版微信的 `db_storage` 目录（勿传入 `xwechat_files` 上级目录，勿与旧版 `WeChat Files` 混用）：

   ```powershell
   .\.venv311\Scripts\wechat-cli.exe init --db-dir "D:\Documents\xwechat_files\<wxid>\db_storage"
   ```

4. 常用变体：

   ```powershell
   # 密钥失效或更换账号后强制重新提取
   .\.venv311\Scripts\wechat-cli.exe init --force --db-dir "D:\Documents\xwechat_files\<wxid>\db_storage"

   # Windows 多账号模式：按账号分别保存配置与密钥到 ~/.wechat-cli/accounts/<wxid>/
   .\.venv311\Scripts\wechat-cli.exe init --all
   ```

5. 初始化成功后，CLI 将配置写到当前 Windows 用户的 `~/.wechat-cli`。归档服务默认在同一路径发现账号。如果服务使用其他 Windows 账号运行，在项目 `.env` 中将 `WECHAT_CLI_HOME` 指向存有配置的目录，并确认服务账号有读取权限。运行以下命令验证会话列表。

   ```powershell
   .\.venv311\Scripts\wechat-cli.exe sessions --limit 5
   ```

> 在 macOS/Linux 上仅使用 CLI：`python3 -m venv .venv && ./.venv/bin/python -m pip install -e .` 后运行 `sudo ./.venv/bin/wechat-cli init`；macOS 需先为终端授予「完全磁盘访问权限」。

#### 移动办公来源

移动办公读取只使用 SQLCipher 只读句柄打开本机客户端数据库。先区分两个目录：

- **客户端安装目录**：移动办公程序自身的安装位置。不要把它配置为数据目录。
- **数据目录（数据根目录）**：客户端存放账号数据的目录。根目录下每个账号一个子目录，子目录内包含 `sqlite\DataBases_msg.db` 与 `DataBases_group.db`。`MOBILE_OFFICE_DATA_DIR` 应指向这个根目录，指向单个账号子目录或客户端安装目录都会导致账号发现失败。

先运行 `mobile-office-cli init` 完成初始化。它会自动探测数据目录、使用随包 SQLCipher DLL（`wechat_mobile_office_archive/mobile_office/bin/e_sqlcipher_x64.dll`，pip 安装与 PyInstaller 打包都会带入），逐账号推导凭据并实际开库验证，然后把结果写入 `~/.wechat-cli/mobile-office.json`（记录数据目录与 DLL 路径，不含凭据；打包运行时随包 DLL 由程序自行解析）：

```powershell
.\.venv311\Scripts\mobile-office-cli.exe init
```

输出包含数据目录、DLL 路径、状态文件位置、账号总数与每个账号的验证结果。验证通过后即可直接运行 `accounts`、`sessions`、`history`，无需再配置 `.env`：

```powershell
.\.venv311\Scripts\mobile-office-cli.exe accounts

$accountId = '<ACCOUNT_ID>'
.\.venv311\Scripts\mobile-office-cli.exe sessions --account $accountId

$groupId = '<GROUP_ID>'
.\.venv311\Scripts\mobile-office-cli.exe history --account $accountId --group $groupId --after-local-id 0 --limit 100
```

三项环境变量都是可选覆盖，优先级为：环境变量 > init 状态文件 > 自动探测 / 随包 DLL。

| 变量 | 默认值 / 触发条件 |
|---|---|
| `MOBILE_OFFICE_DATA_DIR` | 默认取 init 状态文件，未初始化时按常见位置自动探测（例如 `<盘>:\*\Documents\yidongbangong`）；自动探测不符合实际部署时用 `init --data-dir` 或本变量覆盖 |
| `MOBILE_OFFICE_SQLCIPHER_DLL` | 默认取 init 状态文件，再回落到随包 DLL；加载器校验它是 x64 PE 文件且 Python 为 64 位运行时。需换用其他 DLL 时用 `init --dll` 或本变量覆盖 |
| `MOBILE_OFFICE_KEYS_FILE` | 无默认值，正常情况不需要。凭据默认由账号目录名推导并在读取时验证，不落盘、不写日志，也不进入只读 API 或导出结果；仅当推导打不开某个账号（例如部署环境另行下发了凭据）时，用本变量指向覆盖文件。文件为 UTF-8 JSON，键为 `mobile-office-cli accounts` 返回的不透明账号 ID，值为该账号的 SQLCipher 凭据（字符串） |

说明：

- 账号 ID 使用 `ARCHIVE_SECRET_KEY` 生成。CLI 和服务须使用同一密钥。本人消息的 `is_self` 为 `true`。
- `init` 会复用已保存的状态；数据目录或 DLL 变化后用 `--force` 强制重新探测，探测或验证失败时用 `--data-dir`、`--dll` 显式指定。数据目录下没有账号、DLL 无效或 `ARCHIVE_SECRET_KEY` 未配置时，`init` 直接报错退出且不写状态文件。
- `init` 中存在推导凭据打不开的账号时，会逐个标记失败原因并返回退出码 `2`；此时配置 `MOBILE_OFFICE_KEYS_FILE` 覆盖后重试。
- `sessions` 中 `has_local_messages` 为 `false` 表示该群尚无本地消息表，属于正常状态。
- `history` 按 `local_id` 正序分页，响应包含 `items`、`has_more`、`next_after_local_id`、`scanned`；把 `next_after_local_id` 传给下一次的 `--after-local-id` 即可继续翻页。
- 更换 `ARCHIVE_SECRET_KEY` 会使已有账号 ID 全部变化；配置了 `MOBILE_OFFICE_KEYS_FILE` 时其键需同步更新。
- 平台 Worker 与 Web 面板读取同一状态文件，不配置上述三项也能发现移动办公账号；初始化或修改状态文件后重启服务生效。

当前版本的 CLI 分页及 Worker 入库已通过合成 SQLCipher 数据验证。目标主机上的 `2.3.2000` 客户端此前完成了正式库只读抽样，正式库的端到端归档仍待验收。

### 7. 启动服务

在服务器本机或远程桌面的 PowerShell 中运行 [start.ps1](start.ps1)。脚本准备依赖、构建前端并升级数据库，随后在后台启动 Web 和采集 Worker。提示服务就绪后即可关闭当前终端。

```powershell
.\start.ps1
```

| 命令 | 行为 |
|---|---|
| `.\start.ps1` | 构建前端、升级数据库并后台启动 |
| `.\start.ps1 -SkipFrontendBuild` | 直接复用 `web\dist`，升级数据库并后台启动 |
| `.\start.ps1 -Restart` | 停止后台服务，复用 `web\dist` 并后台启动 |
| `.\start.ps1 -RebuildFrontend` | 先在临时目录构建前端，成功后停止旧服务并后台启动新版 |
| `.\start.ps1 -Stop` | 停止当前目录及相邻旧项目目录中由脚本管理的后台服务和 Worker |
| `.\start.ps1 -Status` | 查看后台服务状态和日志位置 |
| `.\start.ps1 -PrepareOnly` | 只准备依赖、构建前端和升级数据库 |

[start.bat](start.bat) 接受同样的参数。首次部署请构建前端，或先放入已有的 `web\dist` 产物再使用 `-SkipFrontendBuild`。启动失败时查看 `.runtime\service\stderr.log`，日常归档日志默认在 `.runtime\logs\archive.log`。旧版在前台运行的实例需先在原窗口按 `Ctrl+C` 退出，之后由 `-Stop` 管理。

服务就绪检查（无需认证）：

- `GET http://127.0.0.1:8787/healthz`：检查数据库连通性。
- `GET http://127.0.0.1:8787/readyz`：检查数据库迁移 Schema 是否就绪。

### 8. 创建通道、同步白名单、立即抓取与定时采集

1. 浏览器打开 `http://127.0.0.1:8787`，用 `.env` 中设置的 `ARCHIVE_ADMIN_USERNAME` / `ARCHIVE_ADMIN_PASSWORD` 登录。
2. 点击左侧「新建通道」（或进入「通道目录」→「新建通道」），填写通道名称。
3. 选择账号来源与账号。账号列表按来源分组：「所属微信账号」来自 `wechat-cli init`，「移动办公账号」来自 `mobile-office-cli init` 的状态文件。列表未出现对应账号时，先完成第 6 节的初始化并重启服务。编辑现有通道时来源与账号不可更改。
4. 同步白名单：
   - 微信通道：在「会话白名单」卡片点击「同步联系人」，从本机微信库拉取最新的私聊与群聊列表，按「全部 / 群聊 / 私聊」筛选后勾选需要归档的会话。
   - 移动办公通道：在「群聊白名单」卡片点击「同步群聊」，从本机移动办公库刷新群列表；白名单只包含群聊，可按群名称或群 ID 搜索。
5. 配置「抓取排程」：设置采集频率（分钟）、通道时区、允许时段（留空表示全天）和运行星期；按需开启「启用定时采集」开关（未开启时仅支持手动「立即抓取」）。

   同一账号在同一轮轮询中已到期的自动任务会合并，单批最多 8 个通道。批次共享快照，白名单重叠的会话只扫描一次。各通道仍单独显示运行结果，重叠会话的新增量可能计入多个通道。间隔从本次采集结束后开始计算，实际启动间隔还会包含执行和排队时间。
6. 配置「只读 API 接入方式」：默认勾选「在 Web 主端口共享只读 API（推荐）」；需要按端口隔离时再开启「启用独立监听端口（按需）」。
7. 点击「创建通道并生成凭据」。弹窗会一次性展示：

   - 通道只读 API Token（`wac_...`，主端口共享与独立端口共用，请求头为 `X-Channel-Token`）；
   - 通道专属 PostgreSQL 只读角色名与密码（只读 `channel_<id>` Schema）。

   关闭凭据弹窗后不再回显明文，请立即妥善保存；剪贴板不可用时可直接选中文本手动复制。后续可在通道详情顶部「凭据」菜单分别轮换 API Token 或 PG 只读密码。
8. 进入通道详情页，点击顶部「立即抓取」验证首次采集，然后在三个标签页中查看结果：

   - 「归档阅读」：按会话浏览聊天记录、查看图片与状态卡片、展开顶部「图片回填」工具栏。移动办公通道支持图片、撤回和群成员变更，其他媒体显示类型占位。
   - 「运行记录」：查看历次抓取耗时、新增/跳过条数、状态与结构化运行日志。
   - 「API 接入」：查看主端口/独立端口实际状态与可复制的占位符调用示例。
9. 在左侧「系统设置」中配置「邮件告警」「快照策略」「API 令牌」「只读接入说明」与「外观与配色」。

### 9. 管理员密码

- 已登录时，打开「系统设置 → 账号安全」，输入当前密码并确认新密码。保存后该账号的现有登录会话全部失效，请用新密码重新登录。
- 忘记密码时，将 `.env` 的 `ARCHIVE_ADMIN_PASSWORD` 改成一个新值，再重启服务。启动会应用变更并使旧会话失效。若同名系统环境变量也已设置，以系统环境变量为准。
- 通过面板修改密码后，启动配置中的密码值保持原样即可；之后正常重启，仍使用面板设置的密码。

---

## 收藏通道、筛选与范围导出

- 在通道目录或工作台点击星标。收藏随管理员账号保存，总览与通道目录将已收藏通道排在最上面。
- 在聊天页打开「筛选归档」，按关键词、发送者用户名、消息类型和时间筛选该会话的已归档消息。向上翻页时继续使用相同筛选条件。
- 在通道工作台打开「范围导出」，选中白名单会话并填写筛选条件。预览匹配条数后，可下载 CSV、JSON 或离线 HTML。勾选「附带可用归档原图」后，ZIP 包含所选数据文件、可用原图及媒体清单。
- 单次导出最多选 100 个会话、10,000 条消息。数据文件上限为 32 MiB，原图合计上限为 500 MiB。超过上限时缩小会话或时间范围后重试。
- CLI 侧的 Markdown/TXT/HTML 导出见[命令行工具](#命令行工具)。

---

## 只读接入与 API 调用

在 Web 面板中查看和获取接入信息的位置：

- **单通道 HTTP 与 PostgreSQL 接入**：进入对应通道的「通道详情 → API 接入」查看主端口共享/独立端口状态、Base URL、只读角色/Schema 及可直接复制的占位符示例；轮换通道 Token 或 PostgreSQL 密码请点击通道详情右上角工具栏的「凭据」菜单。
- **管理级只读令牌（Bearer Token）**：进入左侧「系统设置 → API 令牌」创建或撤销令牌，并在「系统设置 → 只读接入说明」查看汇总只读片段。

### 入口一览

| 入口 | 路径前缀 | 认证方式 | `/sources` 返回格式 | 是否提供可下载媒体 URL | 适用场景 |
|---|---|---|---|---|---|
| **主端口通道 API**（推荐） | `/api/channel/v1` | `X-Channel-Token` | JSON 数组 `[...]` | 是（`/api/channel/v1/media/{id}`） | 默认启用，无需额外开端口，按通道白名单严格隔离 |
| **独立端口通道 API** | `/v1`（独立端口如 `8801`） | `X-Channel-Token` | JSON 对象 `{"sources": [...]}` | 是（`/v1/media/{id}`） | 需防火墙按端口隔离时按需开启，变更端口需重启 Web |
| **全局只读 Reader API** | `/api/v1/reader` | `Authorization: Bearer <API_TOKEN>` | `/sources?channel_id=<cid>` 返回 JSON 数组（另提供 `/channels`） | 否（不返回媒体 URL，无媒体下载路由） | 跨通道汇总读取文本/结构化消息 |
| **管理 API** | `/api/v1` | `wa_session` Cookie（写操作需叠加 `wa_csrf` + `X-CSRF-Token` + 同源 `Origin`） | `/channels/{id}/sources`（数组） | 是（`/api/v1/channels/{id}/media/{id}`） | Web 面板与管理员自动化运维 |

> **媒体 URL 说明**
> - 只有支持的入口（主端口 `/api/channel/v1/messages`、独立端口 `/v1/messages`、管理端 `/api/v1/channels/{id}/messages`）会在每条图片消息的 `media[]` 中返回实际可下载的 `url`（以及原图对应的 `thumbnail_url`）。`/api/v1/reader/messages` 不填充媒体下载 URL。
> - 通道消息接口返回的 `media[].url` 是以根目录 `/` 起始的绝对路径（主端口如 `/api/channel/v1/media/42`，独立端口如 `/v1/media/42`）。客户端必须将其按服务 origin（协议 + 主机 + 端口）解析，不要直接拼在 `/api/channel/v1` 或 `/v1` 后面（否则会出现重复前缀），下载时需附带同一个 `X-Channel-Token`。
> - 仅当图片在磁盘上存在且状态对应有效资产时 `media[].url` 才非 `null`；响应带 `ETag`、`X-Content-Type-Options: nosniff`、`Cache-Control: private, no-cache, must-revalidate`，支持通过 `If-None-Match` 命中 `304 Not Modified`。每次复核授权可防止已变更的通道规则继续通过缓存访问旧图片。
> - 移动办公图片使用相同的通道媒体地址和鉴权规则。未取得原图时，若有本机缩略图，响应仍可提供缩略图地址。
> - 每条 `media[]` 带 `source`：`local` 表示本机校验通过的原图/缩略图，`cdn` 表示从厂商 CDN 补取、未能与消息 `fileHash` 对齐的非原图；工作台据此显示「非原图」标记。

### 1. 主端口通道只读 API（`/api/channel/v1`，推荐）

新建通道默认勾选「在 Web 主端口共享只读 API」，即建即用，无需重启 Web。若经反向代理公开，建议在 `.env` 配置 `ARCHIVE_CHANNEL_PUBLIC_URL`（例如 `https://archive.example.test`）；未配置时「通道详情 → API 接入」使用浏览器当前访问地址。

端点一览（全部要求 `X-Channel-Token` 请求头，且通道已开启 `share_main_port`）：

- `GET /api/channel/v1/health`：返回 `{"status": "ok", "channel_id": 1, "name": "..."}`
- `GET /api/channel/v1/sources`：直接返回白名单会话数组 `[{"conversation_id": 42, "last_known_name": "工单联调群", "username": "12345678901@chatroom"}]`。`username` 是微信原始会话标识。
- `GET /api/channel/v1/messages?conversation_id=<id>&limit=50[&before_id=<id>&before_time=<iso8601>]`：`limit` 范围 `1..200`，使用 `(create_time, id)` 复合游标向前翻页，返回 `messages`、`has_more`、`next_before_id`、`next_before_time`。每条消息带 `source_db`（相对库路径）、`local_id`（源库整数 ID）和 `server_id`（字符串或 `null`）。
- `GET /api/channel/v1/media/{media_id}`：鉴权下载白名单内消息的已归档图片（使用上一接口返回的 `media[].url`）。

消息接口可追加 `content_regex` 临时筛选。它使用 PostgreSQL 不区分大小写的正则语法，最长 512 个 Unicode 字符，并与 `q`、`sender_username`、`base_type`、`start_time`、`end_time` 和通道规则按 AND 组合。`start_time` 为含边界，`end_time` 为不含边界。非法语法返回 HTTP 422，查询超过 2 秒返回 HTTP 504。参数值必须按 URL 规则编码。

```powershell
# 例如只取正文含工单号的消息，并保持同一筛选条件翻页
# $base 与 $headers 的赋值见下方 PowerShell 示例
$pattern = [uri]::EscapeDataString('工单-[0-9]{4,}')
$page = Invoke-RestMethod `
  "$base/messages?conversation_id=$conversationId&limit=50&content_regex=$pattern" `
  -Headers $headers
```

通道编辑页可另存一条可选的「消息可见性规则」。关闭时仅保存规则供后续使用，不影响结果。开启后，网页阅读器、HTTP API、导出、媒体下载和该通道 PostgreSQL 只读视图仅显示匹配 `content_text` 的消息。规则不改变采集范围，所有白名单消息仍会归档。关闭规则后历史消息无需重新抓取即可恢复可见。请求级 `content_regex` 只能进一步缩小该通道可见范围。

每通道 PostgreSQL 只读视图使用与 HTTP 接口相同的规则。对直接 SQL 查询，可在每个连接或事务执行前设置语句超时，限制复杂正则的最长运行时间：

```sql
SET statement_timeout = '2s';
SELECT message_id, create_time, content_text
FROM channel_1.v_messages
WHERE content_text ~* '工单-[0-9]{4,}'
ORDER BY create_time DESC
LIMIT 50;
```

#### 工单服务沿用旧 CLI 去重键

用 `/sources` 返回的会话 `username` 拼接旧键。`sender_username` 是发言人账号。先根据 `conversation_id` 调用 `/messages`，下例只展示与去重有关的消息字段。

```json
{
  "messages": [
    {"id": 501, "server_id": "7345678901234567890", "source_db": "message/message_0.db", "local_id": 681},
    {"id": 502, "server_id": null, "source_db": "message/message_0.db", "local_id": 682}
  ],
  "has_more": false,
  "next_before_id": null,
  "next_before_time": null
}
```

- 有效的正数 `server_id` 使用 `wechat:12345678901@chatroom:server:7345678901234567890`。直接使用 ID 字符串，避免大整数精度损失。
- `server_id` 为 `null` 或 `"0"` 时使用 `wechat:12345678901@chatroom:local:message/message_0.db:682`。

切换前，在同一微信账号的共同标准消息分片上，用同一批消息核对 API 键和旧 CLI 键。`source_db` 与 `local_id` 来自归档消息保存的主来源。消息后续补上 `server_id`、跨分片合并或分片重建时，应单独对照旧 SQLite 的记录。

#### PowerShell 示例（健康检查、会话、复合游标分页、授权媒体下载）

```powershell
# 服务 origin：本机默认 http://127.0.0.1:8787；反代场景替换为 ARCHIVE_CHANNEL_PUBLIC_URL
$origin = "http://127.0.0.1:8787"
$base = "$origin/api/channel/v1"
$env:WECHAT_ARCHIVE_CHANNEL_TOKEN = "<YOUR_CHANNEL_TOKEN>"
$headers = @{ "X-Channel-Token" = $env:WECHAT_ARCHIVE_CHANNEL_TOKEN }

# 1. 健康检查
Invoke-RestMethod "$base/health" -Headers $headers

# 2. 获取白名单会话列表（主端口直接返回数组）
$sources = Invoke-RestMethod "$base/sources" -Headers $headers
if (-not $sources) { throw "此通道没有可读取的会话" }
$conversationId = $sources[0].conversation_id

# 3. 读取最新一页消息
$page = Invoke-RestMethod "$base/messages?conversation_id=$conversationId&limit=50" -Headers $headers
$page.messages

# 4. 读取更早一页：同时提交 next_before_id 与 URL 编码后的 next_before_time（保留 +08:00 等时区偏移）
if ($page.has_more) {
    $cursorTime = [uri]::EscapeDataString($page.next_before_time)
    $older = Invoke-RestMethod `
        "$base/messages?conversation_id=$conversationId&limit=50&before_id=$($page.next_before_id)&before_time=$cursorTime" `
        -Headers $headers
}

# 5. 授权媒体下载：取通道消息返回的 media[].url（如 /api/channel/v1/media/42），按服务 origin 解析
$mediaItem = $page.messages | ForEach-Object { $_.media } | Where-Object { $_.url } | Select-Object -First 1
if ($mediaItem) {
    $mediaUri = [uri]::new([uri]$origin, $mediaItem.url)
    Invoke-WebRequest $mediaUri -Headers $headers -OutFile ".\sample-media.bin"
}
```

#### curl（Bash）示例

```bash
export WECHAT_ARCHIVE_CHANNEL_TOKEN="<YOUR_CHANNEL_TOKEN>"
ORIGIN="https://archive.example.test"   # 本机调试可用 http://127.0.0.1:8787
BASE="${ORIGIN}/api/channel/v1"

# 1. 健康检查
curl -sS -H "X-Channel-Token: $WECHAT_ARCHIVE_CHANNEL_TOKEN" "$BASE/health"

# 2. 获取白名单会话列表（主端口直接返回 JSON 数组）
curl -sS -H "X-Channel-Token: $WECHAT_ARCHIVE_CHANNEL_TOKEN" "$BASE/sources"

# 3. 读取最新一页消息（将 <CONVERSATION_ID> 替换为上一步返回的 conversation_id）
curl -sS -H "X-Channel-Token: $WECHAT_ARCHIVE_CHANNEL_TOKEN" \
  "$BASE/messages?conversation_id=<CONVERSATION_ID>&limit=50"

# 4. 复合游标翻更早一页（--data-urlencode 自动编码 +08:00 等时区偏移）
curl -sSG -H "X-Channel-Token: $WECHAT_ARCHIVE_CHANNEL_TOKEN" "$BASE/messages" \
  --data-urlencode "conversation_id=<CONVERSATION_ID>" \
  --data-urlencode "limit=50" \
  --data-urlencode "before_id=<NEXT_BEFORE_ID>" \
  --data-urlencode "before_time=<NEXT_BEFORE_TIME>"

# 5. 授权媒体下载（<MEDIA_URL_PATH> 取自消息响应中的 media[].url，例如 /api/channel/v1/media/42）
# 注意：以服务 ORIGIN 解析绝对路径，而非拼接到 BASE 后
curl -sS -H "X-Channel-Token: $WECHAT_ARCHIVE_CHANNEL_TOKEN" \
  "${ORIGIN}<MEDIA_URL_PATH>" -o sample-media.bin
```

### 2. 独立端口通道只读 API（`/v1`，按需开启）

- 在通道编辑页显式开启「启用独立监听端口（按需）」后，可指定端口号或留空从 `ARCHIVE_CHANNEL_PORT_START`–`ARCHIVE_CHANNEL_PORT_END` 自动分配。若关闭主端口共享，服务端会自动保留或分配独立端口（编辑页要求至少保留一种接入方式）。
- **生效时机**：独立端口在 **Web 启动时**绑定。新增、修改或移除独立端口后，面板会提示「需重启 Web 后绑定」（移除端口时会提示重启后释放原端口）；端口被占用时显示「端口冲突」；若 `.env` 中 `ARCHIVE_ENABLE_CHANNEL_PORTS=0`，状态显示「实例未开启独立端口监听」。
- **绑定与可达性**：默认 `ARCHIVE_CHANNEL_BIND_HOST=127.0.0.1`（仅服务器本机）；跨机器访问时由管理员调整绑定地址或配置反向代理，并可按需设置 `ARCHIVE_CHANNEL_PUBLIC_HOST` / `ARCHIVE_CHANNEL_PUBLIC_SCHEME`。
- **与主端口的差异**：路径前缀为 `/v1`（`/v1/health`、`/v1/sources`、`/v1/messages`、`/v1/media/{media_id}`），同样使用 `X-Channel-Token`；`GET /v1/sources` 返回对象 `{"sources": [...]}`；`GET /v1/messages` 返回的 `media[].url` 形如 `/v1/media/{media_id}`，须按独立端口的服务 origin（如 `http://127.0.0.1:8801`）解析。

```powershell
$origin = "http://127.0.0.1:8801"
$base = "$origin/v1"
$env:WECHAT_ARCHIVE_CHANNEL_TOKEN = "<YOUR_CHANNEL_TOKEN>"
$headers = @{ "X-Channel-Token" = $env:WECHAT_ARCHIVE_CHANNEL_TOKEN }

# 1. 健康检查
Invoke-RestMethod "$base/health" -Headers $headers

# 2. 获取会话列表（独立端口返回对象，会话数组位于 .sources 属性下）
$response = Invoke-RestMethod "$base/sources" -Headers $headers
if (-not $response.sources) { throw "此通道没有可读取的会话" }
$conversationId = $response.sources[0].conversation_id

# 3. 读取消息与复合游标翻页
$page = Invoke-RestMethod "$base/messages?conversation_id=$conversationId&limit=50" -Headers $headers
if ($page.has_more) {
    $cursorTime = [uri]::EscapeDataString($page.next_before_time)
    $older = Invoke-RestMethod `
        "$base/messages?conversation_id=$conversationId&limit=50&before_id=$($page.next_before_id)&before_time=$cursorTime" `
        -Headers $headers
}

# 4. 授权媒体下载：取消息响应的 media[].url（如 /v1/media/42），按独立端口 origin 解析
$mediaItem = $page.messages | ForEach-Object { $_.media } | Where-Object { $_.url } | Select-Object -First 1
if ($mediaItem) {
    $mediaUri = [uri]::new([uri]$origin, $mediaItem.url)
    Invoke-WebRequest $mediaUri -Headers $headers -OutFile ".\sample-media.bin"
}
```

### 3. 管理级只读 API（`/api/v1/reader`，`Authorization: Bearer`）

适用于需要跨多个通道汇总拉取文本/元数据消息的受控脚本。令牌（`wat_...`）在 Web 面板「系统设置 → API 令牌」创建（权限需包含 `read`，通过管理 API 创建时还可选限定单个 `channel_id`），可随时撤销。

支持端点：

- `GET /api/v1/reader/channels`：列出该令牌有权访问的通道（`id`、`name`、`enabled`、`api_port`）
- `GET /api/v1/reader/sources?channel_id=<cid>`：返回指定通道白名单内的会话数组（`conversation_id`、`last_known_name`）
- `GET /api/v1/reader/messages?channel_id=<cid>&conversation_id=<id>&limit=50[&before_id=<id>&before_time=<iso8601>]`：复合游标分页读取指定通道白名单内的消息

> 注意：`/api/v1/reader/messages` 不填充图片媒体下载 `url`，该前缀下也没有媒体二进制下载端点。需要授权下载归档图片时，使用上述单通道 API（`X-Channel-Token`）。

```bash
export WECHAT_ARCHIVE_READER_TOKEN="<YOUR_READER_BEARER_TOKEN>"
ORIGIN="http://127.0.0.1:8787"

# 1. 列出授权通道
curl -sS -H "Authorization: Bearer $WECHAT_ARCHIVE_READER_TOKEN" \
  "$ORIGIN/api/v1/reader/channels"

# 2. 获取指定通道的白名单会话列表
curl -sS -H "Authorization: Bearer $WECHAT_ARCHIVE_READER_TOKEN" \
  "$ORIGIN/api/v1/reader/sources?channel_id=<CHANNEL_ID>"

# 3. 按通道与会话读取消息（支持 before_id + URL 编码后的 before_time 复合游标）
curl -sSG -H "Authorization: Bearer $WECHAT_ARCHIVE_READER_TOKEN" \
  "$ORIGIN/api/v1/reader/messages" \
  --data-urlencode "channel_id=<CHANNEL_ID>" \
  --data-urlencode "conversation_id=<CONVERSATION_ID>" \
  --data-urlencode "limit=50"
```

### 4. 管理 API（`/api/v1/*`，Cookie + CSRF）

管理 API 供 Web 控制台及同源管理员脚本调用，安全机制如下：

- **登录**：`POST /api/v1/auth/login` 校验同源 `Origin` 请求头（必须与 `scheme://Host` 一致）与登录频率限制（单客户端 IP 每 5 分钟最多 5 次尝试）。成功后下发：
  - `wa_session`：签名会话 Cookie（`HttpOnly`、`SameSite=Lax`，有效期 8 小时；`ARCHIVE_COOKIE_SECURE=1` 时启用 `Secure`）；
  - `wa_csrf`：双提交 CSRF Cookie，并在响应 JSON 中同步返回 `csrf` 字段。
- **只读请求（`GET`）**：携带 `wa_session` Cookie 即可（例如 `/api/v1/auth/me`、`/api/v1/dashboard`、`/api/v1/channels`、`/api/v1/channels/{id}/messages`、`/api/v1/channels/{id}/media/{media_id}`、`/api/v1/runs/{run_id}/logs`）。
- **写操作（`POST` / `PUT` / `DELETE`）**：必须同时满足 Cookie 中带 `wa_session` 与 `wa_csrf`、请求头 `X-CSRF-Token` 与 `wa_csrf` 一致、同源 `Origin` 请求头（例如触发立即抓取 `/api/v1/channels/{id}/run`、启停图片回填 `/api/v1/channels/{id}/media-backfill/start|pause|resume`、轮换凭据、修改配置或退出登录 `/api/v1/auth/logout`）。

```bash
ORIGIN="http://127.0.0.1:8787"

# 1. 登录并保存 Cookie，同时从响应记录 csrf 字段
curl -sS -c cookies.txt \
  -H "Content-Type: application/json" \
  -H "Origin: $ORIGIN" \
  -d '{"username":"<ADMIN_USERNAME>","password":"<ADMIN_PASSWORD>"}' \
  "$ORIGIN/api/v1/auth/login"

# 2. 只读管理接口（携带会话 Cookie）
curl -sS -b cookies.txt "$ORIGIN/api/v1/channels"

# 3. 写操作示例：触发通道立即抓取（需同时带 Cookie、X-CSRF-Token 与同源 Origin）
curl -sS -X POST -b cookies.txt \
  -H "Origin: $ORIGIN" \
  -H "X-CSRF-Token: <CSRF_TOKEN_FROM_LOGIN>" \
  "$ORIGIN/api/v1/channels/<CHANNEL_ID>/run"
```

### 5. PostgreSQL 只读视图接入

#### 单通道隔离角色与视图（自动创建）

创建通道时，系统会自动创建：

- **专属 Schema**：`channel_<id>`
- **最小权限只读角色**：命名规则为 `wa_<当前数据库名SHA256前20位>_channel_<id>`（`NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT`，已撤销 `public` Schema 全部权限，仅授予 `USAGE ON SCHEMA channel_<id>` 与三张视图的 `SELECT` 权限）。新建通道的只读登录角色按数据库名隔离；旧版通道执行「轮换 PG 只读密码」时会分配新的带库哈希前缀的角色名并回收旧角色在当前库的权限，调用方需同步更新角色名与密码，视图仍位于 `channel_<id>`。

三张只读视图的实际字段（均只包含该通道当前白名单内的会话/消息，不暴露 `message_raw`、媒体密钥、SMTP 密码或 API Token）：

| 视图 | 字段列表 |
|---|---|
| `channel_<id>.v_sources` | `channel_id`, `conversation_id`, `username`, `display_name`, `kind`, `is_group`, `last_known_name`, `added_at` |
| `channel_<id>.v_messages` | `channel_id`, `conversation_id`, `username`, `conversation_display_name`, `message_id`, `server_id`, `create_time`, `sender_username`, `sender_display_name`, `is_self`, `msg_type`, `content_text`, `content_json`, `source_db` |
| `channel_<id>.v_message_media` | `channel_id`, `conversation_id`, `message_id`, `media_id`, `variant`, `status`, `error_summary`, `recovery_hint`, `mime_type`, `size_bytes`, `width`, `height`, `sha256`, `relative_path` |

#### SQL 只读查询示例

先在环境变量中配置只读连接串（勿在脚本或面板硬编码密码）：

```powershell
$env:ARCHIVE_READONLY_DATABASE_URL = "postgresql://<CHANNEL_DB_ROLE>:<CHANNEL_DB_PASSWORD>@127.0.0.1:5432/wechat_message"
```

```sql
-- 1. 查看该通道当前白名单会话
SELECT conversation_id, display_name, username, kind, is_group, added_at
FROM channel_<id>.v_sources
ORDER BY display_name;

-- 2. 按时间倒序读取最近 50 条消息
SELECT message_id, create_time, conversation_display_name, sender_display_name, is_self, msg_type, content_text
FROM channel_<id>.v_messages
ORDER BY create_time DESC, message_id DESC
LIMIT 50;

-- 3. 查询图片消息的媒体状态与本地文件引用（关联消息与媒体视图）
SELECT
    m.message_id,
    m.create_time,
    m.conversation_display_name,
    mm.media_id,
    mm.variant,
    mm.status,
    mm.mime_type,
    mm.size_bytes,
    mm.width,
    mm.height,
    mm.sha256,
    mm.relative_path,
    mm.error_summary,
    mm.recovery_hint
FROM channel_<id>.v_messages m
JOIN channel_<id>.v_message_media mm ON mm.message_id = m.message_id
ORDER BY m.create_time DESC, mm.media_id DESC
LIMIT 50;

-- 4. 仅筛选已落盘且存在实际本地文件引用的原图/缩略图记录
SELECT message_id, media_id, variant, mime_type, size_bytes, sha256, relative_path
FROM channel_<id>.v_message_media
WHERE status = 'available' AND relative_path IS NOT NULL
ORDER BY message_id DESC
LIMIT 50;
```

> **区分 SQL 中的本地引用与实际图片文件**
> - `channel_<id>.v_message_media` 通过 `LEFT JOIN media_assets` 生成，**PostgreSQL 中不保存图片二进制内容**。
> - `status <> 'available'`（例如 `not_downloaded`、`thumbnail_only`、`needs_image_key`、`needs_ffmpeg`、`decode_failed`、`too_large`）时，仅存在状态诊断记录，`mime_type` / `size_bytes` / `sha256` / `relative_path` 均为 `NULL`，磁盘上没有对应的原图文件。
> - `status = 'available'` 且 `relative_path IS NOT NULL` 时，`relative_path`（如 `ab/abcdef....jpeg`）只是相对于归档服务器 **`ARCHIVE_MEDIA_DIR` 根目录的本地路径引用**：
>   - 同机本机脚本在具备 `ARCHIVE_MEDIA_DIR` 文件读权限时，可将 `ARCHIVE_MEDIA_DIR` 与 `relative_path` 拼接读取实际文件；
>   - 远程数据库客户端无法通过 SQL 读取图片字节，须结合通道 HTTP API（使用 `X-Channel-Token` 请求消息接口返回的 `media[].url`，或按通道接入入口请求 `/api/channel/v1/media/<media_id>` / `/v1/media/<media_id>`）下载实际文件。

#### 可选：实例级只读角色与公共视图

`wechat-mobile-office-archive db upgrade` 会自动在 `public` Schema 刷新 [`sql/readonly_views.sql`](sql/readonly_views.sql)（包含 `v_channels`、`v_channel_sources`、`v_conversations`、`v_messages`）。需要创建跨通道实例级只读角色 `wechat_archive_reader` 时，先将 [`sql/readonly_role.sql`](sql/readonly_role.sql) 中的 `CHANGE_ME` 替换为强密码，再执行：

```powershell
psql "$env:DATABASE_URL" -f sql/readonly_views.sql
psql "$env:DATABASE_URL" -f sql/readonly_role.sql
```

### 共用筛选参数

主端口、独立端口、Reader 与管理面板的消息接口都可以组合以下筛选参数：

| 参数 | 用法 |
| --- | --- |
| `q` | 正文按字面包含关键词 |
| `sender_username` | 精确匹配发送者用户名 |
| `base_type` | 消息类型码，如 `1` 文本、`3` 图片、`34` 语音 |
| `start_time` / `end_time` | 带时区的 ISO 8601 时间。开始含边界，结束不含边界 |

翻页时保留同一组筛选参数，并将响应的 `next_before_id` 和 `next_before_time` 分别传给 `before_id` 和 `before_time`。

---

## 命令行工具

### wechat-cli（微信）

所有查询命令默认输出 JSON（适合脚本与 AI 工具读取），加 `--format text` 输出人类可读文本。

- 全局参数：`--version`、`--config PATH`（也可用环境变量 `WECHAT_CLI_CONFIG` 指定 `config.json`）。
- 时间参数格式：`YYYY-MM-DD`、`YYYY-MM-DD HH:MM`、`YYYY-MM-DD HH:MM:SS`。
- 完整说明随时可用 `wechat-cli <COMMAND> --help` 查看。

常用示例：

```powershell
# 查看最近 10 个会话
.\.venv311\Scripts\wechat-cli.exe sessions --limit 10

# 查看聊天记录（默认 JSON，含 message_records）
.\.venv311\Scripts\wechat-cli.exe history "张三" --limit 20
.\.venv311\Scripts\wechat-cli.exe history "项目群" --start-time "2026-04-01" --end-time "2026-04-30" --format text

# 查询聊天记录并解码本机图片附件
.\.venv311\Scripts\wechat-cli.exe history "张三" --limit 20 --media

# 搜索消息（--chat 可重复指定）
.\.venv311\Scripts\wechat-cli.exe search "截止日期" --limit 20
.\.venv311\Scripts\wechat-cli.exe search "报告" --chat "项目群" --type file
```

命令参考（与 `--help` 核对）：

| 命令 | 参数与用途 |
|---|---|
| `init` | `[--db-dir PATH] [--force] [--all]` — 初始化单账号或多账号，写入 `~/.wechat-cli/` |
| `sessions` | `[--limit N] [--format json\|text]` — 获取最近会话列表（默认 20 条） |
| `history CHAT_NAME` | `[--limit N] [--offset N] [--start-time T] [--end-time T] [--type text\|image\|voice\|video\|sticker\|location\|link\|file\|call\|system] [--media] [--format json\|text]` — 查询指定聊天消息记录（默认 50 条） |
| `search KEYWORD` | `[--chat CHAT]... [--start-time T] [--end-time T] [--limit N] [--offset N] [--type ...] [--format json\|text]` — 全局或限定聊天搜索（`--limit` 最大 500） |
| `contacts` | `[--query KEYWORD] [--detail NAME_OR_WXID] [--limit N] [--format json\|text]` — 搜索联系人或查看详情（匹配昵称、备注、wxid） |
| `members GROUP_NAME` | `[--format json\|text]` — 查看群聊成员列表（支持群名或 `@chatroom` ID） |
| `unread` | `[--limit N] [--format json\|text]` — 查看未读会话 |
| `new-messages` | `[--format json\|text]` — 获取自上次调用以来的增量新消息（状态保存在 `~/.wechat-cli/last_check.json`，删除即可重置） |
| `favorites` | `[--limit N] [--type text\|image\|article\|card\|video] [--query KEYWORD] [--format json\|text]` — 查看微信收藏 |
| `stats CHAT_NAME` | `[--start-time T] [--end-time T] [--format json\|text]` — 统计指定聊天数据 |
| `export CHAT_NAME` | `[--format markdown\|txt] [--output FILE] [--start-time T] [--end-time T] [--limit N]` — 导出单个聊天为 Markdown 或纯文本（默认输出到 stdout） |
| `export-html CHAT_NAME` | `[--output DIR] [--start-time T] [--end-time T] [--limit N]` — 导出单个聊天为纯文字 HTML 页面与 Markdown（默认输出到当前目录下 `wechat-chats/`） |
| `export-all-html` | `[--output DIR] [--limit N] [--max-chats N]` — 批量导出最近会话为 HTML/Markdown（默认输出到 `~/wechat-chats-backup/`） |
| `export-all-accounts` | `[--output DIR] [--limit N] [--max-chats N] [--start-time YYYY-MM-DD] [--end-time YYYY-MM-DD] [--only-active] [--active-since YYYY-MM-DD] [--daily] [--index-file FILE] [--skip-existing] [--debug]` — 批量导出已通过 `init --all` 初始化的所有账号（`--active-since` 筛选当日活跃聊天但导出全部历史；`--daily` 等同昨天；`--skip-existing` 跳过已存在文件） |

#### `history --media`

运行 `wechat-cli history <聊天名> --media` 时：

- 图片消息严格按消息 XML 中的图片 MD5 定位 `<微信账号根目录>\msg\attach\<md5(username)>\YYYY-MM\Img\` 下的 `.dat` / `_h.dat` / `_t.dat`，用同一套本地解码器尝试解密（旧版 XOR、微信 4.x AES/XOR、WXGF），解码后的图片写入状态目录下的 `decoded_images/`。
- JSON 输出在 `message_records[].media` 中返回 `status`、`path`（解码后可直接打开的本机文件路径）、`mime_type`、`size_bytes`、`width`、`height`，失败时返回 `error` / `recovery_hint`；文本输出也会附带图片路径或状态提示。
- 本机不存在匹配图片文件时返回 `not_downloaded`；微信 4.x `V2` 动态加密图片依赖已配置的 `WECHAT_CLI_IMAGE_KEY` / `~/.config/wxcli/config.json` 或可选外部 `wxkey`；WXGF 转换依赖 `ffmpeg`；单图大小上限可用环境变量 `WECHAT_CLI_MAX_IMAGE_BYTES` 调整（默认 50 MiB）。
- CLI `history --media` 直接查标准附件目录，不运行归档 Worker 的后台 `temp` 目录扫描。

#### CLI 本地状态目录

默认位于 `~/.wechat-cli`（Windows 通常为 `C:\Users\<用户名>\.wechat-cli`）：

- `config.json`：单账号配置（或 `init --all` 后的默认账号指向）
- `all_keys.json`：单账号数据库密钥索引
- `accounts/<wxid>/` 与 `accounts.json`：`init --all` 多账号模式下的各账号 `config.json`、`keys.json`、`decrypted/`、`decoded_images/`
- `decrypted/`：CLI 解密数据库缓存
- `decoded_images/`：`history --media` 解码图片输出目录
- `last_check.json`：`new-messages` 的增量检查状态

### mobile-office-cli（移动办公）

移动办公 CLI 与平台 Worker 共用同一套只读读取模块。配置方法与验收状态见[部署第 6 节](#6-初始化两个来源并用-cli-验证)。

命令参考：

| 命令 | 参数与用途 |
|---|---|
| `init` | `[--data-dir PATH] [--dll PATH] [--force]` — 自动探测数据目录与 DLL，逐账号验证推导凭据，把结果写入 `~/.wechat-cli/mobile-office.json`（不含凭据） |
| `accounts` | `[--format json\|text]` — 列出本机账号。每个账号返回 `account_id`（不透明 ID，形如 `mobile-office:v1:<64 位十六进制>`）与 `display_name`（固定为「移动办公账号」） |
| `sessions` | `[--account ACCOUNT_ID]（必填）[--format json\|text]` — 列出该账号的群。每条返回 `group_id`（纯数字字符串）、`display_name`、`has_local_messages` |
| `history` | `[--account ACCOUNT_ID]（必填）[--group GROUP_ID]（必填）[--after-local-id N]（默认 0）[--limit N]（1–500，默认 100）[--format json\|text]` — 读取一个群的一页消息 |

`history` 响应字段：

- `items[]`：`local_id`（源表行号）、`external_id`（来源字符串消息 ID，`msgId` 优先、`uuid` 回退）、`timestamp_ms`（毫秒）、`sender_id`（不透明发送者 ID）、`sender_name`、`is_self`、`content_type`、`base_type`、`msg_type`、`content_text`、`content_json`、`content_raw`、`content_raw_encoding`。
- `has_more` 与 `next_after_local_id`：翻页游标。`scanned` 为本页实际读取条数。
- 文本消息归档原文。CLI 的图片正文为 `[图片]`，平台使用关联媒体展示图片。撤回和群成员变更以系统消息展示。视频、语音、文件、名片和位置继续使用类型占位，未知类型显示 `[移动办公消息：<类型>]`。
- 本人消息的 `sender_id` 即账号 ID、`sender_name` 为「我」、`is_self` 为 `true`；群成员的 `sender_id` 是由 `ARCHIVE_SECRET_KEY` 派生的不透明 ID，纯数字昵称（11 或 13 位）显示为「成员」。

错误与退出码：读取失败（账号不存在、数据目录未找到、SQLCipher DLL 无法加载、推导凭据打不开且未配置 `MOBILE_OFFICE_KEYS_FILE` 覆盖、库锁定（`SQLITE_BUSY`）、消息结构异常等）时输出错误到 stderr 并返回退出码 `2`。读取过程只打开只读句柄，不写入源库。

---

## 图片归档与历史回填

### 移动办公图片

平台先检查账号 `temp` 目录中与消息关联的原图和缩略图；本机缓存仍必须与消息记录的原图哈希或大小一致。缺少可用原图时，后台可从厂商 `d.andfx.net` 补取原图，校验 HTTPS 主机与路径、禁止跳转、传输完整性（含 `Content-Length`）、大小上限以及图片格式、结构和尺寸后保存到 `ARCHIVE_MEDIA_DIR`。厂商 CDN 副本不要求与消息 `fileHash` 一致，因此会以 `message_media.source = 'cdn'` 标记为非原图，工作台图片卡片和灯箱显示「非原图」；本机校验通过的图片保持 `source = 'local'`。原图请求最多 10 秒。仅取得缩略图时仍可预览，失败项可从「图片回填」选择「重试未就绪项」。厂商的资源保留由实际可用性决定。

**哈希异常样本（2026-12-09）**：13 条中移办公图片探测样本里，8 条下载内容与消息记录哈希一致，5 条厂商 CDN 下载内容与 `fileHash` 不一致。后者不再按 `decode_failed` 拒绝，而是在通过传输和图片结构校验后归档为 `source = 'cdn'` 的非原图并在工作台标注；对应消息为 `11545`（2026-12-03 10:30:19）、`10955`（2026-12-04 17:41:23）、`10956`（2026-12-04 17:43:02）、`10961`（2026-12-07 14:35:17）和 `10962`（2026-12-07 14:35:18）。本机 `temp` 缓存仍要求哈希或大小一致，不一致时继续按 `decode_failed` 处理。

升级后，存量图片占位会按已保存的来源类型识别，并从原始归档记录回填。启用通道自动处理白名单中的未尝试图片，管理员也可以在停用排程的通道手动启动。暂停回填会暂停该通道的自动补图资格。同一会话如另有启用且允许自动补图的通道，仍可按该通道的范围处理。

### 本机图片发现与边界

归档平台采用**两层纯本机查找**关联图片消息，严格按消息中的 32 位图片 MD5 验证：

1. **第一层：标准附件目录查找（实时采集 & 历史回填）**
   - 采集到图片消息（`base_type = 3`）时，根据消息 `content_json.md5`、会话 `username` 的 MD5（`talker_hash`）和消息月份 `YYYY-MM`，定位本机微信账号目录：`<微信账号根目录>\msg\attach\<md5(conversation_username)>\YYYY-MM\Img\`。
   - 查找 `<md5>.dat`、`<md5>_h.dat`（原图/高清）和 `<md5>_t.dat`（缩略图），同时通过账号的 `db_storage/hardlink/hardlink.db` 只读快照按消息 MD5 与会话目录查找微信登记的真实文件名和月份。加密索引使用 `wechat-cli init` 保存的数据库密钥。
   - 原图解码后校验消息 MD5（WXGF 在转码前校验），一致时归档为 `variant = 'original'`、`status = 'available'`。原图不可用但缩略图可解码时，保存缩略图并将原图状态记为 `thumbnail_only`。均未找到时记为 `not_downloaded`。
2. **第二层：本机 `temp` 目录回查（后台 Worker 持续扫描）**
   - 只要存在属于通道白名单且原图尚未 `available` 的图片消息，后台 Worker 会在轮询周期（最小间隔 5 秒）中对 `<微信账号根目录>\temp\`（含 `RWTemp`、`InputTemp` 等子目录，跳过符号链接与 Windows 重解析点）执行有界增量扫描（每轮最多检查 256 个文件、最多读取 64 MiB，带路径游标与文件签名缓存）。
   - 仅当候选文件为明文图片或 `.dat`、读取前后文件状态稳定、成功解码且解码后内容的 MD5 与消息 `content_json.md5` 精确一致时，才归档为 `original / available`。

> **能力边界**
> - **不联网补图**：普通图片消息中的 CDN 字段未验证为可直接下载地址，系统不向微信服务器联网下载图片，也不模拟点击触发微信客户端下载。
> - **不自动破解图片密钥**：微信 4.x `V2` 动态加密图片依赖本机已配置的图片密钥或外部可选工具 `wxkey`；系统不内置破解或绕过机制。
> - **非图片媒体**：平台当前不主动下载或转存语音、视频或文件原件，仅保存消息文本、结构化元数据和媒体元数据。

### 解码格式、可选 `wxkey` 与 `ffmpeg`

解码器（`wechat_mobile_office_archive/collector/media.py`）支持以下本机文件格式：

- **明文图片**：JPEG、PNG、GIF、WebP、BMP。
- **微信旧版 XOR `.dat`**：自动探测单字节 XOR 密钥还原图片。
- **微信 4.x `V1` 固定加密（头部 `\x07\x08V1\x08\x07`）**：使用固定 AES 密钥与尾部 XOR 自动解密。
- **微信 4.x `V2` 动态加密（头部 `\x07\x08V2\x08\x07`）**：采用 AES-ECB、可选明文中段和尾部 XOR，需要图片密钥（image key）。原图有消息 MD5 时，可据此校验和恢复单字节 XOR 值。
- **WXGF（HEVC 容器）**：解密后内容以 `wxgf` 开头时，提取 HEVC 数据并调用 `PATH` 中的 `ffmpeg` 转换为 JPEG（超时 20 秒）。

#### 可选图片密钥配置与 `wxkey`

`wechat-cli init` 保存的是 SQLCipher 数据库密钥，不包含微信 4.x `V2` 图片 AES 密钥。遇到 `V2` 加密图片时，解码器按以下顺序查找**已由运维预先提供**的图片密钥：

1. 环境变量 `WECHAT_CLI_IMAGE_KEY`；
2. 账号配置文件 `<WECHAT_CLI_HOME>/accounts/<wxid>/config.json`（或单账号 `<WECHAT_CLI_HOME>/config.json`）及 `~/.config/wxcli/config.json` 中的 `image_key` / `image_aes_key`（以及可选的整数 `image_xor_key`）；
3. 上述未配置且本机已自行安装外部 `wxkey` 可执行文件（通过环境变量 `WX_KEY_BIN` 指定路径或放入系统 `PATH`）时，调用 `wxkey image-key --quiet --root <微信账号根目录>` 获取并内存缓存结果（成功缓存 1 小时，失败缓存 60 秒）。未安装或获取失败时记录 `needs_image_key`。

#### 可选 `ffmpeg`

出现 `needs_ffmpeg` 状态时，将 `ffmpeg.exe` 加入运行服务的系统 `PATH`，再对对应通道的历史回填执行「重试未就绪项」即可补齐 WXGF 原图。

#### 安全与大小上限

- 单张图片输入和解码输出不得超过 `ARCHIVE_MAX_IMAGE_BYTES`（默认 50 MiB，范围 1–500 MiB；CLI 使用 `WECHAT_CLI_MAX_IMAGE_BYTES`）。
- 图片像素宽/高均不得超过 `30000` 且总像素不超过 `50,000,000`，超限记为 `too_large`。
- 读取和落盘均拒绝符号链接、Windows 重解析点（junction）和路径穿越。

### 图片状态与缩略图回退

| 状态值（`status`） | Web 面板展示 | 含义与处理方式 | 是否可随回填重试 |
|---|---|---|---|
| `available` | 原图已归档 | 原图已落盘，气泡内展示并支持灯箱放大与 API 鉴权下载 | 否（已完成） |
| `thumbnail_only` | 仅缩略图 | 原图暂不可用但缩略图已归档，气泡展示缩略图回退；在微信打开原图后待下次采集、`temp` 回查或重试回填补齐 | 是 |
| `not_downloaded` | 本机未找到 | 标准附件目录未找到匹配 `.dat`（或消息无有效 MD5）；后台 Worker 会持续回查 `temp` 目录，也可在微信查看原图后重试 | 是 |
| `needs_image_key` | 缺少图片密钥 | 微信 4.x `V2` 图片缺少可用图片密钥；配置 `WECHAT_CLI_IMAGE_KEY` / `config.json` 或安装 `wxkey` 后重试 | 是 |
| `needs_ffmpeg` | 缺少 ffmpeg | 已解密出 WXGF 原图，但本机未找到 `ffmpeg`；安装 `ffmpeg` 加入 `PATH` 后重试 | 是 |
| `decode_failed` | 图片解码失败 | 文件不可安全读取、加密块校验失败或转换超时，可稍后通过历史回填重试 | 是 |
| `too_large` | 图片超过大小上限 | 文件体积超过 `ARCHIVE_MAX_IMAGE_BYTES` 或像素超限，已跳过落盘 | 否（需调大上限） |
| `unsupported_format` | 不支持的格式 | 文件使用当前解码器无法识别的图像格式 | 是 |

### 按通道历史图片回填（暂停 / 继续 / 重试）

用于为某个通道中已入库的历史图片消息补查本机文件，或在补齐 `wxkey` / `ffmpeg` 后批量重跑：

1. 进入目标通道的「通道详情」，点击顶部工具栏「图片回填」展开回填控制条。
2. 点击「开始回填」（或已完成后的「重新回填」）处理尚未生成原图记录的历史图片；需要重新扫描 `thumbnail_only`、`not_downloaded`、`needs_image_key`、`needs_ffmpeg`、`decode_failed`、`unsupported_format` 项时，点击「重试未就绪项」。
3. 运行过程中可随时点击「暂停」，进度与 `checkpoint_message_id` 检查点会持久化到 PostgreSQL；后续点击「继续回填」（或服务重启租约到期后）即可从检查点续跑。
4. 约束与保护：
   - **全局串行**：同一时刻全实例最多运行一个 `pending` / `running` 回填任务；存在其他活跃回填任务时返回 `409 Conflict`。
   - **白名单版本保护**：回填仅扫描当前通道白名单内已归档图片消息；回填期间修改通道白名单会使任务自动中止并提示重新启动。
   - 完成后可点击「刷新会话图片」立即刷新当前阅读界面。

### 客户端辅助补采（`media_warmup`）

图片消息已入库但原图从未被微信下载到本机时，回填只能反复得到 `not_downloaded`。补采工具提供两步：先把本机任何位置的字节按 MD5 找回，再（可选）让微信客户端自己下载。

```powershell
# 1) 看还缺哪些图：按会话 + 月份分组
.\.venv311\Scripts\python.exe -m wechat_mobile_office_archive.media_warmup plan

# 2) 全量解码本机 msg/attach、cache、temp，按消息 MD5 找回（默认 dry-run）
.\.venv311\Scripts\python.exe -m wechat_mobile_office_archive.media_warmup sweep --month 2026-11
.\.venv311\Scripts\python.exe -m wechat_mobile_office_archive.media_warmup sweep --month 2026-11 --apply

# 3) 引导模式：你在微信里逐张打开，工具每 5 秒检查并自动入库
.\.venv311\Scripts\python.exe -m wechat_mobile_office_archive.media_warmup guided --apply --minutes 30

# 4) 走查模式：先在微信里打开任意一张图片（图片查看器），工具只用方向键向后翻
.\.venv311\Scripts\python.exe -m wechat_mobile_office_archive.media_warmup walk --apply --conversation 47916535267@chatroom
```

- `walk` 只发送方向键，不点击按钮、不发送消息；它要求微信保持前台且焦点在查看器上，否则立即停止。打开查看器会把该会话标为已读，这是唯一副作用。
- 微信服务端只保留近期图片，更早的图片在查看器中显示「图片已过期或被清理」，无法通过客户端补回。
- 面板入口：通道详情 → 运行记录 →「客户端图片补采」卡片，可执行「扫描本机」「记录 5/15/30 分钟」与「停止」；卡片中的月份分布、待补采/已补回/扫描文件数与上次更新时间来自 `/api/channels/{id}/media-warmup`。

约束：

- `sweep` / `guided --apply` 会取 `wechat-image-warmup:<wxid>` 的数据库会话锁；存在 `pending` / `running` 的图片回填任务时拒绝执行（退出码 `3`）。
- 不匹配 MD5 的文件一律不入库；已 `available` 的记录不会被半写入文件降级。
- 不修改微信配置、不注入进程、不读取登录凭据；`guided` 不操作微信界面，`walk` 只发送方向键。
- 首次 `sweep/walk --apply` 会从一张已归档图片反推出账号级 `image_xor_key` 并写入本机 `config.json`，之后每个文件只需一次解密。
- 多账号时必须用 `--account <wxid>` 指定；`plan --json` 适合脚本消费。
- 客户端 UI 驱动（Phase 1）默认未接线：只在 `plan` 跑完仍缺较多图片、且接受「打开会话会把消息置为已读」时再评估。

### 磁盘目录与 PostgreSQL 的关系

| 存储位置 | 存放内容 | 生命周期与注意事项 |
|---|---|---|
| `ARCHIVE_MEDIA_DIR`（Windows 默认 `%LOCALAPPDATA%\WeChatArchive\media`） | 实际解码后的图片文件，按内容 SHA-256 去重，路径形如 `<sha256前2位>/<sha256>.<ext>` | 长期归档文件。备份或迁移服务时必须与 PostgreSQL 一起保留；仅删磁盘文件会导致数据库引用仍在但 HTTP 下载返回 `404` |
| PostgreSQL（`media_assets`、`message_media` 表及 `channel_<id>.v_message_media` 视图） | 图片去重元数据（`sha256`、`relative_path`、`mime_type`、`size_bytes`、`width`、`height`）、每条消息的状态/引用关系与来源（`source = 'local' \| 'cdn'`） | 不存储图片二进制内容；只保存指向 `ARCHIVE_MEDIA_DIR` 的相对路径引用 |
| `%LOCALAPPDATA%\WeChatArchive\snapshots`（非 Windows 为系统临时目录下用户私有目录） | 采集期间的微信数据库临时解密快照 | 仅运行期临时文件；Worker 复用未变更分片、退出时自动清理、下次启动清理已遗弃目录；勿将 `ARCHIVE_MEDIA_DIR` 指向此处或 `web/dist` |

---

## 数据边界与安全建议

### 数据与运行策略

- **原始数据隔离**：原始 XML、微信源媒体凭据及中移办公源图片引用保存在 `message_raw` 基表。只读视图、通道 API 与 Reader API 只返回面向归档的字段，图片下载使用平台地址。
- **复制快照与 WAL 校验**：
  - 采集时对正在运行的微信数据库制作临时拷贝快照，默认标记为 `partial`。可在「系统设置 → 快照策略」切换「接受部分拷贝快照」（数据库未保存过该开关时回退使用 `.env` 中的 `ARCHIVE_ALLOW_PARTIAL_SNAPSHOT`）。
  - 接受复制快照不会忽略 WAL 校验失败、分片文件缺失或密钥缺失等完整性错误。WAL 覆盖范围无法验证时，日志会列出受影响分片并冻结对应游标，待分片恢复后再继续增量同步。
- **并发模型**：当前为单 Worker 串行采集；数据库表结构支持多账号，面板按已发现的本机账号（微信与移动办公）展示与选择。
- **移动办公凭据**：凭据在读取时由本机账号目录名推导，仅保存在内存中，不落盘、不写日志；如部署环境使用 `MOBILE_OFFICE_KEYS_FILE` 覆盖文件，请将其存放在受限目录。账号 ID、群成员发送者 ID 均由 `ARCHIVE_SECRET_KEY` 派生为不透明哈希；更换该密钥会使已有 ID 全部变化。

### 安全建议

- **严禁泄露凭据**：不要将 `.env`、`~/.wechat-cli/all_keys.json`、`~/.wechat-cli/accounts/*/keys.json`、可选的移动办公凭据覆盖文件或数据库备份提交到 Git 或上传至公共位置。
- **默认回环监听**：Web 面板（`ARCHIVE_HOST=127.0.0.1`）与通道独立端口（`ARCHIVE_CHANNEL_BIND_HOST=127.0.0.1`）默认仅监听本机。需要局域网或远程访问时，通过反向代理启用 HTTPS（并设置 `ARCHIVE_COOKIE_SECURE=1` 与 `ARCHIVE_CHANNEL_PUBLIC_URL`），或结合防火墙限制来源网段。
- **最小权限原则**：外部只读消费一律使用每通道自动生成的只读角色（`wa_<hash>_channel_<id>`）或 `X-Channel-Token` / `Bearer` 只读令牌，勿向外部程序提供 `postgres` 超级用户。
- **告警脱敏**：SMTP 失败告警邮件仅包含通道名、运行编号、状态、统计计数与错误摘要，不包含聊天正文。

---

## 更新与运维

1. 如需更新 Python 后端代码，先运行 `.\start.ps1 -Stop`。
2. 更新仓库代码（例如 `git pull`）。
3. `start.ps1` 仅在 `.venv311` 或 `web\node_modules` 不存在时自动安装依赖。本次更新修改了 [`pyproject.toml`](pyproject.toml) 或 [`web/package.json`](web/package.json) 时，先手动刷新依赖：

   ```powershell
   .\.venv311\Scripts\python.exe -m pip install -e ".[server,test]"
   Push-Location .\web
   npm.cmd ci --include=dev --no-audit --no-fund
   Pop-Location
   ```

4. 运行 `.\start.ps1 -RebuildFrontend` 后台启动新版。只改 `.env` 时用 `.\start.ps1 -Restart` 即可。

首次切换到 `wechat-mobile-office-archive` 目录时，先在旧目录运行 `.\start.ps1 -Stop`，再复制或克隆新版本并保留原来的 `.env`。复制或克隆来的 `.venv311` 若仍绑定旧源码，启动脚本会卸载旧版 `wechat-cli` editable 包并在新目录重新安装平台包，以修复命令入口指向。PostgreSQL 数据库、通道账号、归档消息以及 `ARCHIVE_MEDIA_DIR` 指向的媒体文件都沿用原位置，升级只会按 Alembic 迁移补齐数据库结构，不需要搬迁已有数据。微信和移动办公 CLI 的用户配置仍保存在 `~/.wechat-cli`。脚本会检查相邻的旧 `wechat-cli` 项目状态，并读取服务进程记录的原控制目录。原控制目录仍在时会先请求优雅停止，45 秒无响应会结束该服务进程树；目录随项目移动后已不存在时，会立即结束对应进程树。

日常运维：

- `.\start.ps1 -Status` 查看后台服务状态；`.\start.ps1 -Stop` 停止服务；日志见 `.runtime\service\stderr.log`（启动失败）与 `.runtime\logs\archive.log`（日常归档）。
- 数据库结构升级由 `start.ps1` 自动执行（内部调用 `wechat-mobile-office-archive db upgrade`）；手动升级可运行 `.\.venv311\Scripts\wechat-mobile-office-archive.exe db upgrade`。
- 就绪检查：`GET /healthz`（数据库连通性）、`GET /readyz`（迁移 Schema 就绪）。
- `wechat-cli` 分发产物：[wechat-mobile-office-archive-dist](wechat-mobile-office-archive-dist) 目录包含打包好的 `wechat-cli.exe` 与 `mobile-office-cli.exe` 及双击脚本；构建方式见 [`build_windows.py`](build_windows.py)。独立的 EXE 需要把 `.env` 放在 EXE 同目录（见[部署第 5 节](#5-安装-cli)）。

---

Windows CLI 快速说明见[微信 CLI 快速指南](docs/cli/wechat-cli-quickstart.txt)，源码开发说明见[Windows 开发指南](docs/development/windows-dev-guide.md)。

## 测试与开发联调

### 自动化测试

```powershell
# 1. 后端纯单元测试（无需 PostgreSQL）
.\.venv311\Scripts\python.exe -m pytest tests/unit -q

# 2. CLI 相关单元测试
.\.venv311\Scripts\python.exe -m unittest discover -s tests -v

# 3. 归档后端与 API 集成测试（需在 .env 配置可用的 TEST_DATABASE_URL）
.\.venv311\Scripts\python.exe -m pytest tests/archive -q

# 4. 前端单元测试、类型检查与生产构建
npm.cmd --prefix web test
npm.cmd --prefix web run typecheck
npm.cmd --prefix web run build
```

移动办公读取与身份派生有对应单测（`tests/unit/test_mobile_office_*.py`）与合成群聊数据的集成测试（`tests/archive/test_mobile_office.py`），测试不接触生产数据。

### 真实数据小范围联调

开发调试本机真实微信数据时，可临时限制单个小分片与抓取条数，避免一次扫全库（生产环境请务必清空这些变量）：

```powershell
$env:ARCHIVE_SHARD_FILTER = "message_6.db"
$env:ARCHIVE_MAX_MESSAGES_PER_RUN = "5"
$env:ARCHIVE_ALLOW_PARTIAL_SNAPSHOT = "1"
.\.venv311\Scripts\python.exe -m wechat_mobile_office_archive --worker-only
```

### 目录结构

```text
wechat_cli/                本地命令行工具（密钥提取、数据库解密、查询、HTML/MD 导出）
wechat_mobile_office_archive/ 归档后端（FastAPI、PostgreSQL 模型、采集器、调度 Worker）
  api/                     管理 API、主端口通道 API、独立端口监听器、Reader API、接入拓扑
  archive/                 入库去重、游标管理、元数据同步、图片索引与内容寻址落盘
  collector/               临时快照、WAL 校验、消息解析、图片解码（XOR / 4.x / WXGF）
  db/                      SQLAlchemy 模型与会话管理
  media_warmup/            客户端辅助图片补采（plan / sweep / guided / walk）
  mobile_office/           移动办公只读读取模块、身份派生与独立 CLI
  services/                初始化引导、账号发现、通道 PostgreSQL 角色/视图、SMTP 通知、快照策略
  worker/                  任务租约、排程、采集执行、历史图片回填、temp 目录扫描
web/                       Web 管理面板（Vue 3 + TypeScript + Pinia + TailwindCSS + Vite）
migrations/                Alembic 数据库迁移脚本
sql/                       实例级只读视图（readonly_views.sql）与只读角色（readonly_role.sql）
tests/                     单元测试（tests/unit）、CLI 测试与归档集成测试（tests/archive）
docs/cli/                  来源 CLI 使用指南
docs/development/          开发环境指南
scripts/entrypoints/       Windows CLI 打包入口脚本
wechat-mobile-office-archive-dist/  Windows CLI 分发文件与脚本
.artifacts/                Windows PyInstaller 构建缓存与临时产物
.runtime/                  服务控制状态与归档日志
start.ps1 / start.bat      Windows 一键准备与启动脚本
.env.example               环境变量模板
```

---

## 故障排查

### 找不到微信数据目录

- 确认传入的是新版微信包含 `db_storage` 的完整路径，例如：`D:\Documents\xwechat_files\<wxid>\db_storage`。
- 勿传入 `xwechat_files` 上级目录，勿将旧版 `WeChat Files` 目录混用于微信 4.x。

### `wechat-cli init` 找不到密钥或扫描失败

1. 确认 PC 版微信已启动并登录，进程名为 `Weixin.exe`。
2. 在 Windows 上使用**管理员 PowerShell** 运行，并确认安全软件未拦截对本机微信进程的读取。
3. 确认微信版本与当前扫描器兼容（Windows 当前优先使用已验证的 `4.1.8.x`）。
4. 显式指定正确的 `db_storage` 路径并强制重试：`.\.venv311\Scripts\wechat-cli.exe init --force --db-dir "D:\Documents\xwechat_files\<wxid>\db_storage"`。

### 移动办公账号列表为空或读取失败

- **未找到数据目录**（``Mobile Office data directory not found; run `mobile-office-cli init` or set MOBILE_OFFICE_DATA_DIR``）：未初始化且自动探测不到数据目录。先运行 `mobile-office-cli init`；探测不到时用 `init --data-dir "D:\path\to\mobile-office-data"` 显式指定根目录。
- **`MOBILE_OFFICE_DATA_DIR must point to an existing directory`**：配置的数据根目录不存在。指向客户端安装目录或单个账号子目录不会报这条，`init` 会改为报「目录下未找到账号数据」，平台则发现不到任何移动办公账号。检查根目录下是否包含按账号命名的子目录及 `sqlite\DataBases_msg.db`。
- **DLL 相关错误**（`MOBILE_OFFICE_SQLCIPHER_DLL must point to a 64-bit SQLCipher library` / `MOBILE_OFFICE_SQLCIPHER_DLL must be a 64-bit Windows DLL` / `Unable to load SQLCipher DLL or required exports` / `Mobile Office SQLCipher requires a 64-bit Python runtime`）：确认 `MOBILE_OFFICE_SQLCIPHER_DLL` 覆盖值或 init 状态文件记录的 DLL 存在且为 64 位 SQLCipher 库，且 Python 为 64 位运行时；正常情况使用随包 DLL，出现此类错误通常是覆盖配置写错或 DLL 文件被移动。
- **``No SQLCipher credential could open this account; configure MOBILE_OFFICE_KEYS_FILE to supply one``**：由账号目录名推导的凭据打不开该账号（例如部署环境另行下发了凭据）。用 `MOBILE_OFFICE_KEYS_FILE` 指向覆盖文件，键为 `mobile-office-cli accounts` 返回的 `account_id`，值为该账号的 SQLCipher 凭据；更换 `ARCHIVE_SECRET_KEY` 后账号 ID 变化，覆盖文件的键需同步更新。
- **`Configured credential for this account cannot open the database`** / **`Unable to read MOBILE_OFFICE_KEYS_FILE as UTF-8 JSON`**：覆盖文件中的凭据无效，或文件无法按 UTF-8 JSON 读取。修正覆盖文件后重试。
- **`SQLITE_BUSY`**：客户端正在写入源库，稍后重试。
- **平台通道列表未出现移动办公账号**：确认 `mobile-office-cli init` 已成功运行、状态文件 `~/.wechat-cli/mobile-office.json` 存在，然后重启服务；日志出现 `MOBILE_OFFICE_DATA_DIR is not configured and no init state was found` 说明环境变量与状态文件都未找到。

### `pip install -e .` 或数据库迁移报错

- **缺少 Visual C++ 编译工具**：在 Windows 上安装 Visual Studio Build Tools（勾选 "C++ build tools"）后重试。
- **PostgreSQL 迁移或创建通道报权限不足**：确认 `DATABASE_URL` 指向的库已创建，且账号具备创建 `pg_trgm` 扩展、创建 Schema 及创建/修改只读角色的权限。
- **上游 npm 包提示 `MODULE_NOT_FOUND` 或缺少平台二进制**：这是 npm 平台二进制缺失，与密钥初始化无关；Windows 请直接使用本仓库源码环境安装运行。

### 独立端口无法访问或显示异常状态

- **「需重启 Web 后绑定」**：独立端口仅在 Web 启动时绑定；新增、修改或移除端口后需重启服务并刷新通道详情确认。
- **「端口冲突」**：目标端口被其他进程占用，释放端口或更换端口号后重启 Web。
- **「仅限服务器本机监听」**：`ARCHIVE_CHANNEL_BIND_HOST` 默认 `127.0.0.1`；跨设备访问请调整绑定地址或经反向代理转发。
- **「实例未开启独立端口监听」**：检查 `.env` 中 `ARCHIVE_ENABLE_CHANNEL_PORTS` 是否被设为 `0`。
- **请求 `/sources` 解析字段失败**：主端口 `/api/channel/v1/sources` 返回 JSON 数组 `[...]`，独立端口 `/v1/sources` 返回对象 `{"sources": [...]}`。

### 运行状态为「部分成功」或增量游标停滞

- 拷贝运行中的微信数据库默认标记为 `partial`；日志仅提示复制快照一致性范围有限且无其他错误时，可在「系统设置 → 快照策略」开启「接受部分拷贝快照」。
- 日志提示 **WAL 校验失败**、**分片文件缺失** 或 **缺少分片密钥** 时，系统会主动保留原游标以防止漏消息；请检查微信是否新增了分片（重新执行 `wechat-cli init --force` 刷新密钥）或待 WAL 刷盘后重试。

### 图片无法显示或 HTTP 下载返回 `404`

- 面板显示「本机未找到」/「仅缩略图」：本机磁盘尚未生成原图缓存；在微信客户端点开原图后，等待 Worker 后台 `temp` 回查或手动触发「图片回填」的「重试未就绪项」。
- 面板显示「缺少图片密钥」：微信 4.x `V2` 图片需运维配置 `WECHAT_CLI_IMAGE_KEY` / `config.json` 或安装外部 `wxkey` 后重试回填。
- 面板显示「缺少 ffmpeg」：将 `ffmpeg` 加入系统 `PATH` 后重试回填。
- HTTP 下载图片返回 `404`：确认请求使用通道消息接口返回的 `media[].url` 并按服务 origin 解析、携带了正确的 `X-Channel-Token`、对应会话仍在通道白名单内，且 `ARCHIVE_MEDIA_DIR` 下的实际图片文件未被删除或改动。
- 移动办公通道找不到可用原图时，可检查该消息是否仍在通道白名单内，并通过「图片回填」重试。微信客户端辅助补采入口仅用于微信通道。

---

## 许可证与上游归属

- **许可证**：本项目遵循 [Apache-2.0](LICENSE) 许可证。
- **上游归属与致谢**：
  - 本仓库在开源工具 `wechat-cli`（上游仓库：[freestylefly/wechat-cli](https://github.com/freestylefly/wechat-cli)，npm 包 `@canghe_ai/wechat-cli`）基础上扩展，增加了 PostgreSQL 聊天归档服务器、定时调度 Worker、图片归档与回填、分级只读 API 及 Web 管理面板。
  - `wechat-cli` 的核心微信数据库解密与数据解析能力源自上游项目 [ylytdeng/wechat-decrypt](https://github.com/ylytdeng/wechat-decrypt)。
