# 微信聊天归档平台设计

- 日期：2026-12-05
- 状态：待评审
- 关系：本稿取代 `2026-12-05-wechat-archive-server-design.md`，并扩展为多通道、Web 管理、自动调度和对外读取的平台。

## 1. 意图与背景

现有 `wechat-cli` 能读取本机微信 4.x 的加密 SQLite 库，解析会话、联系人、消息并导出。它的限制是：每次都要手动执行；结果不持久化；没有抓取范围控制；没有 Web 管理；没有对外读取接口。

这次二开要把它变成一个**单机运行的微信聊天归档平台**：

- 微信、PostgreSQL、Web 服务、后台采集进程都运行在同一台 Windows 主机上。
- 默认不采集任何消息。管理员创建“通道”，配置白名单（私聊/群聊）、频率、启用状态和时间段后，平台才开始采集。
- 采集结果持久化到 PostgreSQL，同一来源不重复写入。
- 平台提供 Web 管理、通道状态、运行日志、聊天查看、失败通知、通道级读取 API 和数据库只读视图。

数据只在本机流转。除非管理员主动配置邮件或对外 API，平台不向外部发送聊天内容。

## 2. 目标、非目标与反目标

### 目标

1. 通道化采集：一个通道只采白名单中的会话，不采全量。
2. 幂等持久化：重复运行、跨分片、重启补跑都不会产生重复消息。
3. 自动调度：按通道配置的频率和时间段自动执行，Web 保存后立即生效。
4. 可观察：每个通道显示下次抓取、最近抓取、最近状态、数量、错误。
5. 可阅读：按通道 → 会话 → 消息时间线浏览，接近微信聊天窗口。
6. 可集成：每个通道有独立读取参数和端口；同时提供 PostgreSQL 只读视图。
7. 可通知：连续失败达到阈值后发邮件；邮件参数后续配置。
8. 可维护：后端 Python 3.11，前端 Vue 3 + TailwindCSS + DaisyUI，数据库迁移可重复执行。

### 第一版范围收口

首版按**单账号**验收；表结构保留 `account_id`，多账号 UI 和并行采集后置。保留：通道、白名单、间隔 + 时间段、手动抓取、基础时间线、运行记录、通道只读 API、PG 只读视图、SMTP 设置与通知事件。后置：媒体下载、AI 摘要、导出、多角色、每通道 TLS、cron/星期排程、全文搜索、富媒体卡片、webhook。

### 非目标（第一版不做）

- 不做微信消息发送、自动回复、朋友圈、收藏、视频号。
- 不做媒体原件的完整下载与转码；第一版只归档消息文本、XML 元数据和可读描述。图片/语音/视频/文件保留类型、大小、文件名、链接等元数据，媒体文件后续再加。
- 不做多租户、公开注册、复杂 RBAC。第一版是单管理员 + 只读 API 令牌。
- 不做分布式部署、消息队列、Redis。单机 PostgreSQL 足够。
- 不做实时监听微信进程内存；采集按计划轮询。

### 反目标（即使技术上能跑，也算失败）

- 默认开启全量采集，或在用户没配置通道时偷偷抓消息。
- 每次运行都重复写入相同消息，导致数据库膨胀。
- 采集失败静默，界面显示“成功”但实际没抓到。
- 把聊天正文、密钥、数据库密码写进日志或邮件。
- Web 重启导致正在执行的采集被中断且无法恢复。
- 为了“实时”让采集进程高频全库解密，拖慢微信或主机。

## 3. 约束与既有事实

### 3.1 环境

- Windows 10/11，Python 3.11.9 已安装；Node 22 / npm 10 已安装。
- PostgreSQL 14+ 本机运行，默认连接串放在 `.env`，不提交到 Git。
- 微信 4.x，数据目录由 `~/.wechat-cli/config.json` 或 `~/.wechat-cli/accounts/*/config.json` 指定。
- 现有 CLI 的密钥提取、SQLCipher 解密、消息分片读取逻辑可复用。

### 3.2 实测数据事实（决定设计）

- 消息按聊天分表：`Msg_<md5(username)>`；同一聊天可能横跨多个 `message_N.db` 分片。实测一个群横跨 5 个分片。
- 本机 8 个消息分片、1,101 张 Msg 表、约 172 万条消息；解密后约 1.5GB。
- `message_content` 在 `WCDB_CT_message_content=4` 时是 zstd 压缩；普通文本为 0。
- `local_type` 低 32 位是基础类型，高 32 位是子类型（链接 5、文件 6、引用 57、红包 2000 等）。
- `server_id` 是 64 位整数，绝大多数非零；实测 24 行为 0，不能只靠它去重。
- `local_id` 与 `create_time` 顺序并非总一致（实测一个 9.3 万条私聊有 64 处倒序），说明存在迟到消息。增量游标要用 `local_id`，不能只用时间。
- `Name2Id(rowid, user_name)` 映射 `real_sender_id`；`rowid=1` 通常是自己，`rowid=17` 常为空/系统。系统/撤回消息不能简单归为“我”。
- 当前 CLI 的 `history.content` 是格式化文本，丢失链接 URL、文件名、媒体密钥和原始 XML。归档必须保存原始内容。
- `DBCache` 在 db/wal mtime 变化时整库重新解密，且会往 stdout 打印 `[解密]`。后台进程必须改为日志，且避免高频全量解密。
- `find_msg_db_keys` 目前会把 `message/biz_message_0.db` 误当普通消息库（正则未锚定）。采集器要显式区分。

## 4. 参考项目与借鉴点

在 GitHub 上调研了同类项目，取以下可复用逻辑，不直接复制代码：

| 项目 | 借鉴点 | 我们不照搬的部分 |
| --- | --- | --- |
| [Telegram-Archive](https://github.com/GeiserX/Telegram-Archive) | 增量备份 + 只读 Web Viewer；SQLite/PostgreSQL；多账号；媒体去重；HTTP API；事件 webhook；Viewer 账号与分享链接 | 不做 Telegram 实时连接；第一版不做媒体下载 |
| [Wetrace](https://github.com/lastxuan4396/wetrace-enhanced) | 微信 4.x 自动同步与备份；Web 聊天浏览、搜索、消息类型；监控告警（Webhook/飞书）；系统设置 | 不做 AI 分析、取证导出、朋友圈 |
| [Moect](https://github.com/mofan6/Moect) | 微信 4.x 会话/群聊/引用/合并转发/文件/链接/小程序等消息类型的展示经验；离线 HTML 阅读 | 不做桌面安装器、朋友圈、表情包、收藏 |
| [chatvault](https://github.com/soundadam/chatvault) | 只增不减的 vault；原始消息 + revisions；解析器升级后可重建派生层；按库签名跳过未变化数据库 | 不做 Markdown 目录导出 |
| [chatview](https://github.com/zhangloveyan/wechat-chatview) | 每个群独立配置；定时整理；过滤规则；状态与日报 | 不做 LLM 摘要 |
| 现有 `wechat-cli` | 密钥提取、SQLCipher 解密、分片发现、联系人/会话解析、消息类型格式化 | 不把 CLI 的格式化文本当成归档原文 |

关键借鉴结论：

- 归档层和展示层分离：先保存“原始事实”，再派生“可读文本/结构化 JSON”。解析器升级可以重建派生层。
- 采集是幂等的、可恢复的；游标和运行记录都进数据库。
- Viewer 只读，采集与查看解耦；Web 重启不影响采集。
- 每个通道是“采集策略 + 展示范围 + 对外凭据”的组合，不是独立数据库。

## 5. 方案选择

### 方案 A：单进程 FastAPI + 内嵌调度 + 内嵌采集

- 一个 Python 进程同时服务 Web、调度和采集。
- 优点：部署最简单，一个命令启动。
- 缺点：长时间历史回填会占用 Web 进程；Web 重启会中断采集；Windows 下线程/子进程边界容易出错。

### 方案 B：Web 进程 + Worker 进程，同一代码库，PostgreSQL 协调（推荐）

- `web`：FastAPI、Vue SPA、管理 API、通道只读 API 端口。
- `worker`：元数据同步、调度循环、采集、重试、通知。
- 两个进程通过 PostgreSQL 的通道/运行/游标表交接；`launcher` 一条命令同时拉起。
- 优点：Web 重启不打断采集；采集不阻塞 UI；单机仍是一个部署包。
- 缺点：需要管理两个进程；但用一个启动脚本/守护进程可以解决。

### 方案 C：Web + Celery/RQ + Redis

- 优点：任务队列成熟，重试/并发好。
- 缺点：多一个 Redis 依赖，单机场景过重；用户没有要求分布式。

**选择 B。** 采集任务用数据库行锁领取，不引入 Redis；调度用数据库轮询，不引入 APScheduler。这样依赖少、重启可恢复、行为可解释。

## 6. 总体架构

```text
┌────────────────────────── Windows 主机 ──────────────────────────┐
│                                                                  │
│  Vue 3 SPA ──HTTP──► FastAPI web ──SQL──► PostgreSQL             │
│                         │                    ▲                   │
│                         ├─ 通道只读 API 端口  │                   │
│                         │  (8801, 8802, ...) │                   │
│                         │                    │                   │
│  worker 进程 ──轮询/领取──┘                    │                   │
│    ├─ 元数据同步（session/contact）             │                   │
│    ├─ 调度（频率/时间段/手动）                   │                   │
│    ├─ 采集（白名单会话 → 消息分片）              │                   │
│    ├─ 重试/通知                                 │                   │
│    └─ SQLite 解密缓存（后台账号专用）            │                   │
│                                                                  │
│  微信 4.x 源库（只读）──► DBCache ──► collector ──────────────────┘
└──────────────────────────────────────────────────────────────────┘
```

### 进程职责

**web**

- 提供 `/api/v1/*` 管理 API。
- 提供 SPA 静态文件。
- 登录、会话、CSRF、API 令牌管理。
- 为设置了独立端口的通道启动轻量只读 HTTP 监听器。
- 不执行采集，不写消息表（只读查询和配置写入）。

**worker**

- 每 5 秒轮询到期通道和待执行运行。
- 用 `SELECT ... FOR UPDATE SKIP LOCKED` 领取任务，保证同一通道不并发。
- 执行元数据同步、消息采集、游标更新、运行记录、通知。
- 写结构化日志到文件 + `run_logs` 表。
- 启动时处理错过的运行：合并为一次补跑，不补多次。

**launcher**

- `python -m wechat_archive` 默认同时启动 web 和 worker（两个子进程）。
- 支持 `--web-only` / `--worker-only` 便于调试和以后拆服务。
- Windows 下用 `start.ps1` 包装；可选 NSSM/任务计划做开机自启。

## 7. 数据模型（PostgreSQL）

所有表使用 `timestamptz`、`bigint identity`、`jsonb`。数据库默认 `wechat_message`，测试库 `wechat_message_test`。

### 7.1 账号与元数据

```text
accounts
  id, wxid unique, display_name, db_dir, enabled,
  last_metadata_sync_at, created_at, updated_at

contacts
  id, account_id, username, remark, nick_name, display_name,
  kind (private/group/official/system/other), is_group,
  updated_at
  unique(account_id, username)

conversations
  id, account_id, username, display_name, kind, is_group,
  last_message_at, last_message_preview, unread_count,
  last_msg_local_id, last_checked_at, missing_at, updated_at
  unique(account_id, username)
```

- 联系人/会话在元数据同步后标记 `missing_at`，但历史消息和最后已知名称保留。
- 群名/备注改名时原位更新 `display_name`；新 `username` 视为新会话，需要重新授权。

- 白名单存 `conversation_id`（稳定），显示名实时 join `contacts`/`conversations` 的最新备注。
- 元数据同步只读 `session.db`、`contact.db`，不读消息表；默认启动后同步一次，之后每 10 分钟一次。
- 这样前台选择白名单时看到的是最新备注名，而不是创建通道时的快照。

### 7.2 消息归档

```text
messages
  id
  account_id
  conversation_id
  server_id numeric(20) null          -- 64 位，防溢出；API 输出字符串
  source_db text                      -- message/message_7.db
  source_table text                   -- Msg_<md5>
  local_id bigint
  local_type bigint
  base_type int
  sub_type int
  create_time timestamptz
  sort_seq bigint
  server_seq bigint
  source_generation text              -- 分片世代；零/空 server_id 的来源身份一部分
  sender_username text
  sender_display_name text
  is_self boolean
  msg_type text
  content_text text                   -- 格式化可读文本
  content_json jsonb                  -- 解析出的标题/URL/文件名/引用/位置等（脱敏）
  content_hash text                   -- 原文+时间+发送者的哈希，用于发现原位更新
  edited_at timestamptz               -- 源内容变化时更新；第一版不做完整修订历史
  archived_at timestamptz

message_sources
  id, message_id, account_id, source_db, source_table, local_id,
  source_generation text
  unique(account_id, source_db, source_table, source_generation, local_id)

message_raw
  message_id primary key references messages(id) on delete cascade,
  content_raw text, source_meta text, created_at
  -- 原始 XML/媒体凭据只在这里；只读视图和通道 API 不暴露；仅管理员 API 可读
```

唯一约束：

- `messages` 部分唯一：`(account_id, conversation_id, server_id) WHERE server_id > 0`
- `messages` 部分唯一：`(account_id, source_db, source_table, source_generation, local_id) WHERE server_id IS NULL OR server_id = 0`
- `message_sources` 唯一：`(account_id, source_db, source_table, source_generation, local_id)`
- 来源键必须带 `source_generation`，否则 `local_id` 重用会与旧记录冲突。身份不确定时保留两条候选，运行日志标记待确认。

索引：

- `(conversation_id, create_time DESC, local_id DESC)`
- `(account_id, server_id)`
- `content_text` 的 `pg_trgm` GIN 索引（搜索）
- `channels(enabled, next_run_at)`
- `channel_runs(channel_id, started_at DESC)`

### 7.3 通道与白名单

```text
channels
  id, name, slug unique, description,
  account_id,
  enabled boolean default false,
  interval_minutes int,               -- 最小 1
  window_start time, window_end time, -- 本地时间窗口
  weekdays smallint[] or bitmask,     -- 可选，默认每天
  timezone text default 'Asia/Shanghai',
  next_run_at timestamptz,
  last_run_at timestamptz,
  last_status text,                   -- pending/running/success/partial/failed
  last_error text,
  last_seen int, last_inserted int,
  consecutive_failures int default 0,
  last_notified_at timestamptz,
  whitelist_version int default 1,    -- 白名单变更时 +1，批次提交前校验
  api_port int unique,                -- 独立只读端口；null = 共享主端口
  api_status text default 'unbound',  -- bound/conflict/unavailable
  api_error text,
  api_token_hash text,                -- 只存哈希
  notify_override boolean default false,
  created_at, updated_at

channel_sources
  id, channel_id, conversation_id, last_known_name, added_at, missing_at
  unique(channel_id, conversation_id)
```

- 默认 `enabled=false`。保存并启用后，worker 才算 `next_run_at`。
- 通道是“采集策略 + 展示范围 + API 凭据”，消息本身全局归档一次。
- 两个通道白名单重叠时，消息不重复入库；各自运行记录只统计自己范围内的新增/命中。
- 删除通道不删已归档消息；只删通道、白名单、运行记录和令牌。

### 7.4 运行、游标、通知、设置

```text
channel_runs
  id, channel_id, trigger (schedule/manual),
  status (pending/running/success/partial/failed/cancelled),
  started_at, finished_at, duration_ms,
  conversations_total, messages_seen, messages_inserted, messages_skipped,
  messages_in_scope, error, log_count, created_at,
  lease_owner text, lease_expires_at timestamptz, lease_generation int,
  whitelist_version int
  -- messages_inserted 是本轮全局新增；messages_in_scope 是本通道白名单当前总数，
  -- 用于避免“另一个通道已经采过，本通道显示 0 新增”被误解为没抓到
  -- lease 用于回收崩溃运行；lease_generation 防止旧执行者续租/提交

run_logs
  id, run_id, ts, level, message, context jsonb

sync_cursors
  id, account_id, conversation_id, source_db, source_table,
  last_local_id bigint, last_create_time timestamptz,
  source_generation text, table_fingerprint text, last_checked_at timestamptz,
  updated_at
  unique(account_id, source_db, source_table)
  -- conversation_id 便于按会话查询/重置
  -- source_generation 是稳定身份；table_fingerprint 是变化指纹

source_shards
  id, account_id, source_db, generation, size, mtime, file_id,
  first_seen_at, last_seen_at, status (present/missing/replaced)
  unique(account_id, source_db)
  -- 持久化分片清单；已知分片消失/出现未登记分片都标 partial

channel_db_roles
  channel_id primary key references channels(id) on delete cascade,
  role_name unique, schema_name unique, password_encrypted,
  created_at, rotated_at
  -- 每通道可选只读 PG 角色；密码加密存储，只在创建/轮换时显示一次

app_settings
  key text primary key, value jsonb, updated_at

notification_settings
  id (singleton=1), enabled,
  smtp_host, smtp_port, smtp_tls, smtp_username, smtp_password_encrypted,
  from_address, recipients text,
  failure_threshold int default 3,
  cooldown_minutes int default 60,
  notify_on text[] default {failed,partial},
  updated_at

notification_events
  id, channel_id, run_id, kind, status (sent/skipped/failed),
  recipients, error, created_at

api_tokens
  id, name, token_hash, scopes text[], channel_id nullable,
  last_used_at, expires_at, revoked_at, created_at

admin_users
  id, username unique, password_hash, created_at, updated_at
  -- 首次启动用 .env 的 ARCHIVE_ADMIN_PASSWORD 创建；之后可在设置页修改
```

## 8. 采集与去重

### 8.0 快照一致性（必须实现）

现有 `DBCache` 直接对源库解密到固定缓存文件；源库/WAL 在解密过程中变化时，可能得到撕裂快照。归档层不能直接复用这个行为，需要新增 `SnapshotCache`。

**首版策略：优先 VSS；复制路径只能作为 best-effort，且必须显式标 partial。**

1. **首选 VSS。** 在 Windows 上对源库所在卷创建同卷影子副本（`vssadmin create shadow` 或 COM），从影子副本复制 `db`/`db-wal`，再做解密和校验。影子副本固定同一时点，避免复制窗口内 checkpoint/WAL 重置。VSS 需要管理员权限和卷空间，作为默认尝试、可配置关闭。
2. **回退复制。** VSS 不可用时，复制 `db`/`db-wal` 并记录复制前后文件身份（大小、mtime、volume serial、file id）。即使两次身份相同，也不能证明 DB 与 WAL 同一时点；此路径的快照质量标为 `best_effort`，运行结果至少为 `partial`，除非管理员显式接受。
3. **WAL 校验。** 解密 DB 页；解析 WAL 帧头，校验盐值、帧序号、校验和，只回放到**最后一个有效提交帧**（`db size after commit > 0`）；不完整尾部帧丢弃。
   - 只有“可确认的旧世代残帧”或“未提交尾部”可以忽略。
   - 如果**当前世代 WAL 中段**校验失败且后面还有帧，不能证明后续没有已提交消息；冻结受影响游标、运行标 partial，不能只回放到上一个有效提交就标成功。
4. **SQLite 校验。** 打开解密副本，执行 `PRAGMA quick_check`；失败则本次运行 partial/failed，**受影响游标冻结**。
5. **持久化分片清单。** 新增 `source_shards` 表：首次发现记录 `account_id/source_db/generation/size/mtime/file_id`，每次运行对照。已知分片消失、出现未登记分片、分片缺列/打不开，都记为 partial；首次无法确认覆盖范围时也标 partial，不把漏采当成功。
6. 现有 `_find_msg_tables_for_user` 的 `except: pass` 必须改成收集错误；分片发现不能静默跳过。

这项是“数据不丢”的基础，优先于调度和 UI。现有 `DBCache` 保留给 CLI；归档层用自己的 SnapshotCache，避免改变 CLI 行为。验收必须包含“采集中触发 checkpoint/WAL 重置/分片缺失”的故障注入测试。

### 8.1 读取层

新增 `wechat_archive/collector/reader.py`，复用现有 `wechat_cli` 的：

- `load_account_config` / `DBCache`
- `_find_msg_tables_for_user`
- `_load_name2id_maps`
- `decompress_content`
- `_format_message_text` / XML 解析辅助
- `get_contact_names` / `get_self_username`

新增原始记录读取，不改变 CLI 现有 JSON 输出：

```python
@dataclass
class RawMessage:
    source_db: str
    source_table: str
    local_id: int
    server_id: int | None
    local_type: int
    create_time: int
    real_sender_id: int
    sender_username: str
    sender_display_name: str
    is_self: bool
    msg_type: str
    content_text: str
    content_raw: str
    source_meta: str
    content_json: dict
```

读取顺序：按 `local_id ASC` 分批（每批 500），游标 `local_id > last_local_id`。不按 `create_time` 游标，避免迟到消息漏采。

### 8.2 去重

- `server_id > 0`：按 `(account_id, conversation_id, server_id)` 去重。
- `server_id = 0/NULL`：按 `(account_id, source_db, source_table, source_generation, local_id)` 去重。
- 同一 `server_id` 出现在多个分片：保留一条 `messages`，在 `message_sources` 记录所有来源。
- 后续补齐 `server_id`：在**同一事务**内按来源键找到旧记录、按新 `server_id` 找已有记录；若两者都存在，合并 `message_raw`、来源和可见字段到主记录，删除零值重复行；再更新游标。任一步失败整批回滚。
- 零值且跨分片缺乏可靠身份时，**保留两条候选**，不基于内容猜测合并；在 `run_logs` 标记 `identity_uncertain`，后续人工确认。
- 同一来源键但 `content_hash` 变化：更新 `content_text`/`content_json`/`content_raw` 和 `edited_at`，不新增重复行；第一版不做完整修订历史。
- 每批在同一个 PG 事务内写 `messages`、`message_raw`、`message_sources`、`sync_cursors`、运行计数；失败则整批回滚，游标不前进。

### 8.3 游标与恢复

- 每个 `(account_id, source_db, source_table)` 一条游标。
- 游标只在批次提交成功后前进。
- **稳定世代与变化指纹分开：**
  - `source_generation` = 稳定文件身份（volume serial + file id + creation time）+ 持久化的 `table_generation` 整数。`table_generation` 首次发现时分配，**只有确认身份断裂**（文件被替换、行身份不连续、管理员重置）并完成全表核对后才 +1。普通追加/checkpoint **不改变**它。
  - `table_fingerprint` = 大小/mtime/WAL salt/`MAX(local_id)`/`COUNT(*)`/页哈希 + 首尾各 10 行锚点哈希。它只用于发现“这张表可能变了”，**不参与来源键**，因此常规追加不会造成零 ID 消息重复。
- **变化表做行级核对：** 指纹变化时，不能只从高水位继续；对该表进入 `reconciling` 状态，做全表行级扫描，按来源键 + `content_hash` 对齐；完成前该表游标不前进，运行标 partial。
- 同大小重建/原位更新即使 `MAX/COUNT` 不变，也会被指纹或每日全表核对发现；每日对白名单会话做一次全表核对（可配置），覆盖旧低 ID 补录和原位更新。
- 若稳定世代无法计算、身份断裂无法确认或分片覆盖不确定，标 `partial` 并冻结该表游标，不假装成功；确认断裂后才换代。
- 分页/聊天排序用复合键 `(create_time, messages.id)`，避免同秒消息和迟到消息乱序。
- 停机期间错过的多次触发合并成一次运行。
- `server_id` 为 0 的来源在 `source_generation` 缺失时不得写入；宁可失败并提示，也不生成可能冲突的来源键。

### 8.4 解析

- `base_type = local_type & 0xFFFFFFFF`，`sub_type = local_type >> 32`。
- 发送者：`Name2Id` 映射；群聊内容前缀 `wxid:\n` 作为兜底；系统/撤回消息（10000/10002）不归为“我”，发送者留空或 `system`。
- `is_self`：普通消息中 `sender_username == self_username` 或 `real_sender_id == 1`；系统消息恒为 false。
- `content_json` 按类型解析并脱敏：
  - appmsg：`appmsg_type`、`title`、`url`、`filename`、`quote`（refermsg）
  - location：`lat`、`lng`、`label`、`poi`
  - voip：通话状态/时长
  - image/video/voice：尺寸、时长、大小
  - 不解析/不写入 `aeskey`、`cdnurl`、`cdnthumburl` 等凭据；这些只留在 `content_raw`
- `content_raw` 保存完整原文，便于以后重建解析。`content_raw`/`source_meta` 只在管理员 API 和基表可见，不进入只读视图。

### 8.5 采集性能

- 只解密被白名单会话涉及的分片；`DBCache`/SnapshotCache 复用未变化分片。
- 批次 500 条；PG `COPY`/`execute_values` 可选，先用 SQLAlchemy bulk upsert。
- **首版单账号、单 Worker、串行采集**；不做多通道并行。定时和手动统一从 `channel_runs` 队列领取。
- 测试模式：`max_messages_per_conversation`、`dry_run`、`since`；真实数据测试只用 1 个私聊、最多 20 条。

## 9. 调度与状态

### 9.1 调度规则

- 通道字段：`interval_minutes`、`window_start`、`window_end`、`weekdays`、`timezone`、`enabled`。
- `next_run_at` 计算：
  - 未启用：`null`。
  - 当前时间在窗口内：`max(now, last_run_at + interval)`。
  - 当前时间在窗口外：下一个窗口开始时间。
  - 支持跨午夜窗口（如 22:00-06:00）；跨夜时“星期”按窗口开始日计算。
  - 时区用 `zoneinfo`，默认 `Asia/Shanghai`；不做夏令时特殊处理。
- **首版单 Worker、单账号、串行采集**；定时与手动运行统一进 `channel_runs` 队列，由同一个领取循环处理。
- worker 每 5 秒扫描 `enabled AND next_run_at <= now()`，同时扫描 `status=pending` 的手动运行。
- 领取：`SELECT ... FOR UPDATE SKIP LOCKED`，把通道标记为运行中，插入/更新 `channel_runs`，写入 `lease_owner`、`lease_expires_at`、`lease_generation`。
- **批次提交与收尾必须在同一事务内锁行：** `SELECT channel, run FOR UPDATE`，校验 `status=running`、`lease_generation` 未变、`lease_expires_at > now()`、`whitelist_version` 与运行时快照一致；然后写消息/来源/游标/计数并提交。任一校验失败，整批回滚并中止本轮。
- 心跳续租、收尾也校验 `lease_generation`；租约过期后旧执行者的提交必须失败。另一个 worker 回收时锁 run 行、递增 generation、改写 owner/expiry，旧执行者立即失去资格。
- 白名单修改/启停通道也锁 channel 行并递增 `whitelist_version`；正在运行的旧范围在下一批提交时失败，下一轮按新白名单执行。
- 运行完成后：更新通道 `last_run_*`、连续失败计数、计算 `next_run_at`；若下次时间落在窗口外，移到下一个窗口开始。
- 手动“立即抓取”：插入 `channel_runs(trigger=manual, status=pending)`；不改变周期计划；暂停的通道仍允许手动运行，但界面上要明确提示。
- 暂停：`enabled=false`，`next_run_at=null`；不取消正在运行的 run，管理员可在运行详情里取消。恢复时重新计算下一次窗口内时间。
- 首版不做星期排程；`weekdays` 字段预留，UI 固定“每天”。

### 9.2 状态展示

- 通道列表：启用、下次抓取、最近抓取、最近状态、最近新增、白名单会话数、API 端口。
- 运行详情：触发方式、开始/结束、耗时、会话数、扫描/新增/跳过、错误、日志。
- Dashboard：启用通道数、今日新增、最近失败、下次任务。

## 10. Web 界面

技术栈：Vue 3 + Vite + TypeScript + Pinia + Vue Router + TailwindCSS + DaisyUI + lucide-vue-next。中文界面，默认浅色，支持深色。

### 页面

1. **登录**：管理员账号密码；错误提示；登录后跳转。
2. **概览**：统计卡片、通道状态表、最近运行、快捷“立即抓取”。
3. **通道列表**：搜索/筛选；启用开关；状态徽章；新建通道。
4. **通道编辑**（分步或标签页）：
   - 基本信息：名称、账号、描述。
   - 白名单：搜索框；`全部/私聊/群聊` 筛选；多选列表显示最新备注名、username、类型；已选 chips；支持“全选当前筛选”。
   - 计划：启用、频率、时间段、星期、时区；显示“下次抓取”预览。
   - 通知：继承全局/自定义；失败阈值。
   - 保存并启用。
5. **通道详情**：
   - 顶部：状态、下次/最近、立即抓取、暂停/启用、编辑。
   - 会话列表：每个白名单会话一行，显示类型、最新备注、最后消息时间、归档条数。
   - 点击会话 → 聊天视图。
6. **聊天视图**：
   - 左侧会话列表（可折叠），右侧消息时间线。
   - 日期分隔、发送者、气泡左右分布、群聊显示发送者、系统消息居中。
   - 消息类型：文本、图片占位、文件卡片、链接卡片、引用、位置、语音/视频、表情、通话、系统/撤回。
   - 向上加载更早；会话内搜索；消息详情抽屉（管理员可见原始 XML）。
7. **运行记录**：筛选通道/状态/时间；表格；详情抽屉含日志。
8. **设置**：
   - 账号与微信数据目录（只读展示 + 测试连接）。
   - 数据库连接（只读展示 + 测试；修改需改 `.env` 并重启）。
   - 通知（SMTP、收件人、阈值、冷却、测试邮件）。
   - API 令牌（创建/撤销/最近使用）。
   - 读取视图说明与连接示例。
   - 安全（修改管理员密码、会话超时）。

### 线框

```text
┌ 侧栏 ──────────┬ 主区 ────────────────────────────────────────┐
│ 概览            │ 通道：服务台信息抓取     [立即抓取] [编辑]     │
│ 通道            │ 下次 14:35 · 上次 14:30 成功 · 新增 12         │
│ 运行记录        │ ┌ 会话 ─────────┬ 消息时间线 ──────────────┐ │
│ 设置            │ │ 私聊 · 张三     │ 2026-12-05               │ │
│                 │ │ 群聊 · 服务台   │  [张三] 你好             │ │
│                 │ │                │        [我] 收到          │ │
│                 │ └────────────────┴──────────────────────────┘ │
└─────────────────┴──────────────────────────────────────────────┘
```

## 11. API 与数据库读取

### 11.1 管理 API（会话登录）

```text
POST   /api/v1/auth/login
POST   /api/v1/auth/logout
GET    /api/v1/auth/me

GET    /api/v1/dashboard
GET    /api/v1/accounts
POST   /api/v1/accounts/{id}/sync-metadata

GET    /api/v1/channels
POST   /api/v1/channels
GET    /api/v1/channels/{id}
PUT    /api/v1/channels/{id}
DELETE /api/v1/channels/{id}
POST   /api/v1/channels/{id}/run
POST   /api/v1/channels/{id}/pause
POST   /api/v1/channels/{id}/resume
POST   /api/v1/channels/{id}/rotate-token

GET    /api/v1/channels/{id}/sources
GET    /api/v1/channels/{id}/runs
GET    /api/v1/channels/{id}/messages?conversation_id=&before=&limit=
GET    /api/v1/messages/{id}

GET    /api/v1/contacts?kind=&q=&limit=
GET    /api/v1/runs?channel_id=&status=&limit=
GET    /api/v1/runs/{id}/logs

GET    /api/v1/settings
PUT    /api/v1/settings/notifications
POST   /api/v1/settings/notifications/test
GET    /api/v1/tokens
POST   /api/v1/tokens
DELETE /api/v1/tokens/{id}
```

### 11.2 通道级只读 API（独立参数 + 端口）

每个通道创建时生成一次性 `channel_token`（只存哈希）和唯一 `api_port`（默认 8801 起自动分配；可设为共享主端口）。

端口监听器在 **web 启动时一次性绑定**；首版不做运行时动态启停。创建/修改通道端口后需要重启 web 才生效。端口冲突时该通道 API 标记为 `unavailable`，在通道页显示具体错误；**不静默回退**到主端口。监听器只绑定配置的 host，默认 `127.0.0.1`。

```text
GET http://<host>:<channel_port>/v1/health
GET http://<host>:<channel_port>/v1/sources
GET http://<host>:<channel_port>/v1/messages?conversation_id=...&before=...&limit=50

Header: X-Channel-Token: <token>
```

- 令牌只走请求头，避免出现在 URL、访问日志和浏览器历史里。
- 令牌与通道绑定，可轮换/撤销；哈希入库，明文只在创建时显示一次。

- 只读，只返回该通道白名单内的会话和消息；每次查询都 join 当前 `channel_sources`，撤权立即生效。
- 返回 `content_text` 和脱敏的 `content_json`；不返回 `content_raw`/媒体密钥。
- 端口监听器随 web 启动绑定；冲突时通道 API 不可用并显示错误，改端口后需重启 web。
- 若 `api_port` 为 null，则使用主端口下的 `/api/channel/v1/*`；这是显式配置，不是冲突回退。

### 11.3 PostgreSQL 只读视图与按通道角色

**默认：每个通道一个只读角色 + 一个只读 schema。** 这样直接连 PG 也不能跨通道读取。

- 创建通道时生成 `channel_<slug>` schema 和 `wa_channel_<id>` 角色；视图 `v_sources`、`v_messages` 内部固定 `channel_id = <id>` 并 join 当前 `channel_sources`，撤白名单立即生效。
- 角色只获这些视图的 `SELECT`；不授予基表、`message_raw`、`source_meta`、SMTP/令牌字段的任何权限；执行 `REVOKE ALL ... FROM PUBLIC`。
- **撤权流程：** 先 `ALTER ROLE ... NOLOGIN`，对 `pg_stat_activity` 中该角色的会话执行 `pg_terminate_backend`，确认旧连接退出，再提交白名单变更，最后恢复 `LOGIN`。否则 `REPEATABLE READ` 的旧事务仍会读撤权前的白名单快照。
- 角色密码随机生成，`channel_db_roles.password_encrypted` 加密存储；只在创建/轮换时显示一次。删除通道时 drop schema/role。
- 验收必须包含“撤权前开启的 REPEATABLE READ 长事务”：撤权后该事务不能继续读到被撤会话。
- 可选的实例级 `wechat_archive_reader` 只读角色只给受信任的内部程序，默认不创建；它的存在不改变通道角色的隔离。
- 两个重叠通道验收：通道 A 的角色查询 `v_messages` 只能看到 A 的白名单；撤掉会话后，A 的 token 和 A 的 PG 角色都读不到。

```sql
SELECT * FROM v_messages
WHERE channel_id = 1
  AND create_time >= now() - interval '7 days'
ORDER BY create_time DESC
LIMIT 100;
```

- 视图只暴露可读字段，不暴露 `content_raw`、`source_meta`、SMTP 密码、API 哈希。
- 外部程序用只读角色连接；连接示例写入 README。

## 12. 通知

- 全局通知设置：SMTP host/port/TLS/username/password/from/recipients、失败阈值、冷却时间、通知事件（failed/partial/recovered）。
- 通道可覆盖阈值或关闭通知。
- 触发：`channels.consecutive_failures` 达到阈值，且距 `channels.last_notified_at` 超过冷却时间；计数和上次通知时间持久化，重启不丢。
- 成功/部分成功后把连续失败计数清零；恢复通知可选。
- 邮件正文只含通道名、运行时间、状态、数量、错误摘要；不含聊天正文。
- SMTP 未配置时，写 `notification_events(status=skipped)`，UI 显示“未配置邮件”。
- 密码用 `cryptography.Fernet` 加密，密钥来自 `ARCHIVE_SECRET_KEY`；UI 只显示掩码。
- 后续可扩展 webhook/飞书，表结构预留 `kind` 和 `recipients`。

## 13. 安全与隐私

- `.env` 不提交；`.gitignore` 增加 `.env*`、`.venv311/`、`web/node_modules/`、`web/dist/`。
- 日志不写聊天正文、数据库密码、API token、媒体密钥。
- 管理员密码 bcrypt/argon2 哈希，存 `admin_users`；首次启动用 `.env` 的 `ARCHIVE_ADMIN_PASSWORD` 创建。
- 会话 cookie `HttpOnly + SameSite=Lax + Secure(HTTPS 时)`；状态修改接口校验 CSRF token。
- 登录失败限速（内存计数，5 次/5 分钟/IP）；API 令牌可撤销、可设过期。
- 通道端口监听器随 web 启动绑定，不在运行时动态启停；冲突时该通道 API 不可用并显示错误。
- Windows 上在 `bind` 前设置 `SO_EXCLUSIVEADDRUSE`，关闭 `allow_reuse_address`；绑定成功后把同一个 socket 交给 HTTP 服务，消除“先探测再监听”的竞争窗口。
- 通道只读 API 只绑配置的 host；默认 `127.0.0.1`，局域网访问需显式改 `0.0.0.0` 并配置防火墙/HTTPS。
- 管理 API 的所有写请求校验 `Origin` + CSRF token；通道 API 只认本通道 token。
- 只读数据库角色只授予显式列视图的 `SELECT`；基表、`message_raw`、SMTP/令牌字段不可见；执行 `REVOKE ALL ... FROM PUBLIC` 并核查 schema 默认权限。
- 采集进程使用专用 Windows 账号/配置路径，避免读到其他用户目录；SQLite 缓存目录权限限制。
- `content_raw`/`source_meta` 缺失时，公开视图和通道 API 返回空并标记不可用，**不回退**到原始 XML 或媒体凭据。

## 14. 部署与运维

### 首次部署

```powershell
cd D:\All\xinju\wechat-cli
py -3.11 -m venv .venv311
.\.venv311\Scripts\python.exe -m pip install -e ".[server]"
copy .env.example .env
# 编辑 .env：DATABASE_URL、ARCHIVE_SECRET_KEY、管理员密码
.\.venv311\Scripts\python.exe -m wechat_archive db upgrade
.\.venv311\Scripts\python.exe -m wechat_archive
```

### 进程

- `python -m wechat_archive`：启动 web + worker（默认）。
- `python -m wechat_archive --web-only`：只启动 Web/API。
- `python -m wechat_archive --worker-only`：只启动采集。
- `start.ps1`：创建/激活 venv、迁移、启动；可选 NSSM 注册服务。
- 日志：`logs/web.log`、`logs/worker.log`，按天轮转；`run_logs` 表保留最近 N 天。

### 数据库迁移

- Alembic；`alembic upgrade head`。
- 迁移脚本可重复执行；测试库 `wechat_message_test` 单独跑。
- 只读视图和角色用独立 SQL 脚本，可重复执行。

## 15. 测试与验收

### 自动化测试

- 解析器：文本、zstd 图片、链接/文件/引用 appmsg、位置、通话、系统/撤回、群聊发送者前缀、`server_id=0`。
- 采集：合成 SQLite 消息库；多分片；重复运行不重复写入；游标前进；迟到消息；表重建重置。
- API：通道 CRUD、白名单、调度计算、运行领取、权限、通道 token、分页。
- 前端：`npm run build`；关键组件单测（可选）；Playwright 登录/建通道/看聊天/看运行。
- 数据库：迁移在空库和已有库上都能执行；只读角色只能查视图。

### 真实数据轻量测试

- 只选 1 个私聊 + 最多 20 条消息；`dry_run` 先跑一遍看解析结果。
- 不触发全量回填；不读取无关分片。
- 测试后清理测试通道和测试数据（或保留在测试库）。

### 验收标准

1. 默认启动后不采集任何消息；创建并启用通道后才开始。
2. 白名单按最新备注名选择和展示；私聊/群聊可混合。
3. 同一通道重复运行、重启补跑、跨分片重复，消息表不重复。
4. 通道页显示下次/最近抓取、状态、数量、错误。
5. 聊天页按通道 → 会话分开，气泡时间线与微信类似。
6. 每个通道有唯一 token 和端口；外部可只读获取该通道消息；PG 只读视图可查同一数据。
7. 连续失败达到阈值后产生通知事件；SMTP 配置后可发邮件。
8. 现有 CLI 5 项测试继续通过；新增后端/前端测试通过。

### 关键故障注入验收

1. 采集中触发 checkpoint、WAL 重置和分片缺失：已提交数据完整；失败分片的游标冻结，运行标 partial，不把漏采当成功。
2. 混合“跨分片同 server_id、零 ID 补号、旧低 ID 补录、同名更高 MAX 重建”：重跑后内容、来源和去重结果正确；身份不确定的候选被保留并标记。
3. 两个重叠通道采集中撤白名单并回收租约：旧执行者提交失败；另一路正常补跑；撤权后原通道 token 和该通道的 PG 只读角色都读不到该会话。
4. 同一卷上正常 checkpoint/追加不改变 `source_generation`；表被原位重建/同大小重建时，指纹触发全表核对，零 ID 消息不重复、旧低 ID 补录不丢。
5. WAL 当前世代中段校验失败时运行标 partial 且游标冻结；撤权前开启的 REPEATABLE READ 长事务在撤权后读不到被撤会话。

## 16. 实施步骤

1. **基础工程**：`wechat_archive` 包、配置、SQLAlchemy 模型、Alembic、健康检查、日志、测试库。
2. **采集核心**：原始读取、解析、去重、游标、元数据同步；合成库测试。
3. **Worker**：调度循环、运行领取、状态、重试、通知事件；测试。
4. **API**：认证、通道 CRUD、白名单、消息/运行/设置、通道 token/端口、只读视图。
5. **前端骨架**：Vue/Vite/Tailwind/DaisyUI、布局、登录、概览。
6. **通道管理 UI**：列表、编辑器、白名单选择器、计划预览。
7. **聊天与运行 UI**：会话列表、气泡时间线、运行日志、设置页。
8. **联调**：真实 PG、轻量真实数据、Playwright 冒烟、只读角色示例。
9. **交付**：启动脚本、README、`.env.example`、最终 Codex 评审。

每一步完成后调用 Codex `gpt-6.2-sol` / `reasoningEffort=high` 评审代码，按意见修改并复审，最多 3 轮。

## 17. 已做的决定（可由评审推翻）

1. 采用方案 B：Web + Worker 两进程，同一代码库，PG 协调。
2. 消息全局归档一次；通道只负责采集策略、白名单视图和 API 凭据；游标共享。
3. 调度用数据库轮询 + 行锁，不引入 Redis/APScheduler。
4. 白名单存 `conversation_id`，展示时 join 最新联系人备注；联系人消失时保留最后已知名称。
5. 每个通道默认分配独立只读端口；可显式改为共享主端口；端口在 web 启动时绑定，冲突标记不可用，改端口后重启生效。
6. 第一版只归档消息与媒体元数据，不下载媒体原件；`content_json` 脱敏，媒体凭据只留 `message_raw`。
7. 单管理员 + 只读 API 令牌；管理员存 `admin_users`，首次启动由 env 创建。
8. 后端 FastAPI + SQLAlchemy 2 + psycopg 3 + Alembic；前端 Vue 3 + Tailwind + DaisyUI。
9. 中文界面；DaisyUI 浅色/深色。
10. 首版通知只做全局 SMTP 连续失败告警；webhook 预留。
11. 元数据同步（session/contact）与消息采集分离；默认只同步元数据以填充白名单，不写消息。
12. 首版单账号、单 Worker、串行采集；多账号/并行/星期排程/搜索/富媒体卡片后置。
13. 快照优先 VSS；复制路径显式标 best_effort/partial；分片清单持久化，覆盖不确定时标 partial。
14. 来源唯一键包含稳定 `source_generation`；`table_fingerprint` 只用于发现变化；变化表做全表行级核对，身份不确定时保留候选。
15. 每通道可选独立只读 PG 角色/schema；默认不创建实例级共享只读角色；撤权先终止该角色会话再提交。
16. `table_generation` 持久化，只有确认身份断裂并完成全表核对后才递增；首尾锚点只进 `table_fingerprint`，不进来源键。

## 18. 留给实现者的空间

- 具体消息类型的渲染细节（文件卡片、链接卡片、引用样式）可按 Moect/微信的视觉调整。
- 看板图表、搜索高亮、消息导出等可以后续迭代。
- 媒体下载、语音转写、AI 摘要不在第一版。
- 若单进程部署更受偏好，可把 worker 作为 web 的子进程/线程启动；接口不变。
