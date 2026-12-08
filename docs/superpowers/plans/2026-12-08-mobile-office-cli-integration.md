# 移动办公 CLI 与归档平台集成实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 在现有归档平台中加入可独立运行的 `mobile-office-cli`，并让同一工作台按账号来源归档微信和移动办公群聊。

**Architecture:** 在 `wechat_archive.mobile_office` 内实现可复用的只读 SQLCipher 数据源、Click CLI 和来源账号枚举。保留微信默认路径和现有 CLI/API 契约，通过新增来源标识、外部消息 ID、来源游标字段与 Alembic 迁移让统一 Worker 安全分发 Mobile Office 群聊采集。Web 通道编辑由指定的 Pi DeepSeek 前端子代理负责。

**Tech Stack:** Python 3.10+, Click, SQLAlchemy, psycopg/PostgreSQL, Alembic, FastAPI, Vue 3.5, TypeScript, Pinia, Vite, PyInstaller, Windows SQLCipher x64 DLL.

**Spec:** `docs/superpowers/specs/2026-12-08-mobile-office-cli-integration-design.md`

## 实施记录

- 已交付双 CLI 入口、Windows 构建、来源账号与群同步、PostgreSQL 迁移、Worker 分发及 Material Design 3 Expressive 工作台。
- 独立问答审查覆盖批次回滚、租约检查、表重建与断点恢复。Worker 在本轮首次分页时固定行号上界，每页在同一个 SQLite 只读事务中读取表指纹、续读锚点和消息。
- Windows 产物通过合成 SQLCipher 库验证，PostgreSQL 测试覆盖 Worker 调度入口及账号重复发现。正式库已在本机完成端到端归档验收（`init` → 创建通道 → 首次抓取 → 阅读）。前端已验证自动化测试、类型检查和构建，浏览器目视验收待补。

## 全局约束

- 原生数据根目录通过 `MOBILE_OFFICE_DATA_DIR` 配置，默认不推断账号目录，不按最近修改时间切换账号。
- SQLCipher 以 SQLite `READONLY` 方式打开库。凭据默认由账号目录名推导并读取时开库验证，仅存内存、不落盘；`MOBILE_OFFICE_KEYS_FILE` 是可选覆盖文件，按不透明账号 ID 查找。
- 平台账号身份存储为来源类型和稳定不透明标识，账号目录中的手机号不得写入日志、API 标识或游标。
- 移动办公 `timeStamp` 使用毫秒 Unix 时间，归档时按 UTC 转换，精确到毫秒。
- 群消息表可在首次建群后才出现。白名单群没有 `messageGroup_<id>` 表时视为暂无本地消息。
- `msgId` 优先，`uuid` 回退作为移动办公外部消息身份。两者缺失、SQLite 锁定或来源连续性不明时，不推进该群游标。
- 旧中移数据库、JSON、通道、令牌和游标不迁移。
- `wechat-cli`、现有微信账号身份、API 和现有通道行为保持兼容。
- 前端遵循 [Material Design 3](https://m3.material.io/) 并复用 `web/src/style.css` 与现有 M3 Expressive 组件体系。
- 移动办公图片、语音、视频和文件仅显示类型占位，不调用微信图片回填或客户端补采流程。
- 不在新表或日志中保存原始聊天正文之外的凭据、SQLCipher 密钥或完整手机号。
- CLI 与服务端均以环境变量 `ARCHIVE_SECRET_KEY` 作为 HMAC-SHA256 密钥，对账号目录名提取的 ASCII 数字串计算 `mobile-office:v1:<hex>`。CLI 不加载服务端配置模块，直接读取该环境变量；缺少密钥时 `accounts` 明确返回“未能计算平台 ID”，不得以其他随机 ID 绑定平台。与平台共用密钥时，CLI 和服务端账号 ID 完全一致。
- Mobile Office 表代际由 reader 作为 `MobileOfficeTableFingerprint` 返回，含规范数据库文件身份、`schema_version`、消息表 `rootpage` 与建表 SQL SHA-256。游标保存 fingerprint、generation 和末行 `(local_id, external_id)` 锚点。
- `SyncCursor` 复用现有 `reconcile_status`、`old_range_count`、`reconcile_local_id`、`table_generation` 与 `table_fingerprint` 记录跨重启 reconcile；仅新增 `last_source_message_id`。表代际变化时停止正常增量并从行号零分批重扫，每个成功批次原子保存 reconcile 位置，完成后切回增量。
- 内容映射契约：SQLCipher 查询返回的 `contentBuffer` 按 UTF-8 解析。`text/funguide/notice` 保存原文本；已知非文本类型写固定中文占位，不把 `annex` 当媒体路径读取；未知类型写 `[移动办公消息：<contentType>]` 并在 `content_json` 保留原始 `contentType`。NULL 转为空串。非 UTF-8 字节不做有损替换，存为 `MessageRaw` base64，正文用类型占位；身份或时间戳无效时冻结本群游标。

## 文件职责

| 文件 | 职责 |
| --- | --- |
| `wechat_archive/mobile_office/__init__.py` | 来源包导出与版本常量 |
| `wechat_archive/mobile_office/reader.py` | SQLCipher 只读连接、账号/群发现、消息页读取和结构化数据模型 |
| `wechat_archive/mobile_office/cli.py` | `accounts`、`sessions`、`history` Click 命令和 JSON/text 输出 |
| `wechat_archive/mobile_office/identity.py` | 不透明来源账号标识和安全显示名 |
| `wechat_archive/config.py`、`.env.example` | 移动办公数据根目录、SQLCipher DLL 配置及验证 |
| `pyproject.toml` | `mobile-office-cli` 安装入口 |
| `build_windows.py` | 独立 Mobile Office CLI EXE 的构建输入、DLL 定位和打包 |
| `wechat_archive/db/models.py` | 账号来源、外部消息 ID 和移动来源游标锚点 |
| `migrations/versions/` | 现有账号回填和来源字段迁移 |
| `wechat_archive/collector/reader.py` | RawMessage 的可选外部字符串消息 ID 与 UTC 毫秒时间 |
| `wechat_archive/archive/writer.py` | 外部 ID 查重、唯一冲突检测和重复/重建时 upsert |
| `wechat_archive/archive/cursors.py` | 原子保存游标位置与最后确认的外部消息 ID |
| `wechat_archive/services/accounts.py`、`wechat_archive/archive/service.py` | 按来源同步账号及会话元数据 |
| `wechat_archive/worker/executor.py` | 根据账号来源分发采集，复用租约、合批及每群锁 |
| `wechat_archive/api/routes.py`、`wechat_archive/api/schemas.py` | 来源账号列举、群同步、CLI 数据域禁用媒体任务 |
| `web/src/types.ts`、`web/src/views/ChannelEditorView.vue` | 来源选择、来源账号选择、按来源同步会话的 M3 通道表单 |
| `web/src/views/ChannelDetailView.vue`、`web/src/components/ChatMessageBody.vue` | 来源标签与按来源显示消息/媒体功能 |
| `tests/unit/`、`tests/archive/` | reader、identity、writer、migration、worker、API 和 Web 行为覆盖 |

## 实施任务

### Task 1：SQLCipher 只读来源模块

**负责人：** 后端

**Files:**
- Create: `wechat_archive/mobile_office/__init__.py`
- Create: `wechat_archive/mobile_office/__main__.py`
- Create: `wechat_archive/mobile_office/reader.py`
- Create: `wechat_archive/mobile_office/identity.py`
- Modify: `wechat_archive/config.py`
- Modify: `.env.example`
- Create: `tests/unit/test_mobile_office_reader.py`
- Create: `tests/unit/test_mobile_office_identity.py`

**接口：**

```python
@dataclass(frozen=True)
class MobileOfficeAccount:
    account_id: str
    display_name: str
    account_dir: Path

@dataclass(frozen=True)
class MobileOfficeGroup:
    group_id: str
    display_name: str
    table_name: str | None
    has_local_messages: bool

@dataclass(frozen=True)
class MobileOfficeMessage:
    local_id: int
    external_id: str
    timestamp_ms: int
    sender_id: str
    sender_name: str
    is_self: bool
    content_type: str
    base_type: int
    msg_type: str
    content_text: str
    content_json: dict[str, object]
    content_raw: str

@dataclass(frozen=True)
class MobileOfficeReadPage:
    items: list[MobileOfficeMessage]
    next_after_local_id: int
    has_more: bool
    scanned: int
    table_fingerprint: MobileOfficeTableFingerprint | None
    anchor_external_id: str | None

@dataclass(frozen=True)
class MobileOfficeTableFingerprint:
    file_identity: str
    schema_version: int
    rootpage: int
    create_sql_sha256: str

class MobileOfficeReader:
    def list_accounts(self) -> list[MobileOfficeAccount]: ...
    def list_groups(self, account_id: str) -> list[MobileOfficeGroup]: ...
    def read_messages(
        self, account_id: str, group_id: str, after_local_id: int, limit: int
    ) -> MobileOfficeReadPage: ...
    def table_fingerprint(self, account_id: str, group_id: str) -> MobileOfficeTableFingerprint | None: ...
    def table_anchor(self, account_id: str, group_id: str, local_id: int) -> tuple[int, str] | None: ...
```

- [ ] 使用合成账号验证开库凭据按不透明账号 ID 查找，并覆盖缺少凭据和账号不匹配。
- [ ] 写 `READONLY` 库打开测试，确保没有 `-wal` checkpoint、数据库写入或 SQL DDL。
- [ ] 模拟 `sqlite3_step()` 返回 `SQLITE_BUSY`，断言 `query()` 抛出来源读取异常而不是把部分结果或空列表当作成功。
- [ ] 用合成 SQLCipher 库测试 `groups` 表读取、九个已验证消息字段、msgId/uuid 回退、毫秒时间、发送者和图片/语音/文件占位。
- [ ] 测试表名只能匹配 `messageGroup_<数字>`，群 ID 按参数绑定而不是拼接成 SQL 标识符。
- [ ] 测试账号扫描不择最近更新时间，调用方必须传入明确的不透明账号 ID。
- [ ] 实现 DLL 按显式配置加载，无法加载时报告非敏感的具体配置错误。
- [ ] 实现群表缺失返回 `has_local_messages=False`，不伪造空数据库错误。
- [ ] 用项目 Python 解释器运行 `pytest tests/unit/test_mobile_office_reader.py tests/unit/test_mobile_office_identity.py -q`。

### Task 2：统一 Python/Click CLI 与 Windows 入口

**负责人：** 后端

**Files:**
- Create: `wechat_archive/mobile_office/cli.py`
- Modify: `pyproject.toml`
- Modify: `build_windows.py`
- Create: `tests/unit/test_mobile_office_cli.py`

**接口：**

```text
mobile-office-cli accounts [--format json|text]
mobile-office-cli sessions --account ACCOUNT_ID [--format json|text]
mobile-office-cli history --account ACCOUNT_ID --group GROUP_ID
                          [--after-local-id ID] [--limit 1..500]
                          [--format json|text]
```

- [ ] 写 Click CliRunner 测试，核对三个命令、必需账号参数、默认 JSON、stderr 错误和非零退出码。
- [ ] 注册入口 `mobile-office-cli = "wechat_archive.mobile_office.cli:cli"`，保留现有 `wechat-cli` 入口原样。
- [ ] CLI 输出仅给 `account_id` 和安全显示名，不回显目录手机号或密钥。
- [ ] 分页输出包含 `items`、`has_more`、`next_after_local_id`、`scanned`、`warnings`。
- [ ] CLI 单独运行不导入 `pydantic-settings`、FastAPI、PostgreSQL 驱动或 Web 运行时，SQLCipher 使用 Click 之前延迟加载。
- [ ] 在 `build_windows.py` 增加单独的 `mobile-office-cli` PyInstaller spec，构建时从显式配置获取 SQLCipher DLL，并验证 DLL 位数为 x64。
- [ ] Mobile Office 构建使用 `build/mobile-office-cli` 与 `dist/mobile-office-cli` 独立目录，构建任务不递归清理仓库根的 `build`、`dist` 或 `__pycache__`。
- [ ] 为消息页设置 500 条硬上限，超界参数返回 usage error。
- [ ] 在 `wechat_archive/mobile_office/__main__.py` 调用 Click CLI，使 `python -m wechat_archive.mobile_office --help` 可用。另用 `pip install -e .` 验证安装后的 `mobile-office-cli --help` console script。
- [ ] 运行 `pytest tests/unit/test_mobile_office_cli.py -q`。

### Task 3：来源账号、外部消息身份和游标迁移

**负责人：** 后端

**Files:**
- Modify: `wechat_archive/db/models.py`
- Modify: `wechat_archive/collector/reader.py`
- Modify: `wechat_archive/archive/cursors.py`
- Create: `migrations/versions/<revision>_mobile_office_source.py`
- Create: `tests/archive/test_mobile_office_migration.py`
- Create: `tests/archive/test_mobile_office_writer.py`

**接口：**

```python
@dataclass
class RawMessage:
    ...
    source_message_id: str | None = None
    create_time: int | float = 0  # Unix epoch seconds, may include milliseconds
```

- [ ] 写迁移测试，检查既有账号标为 `wechat`，`wxid` 与原 ID 不变。
- [ ] 增加 `Account.source_type`、`Account.source_identity` 和复合唯一约束，既有账号设为 `wechat` 且 `source_identity=wechat:<wxid>`。`wxid` 唯一字段和既有 API 不变，移动办公账号使用稳定的 `mobile-office:v1:<HMAC>` 内部 wxid。
- [ ] 移动账号 `source_identity` 按全局约定计算：提取账号目录名中的 ASCII 数字，使用 UTF-8 `ARCHIVE_SECRET_KEY` 作 HMAC-SHA256 key，对 UTF-8 字节串 `mobile-office:v1\0<digits>` 计算摘要，并以 `mobile-office:v1:<hex>` 编码。CLI 直接读同一环境变量，无需导入服务端依赖，输出完全相同的账号 ID。账号 API 不序列化 `source_identity`，不记录原始目录名。`Account.db_dir` 对移动办公保持 `NULL`。
- [ ] 增加 `Message.source_message_id: String(255) | None` 和可选唯一索引，唯一范围为 `(account_id, conversation_id, source_message_id)`。reader 检查字符串非空且不超过 255 字符，超限视为身份错误并冻结该群游标。
- [ ] 增加 `SyncCursor.last_source_message_id` 用于验证表行号锚点，旧游标字段默认 null。现有 reconcile 状态字段 (`reconcile_status`、`old_range_count`、`reconcile_local_id`、`table_generation`、`table_fingerprint`) 已可保存重建阶段及进度，迁移仅补外部消息 ID。
- [ ] 将 `RawMessage.create_time` 精度扩展到 epoch seconds float，`_as_datetime` 保留毫秒并显式使用 UTC。
- [ ] 单条和批量 writer 在写入前按外部 ID 查重。已存在同 ID 同内容返回 existing，外部 ID 相同但内容冲突返回 conflict，不覆盖记录。
- [ ] 单条和批量 writer 保留当前微信 `server_id` 与 `source_generation/local_id` 去重分支。
- [ ] 用 PostgreSQL 集成测试验证外部 ID 跨表 generation 重建仍只产生一条消息。
- [ ] 运行 `pytest tests/archive/test_mobile_office_migration.py tests/archive/test_mobile_office_writer.py -q`。

### Task 4：账号与群元数据同步

**负责人：** 后端

**Files:**
- Modify: `wechat_archive/services/accounts.py`
- Modify: `wechat_archive/archive/metadata.py`
- Modify: `wechat_archive/api/routes.py`
- Modify: `wechat_archive/api/schemas.py`
- Create: `wechat_archive/services/mobile_office_accounts.py`
- Create: `tests/archive/test_mobile_office_accounts.py`

- [ ] 写测试，向 `/api/v1/accounts` 返回 `source_type` 和安全显示名，已有客户端只读取 `id/wxid/display_name` 仍通过。
- [ ] 写测试，`POST /api/v1/accounts/{id}/sync-metadata` 对微信调用原逻辑，对移动办公调用本地群同步逻辑。
- [ ] 实现账号 ID，基于 `ARCHIVE_SECRET_KEY` HMAC 生成账号来源身份，不记录原始目录名。
- [ ] 同步 `groups.name/uri` 到该账号的 `Contact` 和 `Conversation`，kind 为 group，username 使用稳定 group ID。
- [ ] 缺少消息表的群同样同步到会话列表，允许用户将新群先加入白名单。
- [ ] 返回群数量、新增/更新数量和每个群是否存在本地消息，不返回手机号。
- [ ] 运行相关账号、元数据和 API 单测。

### Task 5：Worker 移动办公采集分发与事务游标

**负责人：** 后端

**Files:**
- Modify: `wechat_archive/worker/executor.py`
- Modify: `wechat_archive/archive/service.py`
- Modify: `wechat_archive/archive/cursors.py`
- Modify: `wechat_archive/collector/reader.py`
- Modify: `tests/archive/test_executor.py`
- Create: `tests/archive/test_mobile_office_executor.py`

- [ ] 写测试，现有 `wechat` 账号仍进入 `execute_runs` 原始微信快照路径。
- [ ] 写测试，`mobile_office` 账号不调用微信 `discover_account_paths` 或微信 snapshot。
- [ ] 移动办公采集只处理已纳入通道的群 ID 并集。无 `messageGroup_<id>` 的群记录为 0 新消息并保持可重试。
- [ ] 每个群使用现有账号级 advisory lock。读取最多 500 条，`id > cursor.last_local_id ORDER BY id ASC LIMIT 501`，多读一条确认 `has_more`，每批至多提交前 500 条。
- [ ] 每批消息、`MessageSource`、`Message.source_message_id` 和 `SyncCursor.last_local_id/last_source_message_id` 在同一个 `Session` 事务提交。
- [ ] 读取页的 `SQLITE_BUSY`、非连续页、缺少外部 ID 或 unique identity 冲突时回滚该批并冻结本群游标，其他群继续。
- [ ] 表代际指纹至少包含 `DataBases_msg.db` 的卷/文件身份、SQLite `schema_version`、消息表 `sqlite_master.rootpage` 与表定义摘要。正常插入行不改变代际。游标行附近最多 32 行 `(local_id, external_id)` 作为第二重锚点。
- [ ] 表重建识别。若现有 cursor 的外部消息 ID 与当前 `last_local_id` 行不符，或表代际/锚点不符，将该群标记为 `reconciling`，从 `id=0` 做有界全表分批 reconcile。通过 `source_message_id` upsert 去重。每个批次成功后持久化 reconcile 游标和 generation，重启后继续。完整结束后将该表最后确认 ID 与身份写回正常 cursor。不得因新表最大 ID 已超过旧 cursor 而跳过重建前段。
- [ ] 采集期间沿用 `RunLeaseGuard`。提交每批前复查租约和 whitelist version，停止请求或租约丢失时回滚当前批。
- [ ] 同账号多个定时通道合批时，收集它们白名单的会话并集，每个群读取一次，统计和日志分别归属订阅通道。
- [ ] 写运行测试覆盖崩溃重试、并发领取、空白名单、重叠白名单、群表缺失、坏 ID 冻结、重建表 reconcile。
- [ ] Worker 读取每页返回的 fingerprint 和锚点。外部 ID 不一致、schema/rootpage/SQL 摘要变化或文件身份变化时进入 `reconciling`。每批成功事务写 reconcile 行号、fingerprint、来源 generation 和消息，完成全表后更新正常游标。
- [ ] 写合成数据库测试验证内容映射：文本型 `contentBuffer` 按原 UTF-8 保存；已知媒体类型只保存固定占位，不访问 `annex`；未知类型保存通用占位及 `contentType` JSON；不能 UTF-8 解码的二进制内容用 base64 写入 `MessageRaw`，不做有损转换。NULL、空内容、无效时间戳分别覆盖，身份或时间戳无效冻结本群游标。
- [ ] 运行 `pytest tests/archive/test_mobile_office_executor.py tests/archive/test_executor.py -q`。

### Task 6：范围与媒体 API 防护

**负责人：** 后端

**Files:**
- Modify: `wechat_archive/api/routes.py`
- Modify: `wechat_archive/api/reader.py`
- Modify: `wechat_archive/api/exports.py`
- Modify: `wechat_archive/api/channel_api.py`
- Modify: `wechat_archive/api/channel_ports.py`
- Modify: `wechat_archive/services/channel_db.py`
- Create: `tests/archive/test_mobile_office_media_guards.py`

- [ ] 写测试，对移动办公账号请求 backfill、warmup、共享媒体、独立端口媒体时返回明确 `409/422` 禁用能力响应。
- [ ] 写测试移动办公媒体 API 不尝试从手机号路径、SQLite `annex` 或远端 URL 读取媒体文件。
- [ ] 所有有效的文字消息、filters、pagination、visibility 和 export 对移动办公通道沿用现有接口。
- [ ] 通道 PostgreSQL views 保持只读，不开放 `message_raw`、账号源路径或 source identity 原值。
- [ ] 运行 `/api/channel/v1`、`/v1` 和管理路由的媒体及范围访问测试。

### Task 7：Material Design 3 前端通道和账号来源

**负责人：** Pi DeepSeek v4.1 Flash max

**Interfaces:**

```ts
interface Account {
  id: number;
  wxid: string;
  display_name: string;
  source_type: "wechat" | "mobile_office";
}
```

`GET /api/v1/accounts` returns `source_type`. Existing channel request/response fields remain unchanged. Existing `POST /api/v1/accounts/{account_id}/sync-metadata` dispatches source-specific metadata sync.

**Files:**
- Modify: `web/src/types.ts`
- Modify: `web/src/views/ChannelEditorView.vue`
- Modify: `web/src/views/ChannelDetailView.vue`
- Modify: `web/src/components/ChatMessageBody.vue`
- Modify: `web/src/components/ChannelMediaBackfillCard.vue`
- Modify: `web/src/components/MediaWarmupCard.vue`
- Modify: `web/src/channelRegexUi.test.ts`
- Create: `web/src/mobileOfficeUi.test.ts`

- [ ] Read `/D:/All/xinju/wechat-cli/web/src/style.css`, `web/src/stores/ui.ts`, existing M3 controls, and official Material 3 interaction/component guidance at https://m3.material.io/.
- [ ] Implement source-aware account selection, accessible source label, and a source-aware “同步群聊” action using current `md-*` tokens, filled/tonal/outlined buttons and existing modal/tooltip patterns.
- [ ] Existing channel editing keeps its selected source and account immutable.
- [ ] For mobile office channels, show plain-text messages and type-specific non-clickable media placeholders. Hide/disable media backfill and warmup controls.
- [ ] For WeChat channels, assert existing backfill/warmup behavior and rendering are unchanged.
- [ ] Add frontend tests for account source labels, metadata sync action, hidden mobile media operations, and unchanged WeChat media controls.
- [ ] Run `npm.cmd --prefix web test`, `npm.cmd --prefix web run typecheck`, `npm.cmd --prefix web run build`.
- [ ] Report changed files, tests, build result, screenshots/layout verification gaps, and commit SHA to the root agent.

### Task 8：安装、配置和 Windows 打包

**负责人：** 后端

**Files:**
- Modify: `wechat_archive/config.py`
- Modify: `.env.example`
- Modify: `pyproject.toml`
- Modify: `build_windows.py`
- Modify: `wechat-cli-dist/README.txt`
- Create: `tests/unit/test_mobile_office_config.py`

- [ ] 添加 `MOBILE_OFFICE_DATA_DIR`、`MOBILE_OFFICE_SQLCIPHER_DLL` 和 `MOBILE_OFFICE_KEYS_FILE` 配置。路径展开环境变量，加载时检查原生库架构和凭据格式。
- [ ] 若 SQLCipher DLL 许可证未授权分发，保持 DLL 为外部配置依赖，EXE 启动时显示掩码后的非敏感缺失路径错误。不要下载或覆盖 DLL。
- [ ] 更新 PyInstaller spec 生成，让 `wechat-cli.exe` 行为与命令保持不变，另行生成 `mobile-office-cli.exe` 并只捆绑 Python 代码。
- [ ] 测试新 CLI 在未配置 Mobile Office 数据根或 DLL 时退出码为非零，错误提示指向配置键但不泄漏账号目录。
- [ ] 运行 `pytest tests/unit/test_mobile_office_config.py -q` 和两条 console-script `--help` smoke test。

### Task 9：端到端验收、回归和文档

**负责人：** 后端主代理

**Files:**
- Modify: `README.md`
- Modify: `.env.example`
- Modify: `tests/archive/test_mobile_office_executor.py`
- Modify: `tests/unit/test_mobile_office_cli.py`

- [ ] 合成 SQLCipher 夹具覆盖多个群、群表尚未创建、5000+ 消息页、毫秒时间、`msgId`/`uuid`、图片/文件等类型和重复 ID。
- [ ] 对照已验证真实库基线：9 个现有消息表、31 个群元数据、756 条消息，仅验证字段映射和消息数，不把真实聊天正文复制到 fixture、日志或测试快照。
- [ ] 在真实库上读取一个明确白名单群的一页并把消息正文留在主机本地。只向测试运行记录写结构化计数、耗时、群 ID 哈希、消息类型计数、UTC 时间范围，不记录手机号、群名、发送者或正文。
- [ ] 验收真实客户端仍运行时 WAL 原生只读访问与 SQLite BUSY 行为。
- [ ] 执行后端单元和 archive 测试、前端测试、typecheck、build、CLI help smoke test。
- [ ] 自审 SQLAlchemy model/migration 同步、游标原子提交、来源隔离、移动媒体防护、Material Design 3 令牌使用及微信现有契约。
- [ ] 编写部署步骤，包含 `.env` 路径设置、CLI help、账号列表、群同步、开通道和回滚迁移说明。

## 验收清单

- [ ] `wechat-cli --help` 与现有命令、参数及输出保持一致。
- [ ] `mobile-office-cli` 不依赖 PostgreSQL、FastAPI 或归档服务即可执行 `accounts`、`sessions`、`history`。
- [ ] 移动办公原库只读，服务日志和 CLI 错误无手机号、密钥或聊天正文。
- [ ] account migration 对既有记录幂等，WeChat 账号 API `wxid` 不变。
- [ ] 首次采集从本地最早消息按 ID 分页，后续从成功事务的游标继续。每次提交包含消息、来源消息 ID、Source mapping 与 cursor 锚点。
- [ ] 同一个移动办公来源群重复采集不产生重复历史。
- [ ] 同账号合批按白名单并集只扫一遍，空白名单采集零群。
- [ ] 缺失消息 ID、SQLite BUSY、表重建和锚点漂移会阻止错误游标推进。
- [ ] 移动办公消息在工作台、只读 API、regex filter、scope export 可读；媒体处理接口拒绝移动办公来源。
- [ ] 所有工作台新控件符合 Material Design 3 并沿用当前 M3 Expressive tokens。
- [ ] Windows 构建输出两个可运行 CLI 命令，SQLCipher DLL 缺失时明确失败。
