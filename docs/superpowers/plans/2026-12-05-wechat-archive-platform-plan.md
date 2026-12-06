# 微信聊天归档平台实施计划

对应设计：`docs/superpowers/specs/2026-12-05-wechat-archive-platform-design.md`

原则：每个 Step 完成后跑测试，并调用 Codex `gpt-6.2-sol` / `reasoningEffort=high` 评审；按意见修改后复审，最多 3 轮。Step 内不引入下一步的功能。

## Step 0：基础工程与数据库

**目标**：能启动一个空壳 Web，连上 PG，迁移可重复执行。

- 根 `pyproject.toml` 增加 `[project.optional-dependencies] server`：
  `fastapi`, `uvicorn[standard]`, `sqlalchemy>=2`, `psycopg[binary]`, `alembic`, `pydantic-settings`, `passlib[bcrypt]`, `itsdangerous`, `cryptography`, `email-validator`, `httpx`, `pytest`, `pytest-asyncio`。
- 新增 `wechat_archive/` 包：
  - `config.py`：`.env` 读取、默认 PG URL、web/worker 配置、密钥。
  - `db/base.py`、`db/models.py`、`db/session.py`。
  - `logging.py`：文件 + 控制台，禁止把聊天正文写入日志。
  - `main.py`：FastAPI app factory、`/healthz`、SPA 静态文件占位。
  - `__main__.py`：`db upgrade`、`--web-only`、`--worker-only`、默认同时启动。
- Alembic：`alembic.ini`、`migrations/`，首次迁移包含设计稿 7.1–7.4 的表。
- `sql/readonly_views.sql`、`sql/readonly_role.sql`（先建视图，角色脚本可后置）。
- `.env.example`、`.gitignore` 更新（`.env*`、`.venv311/`、`web/node_modules/`、`web/dist/`、`logs/`）。
- 测试：空库迁移、重复迁移、healthz、配置缺失报错。

**验收**：`.venv311` 安装成功；`alembic upgrade head` 在 `wechat_message_test` 成功；`/healthz` 返回 DB ok。

## Step 1：快照与原始消息读取

**目标**：从真实微信库安全读取一批原始消息，不改 CLI 行为。

- `collector/snapshot.py`：
  - 首选同卷 VSS 影子副本；VSS 不可用才走复制路径，并把快照质量标为 `best_effort`/`partial`。
  - 复制路径记录复制前后文件身份，失败重试最多 3 次；身份相同也不能证明同一时点，不能静默标成功。
  - 解密页；WAL 校验盐/帧序号/校验和，只回放到最后提交帧；`quick_check`。
  - 失败抛 `SnapshotError`，调用方冻结游标。
- `source_shards`：首次发现登记，每次运行对照；已知分片消失/未登记分片/缺列都标 partial。
- `collector/reader.py`：
  - `RawMessage` 数据类：source_db/table/generation、local_id、server_id、local_type、create_time、real_sender_id、sender_*、is_self、msg_type、content_text、content_raw、source_meta、content_json、content_hash。
  - 复用 `wechat_cli` 的分片发现/Name2Id/解压/格式化；错误收集，不静默跳过。
  - 批量 500，按 `local_id ASC`。
- `collector/parser.py`：base/sub type、发送者（含群前缀/系统消息）、appmsg/位置/通话/媒体元数据、脱敏 JSON。
- 测试：合成 SQLite（文本、zstd 图片、链接、文件、引用、位置、通话、系统/撤回、群前缀、`server_id=0`、多分片）。
- 测试：WAL 截断/尾部不完整帧/复制期间文件变化/分片缺失。

**验收**：合成库解析字段正确；CLI 现有 5 项测试不受影响。

## Step 2：归档写入、去重、游标

**目标**：同一批消息重复跑不重复写；零 ID、补号、跨分片、重建都正确。

- `archive/writer.py`：
  - `upsert_message`：server_id>0 按 `(account, conversation, server_id)`；否则按来源键（含 generation）。
  - `message_raw` 1:1；`message_sources` 记录所有来源。
  - 零 ID 补号：同事务合并主记录/来源/raw；冲突保留候选并记日志。
  - 内容哈希变化：更新派生字段和 `edited_at`。
- `archive/cursors.py`：读/写游标；`source_generation` = 稳定文件身份 + 持久化 `table_generation`（仅确认断裂后 +1）；首尾锚点只进 `table_fingerprint`；变化表进入 `reconciling` 做全表行级核对；失败冻结。
- `archive/metadata.py`：session/contact 同步到 `accounts/contacts/conversations`；缺失标记；不做消息读取。
- 测试：重复运行、跨分片重复 server_id、零 ID 补号、同大小重建、旧低 ID 补录、分片缺失 partial。

**验收**：同一合成库跑两遍，messages 行数稳定；跨分片来源齐全；失败分片游标未前进。

## Step 3：Worker、调度、运行记录、通知

**目标**：通道保存并启用后自动执行，状态可追踪。

- `worker/loop.py`：每 5 秒领取到期通道和 pending 手动运行；单 Worker 串行。
- 租约：`lease_owner/expires/generation`；心跳续租；批次提交/收尾同一事务锁 channel+run，校验 status/lease/version；过期回收也锁行并递增 generation。
- 运行：`channel_runs`、`run_logs`、计数；`whitelist_version` 校验。
- 调度：interval + 时间窗口 + 跨午夜；下次时间落回窗口；暂停/恢复/手动语义。
- 通知：`notification_settings`、`notification_events`、连续失败计数/冷却；SMTP 未配置则 skipped。
- 测试：fake clock；到期领取、窗口外顺延、暂停、手动、租约回收、撤白名单、连续失败通知。

**验收**：一条测试通道能按计划产生 run；日志/状态/计数正确；不重复运行。

## Step 4：管理 API、认证、通道 API、只读视图

**目标**：Web 和外部程序都能安全读取。

- 认证：`admin_users` 首次由 env 创建；登录/登出/me；bcrypt；HttpOnly cookie；Origin+CSRF；登录限速。
- 管理 API：channels CRUD、pause/resume/run、sources、messages（复合游标分页）、runs/logs、contacts、settings、tokens。
- 通道 API：启动时绑定每通道端口；`SO_EXCLUSIVEADDRUSE`、关闭 reuse_address；token header；每次 join 当前白名单；只返回脱敏字段；冲突标记 unavailable。
- 只读视图/角色：**每通道独立 schema+role**，视图固定 channel_id 并 join 当前白名单；只 `GRANT SELECT` 视图；`REVOKE PUBLIC`；不暴露 raw/令牌/SMTP；实例级共享角色默认不建。撤权先 `NOLOGIN` + 终止该角色会话，再提交白名单变更，最后恢复登录。
- 测试：权限、CSRF、通道 token 越权、撤白名单后读不到、分页边界、端口冲突；撤权前开启的 REPEATABLE READ 长事务在撤权后读不到被撤会话。

**验收**：管理员能建通道；通道 token 只能读本通道；只读角色只能查视图。

## Step 5：前端骨架

**目标**：能登录、看概览、切换页面。

- `web/`：Vite + Vue 3 + TS + Pinia + Vue Router + TailwindCSS + DaisyUI + lucide。
- 主题：自定义 `wechat` 浅色/深色；响应式侧栏。
- 页面：登录、概览、通道列表占位、运行记录占位、设置占位。
- API client：cookie、CSRF、错误提示、401 跳转。
- `npm run build` 产物给 FastAPI 静态服务；开发代理。

**验收**：登录成功；刷新保持会话；移动端布局不崩；构建通过。

## Step 6：通道管理 UI

**目标**：完整创建/编辑/启停通道。

- 通道列表：状态、下次/最近、启停、立即抓取、删除确认。
- 编辑器：基本信息 → 白名单 → 计划 → 通知。
- 白名单：搜索、私聊/群聊筛选、最新备注名、已选 chips、全选当前筛选、空状态。
- 计划：频率、时间段、启用；下次抓取预览；暂停提示。
- 状态：API 端口/不可用原因、最近错误、连续失败。

**验收**：创建通道→选白名单→启用→保存，worker 能领取；刷新后状态一致。

## Step 7：聊天、运行、设置 UI

**目标**：像微信一样看归档。

- 聊天：左侧会话列表，右侧时间线；日期分隔；左右气泡；群聊发送者；系统居中；向上加载更早。
- 消息类型：文本、图片占位、文件、链接、引用、位置、语音/视频、表情、通话、系统/撤回。
- 会话内搜索（首版可只做标题/文本过滤，全文后置）。
- 运行记录：筛选、表格、详情抽屉、日志。
- 设置：账号/数据目录、DB 只读展示、SMTP、API 令牌、只读视图说明、修改密码。

**验收**：两个白名单会话（1 私聊 + 1 群）分开显示；消息顺序/发送者正确；运行日志可查。

## Step 8：联调、故障注入、轻量真实数据

- 真实 PG：迁移、通道、采集 1 个私聊最多 20 条；`dry_run` 先看解析。
- 故障注入：checkpoint/WAL 重置/分片缺失/租约回收/撤白名单/端口冲突；正常 checkpoint/追加不改变稳定世代；同大小重建触发全表核对；WAL 当前世代中段校验失败标 partial 且冻结游标。
- Playwright：登录→建通道→立即抓取→看聊天→看运行→设置。
- 只读角色连接示例验证。
- 性能：单批 500；记录耗时；不跑全量。

**验收**：设计稿 15 节 8 条 + 3 条故障注入全部通过。

## Step 9：交付与最终评审

- `start.ps1`、`README-ARCHIVE.md`、`.env.example`、迁移/视图/角色脚本。
- 默认不采集；首次登录提示改密码；日志/数据库密码脱敏。
- 最终 Codex 评审（设计/代码各最多 3 轮）；修复后给出启动命令、默认账号、验证结果。

## 风险与回退

- 快照仍不稳定 → VSS 默认尝试；复制路径标 best_effort/partial；仍失败则冻结游标，不前进。
- 通道端口冲突 → 标记 unavailable，改端口重启；不静默回退。
- 真实数据测试伤性能 → 只读 1 个会话/20 条；不做全量回填。
- 范围膨胀 → 媒体下载/搜索/多账号/星期排程全部后置。
