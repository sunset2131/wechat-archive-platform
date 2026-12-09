# 中移办公图片与系统消息实施计划

**目标**　在现有通道中归档、阅读和导出中移办公图片，并显示已验证的撤回及群成员变更事件。

**架构**　中移办公读取器规范化消息。存量迁移更新已归档的类型元数据。图片在消息提交后的 Worker 中独立处理，复用现有资产、回填、通道鉴权和阅读器。

**技术栈**　Python、SQLCipher 只读接口、SQLAlchemy、Alembic、PostgreSQL、FastAPI、Vue、TypeScript。

**设计**　[中移办公图片与系统消息适配](../specs/2026-12-09-mobile-office-images-and-system-messages-design.md)

## 约束

- 客户端库以只读方式打开。所有数据库迁移、并发和权限回归使用隔离测试库。源库的实际样本用于核对结构，测试夹具使用合成内容、路径、URL 和身份。
- 厂商网络访问限于本机缺少可用原图且样本已验证的 HTTPS `d.andfx.net` 原图请求。连接目标及 TLS 验证、重定向、字节数和时间限制均在传输入口统一执行。
- 每轮最多处理一张中移办公图片。原图请求总耗时最多 10 秒。自动候选限于启用且没有暂停回填的通道白名单。人工任务可在停用采集排程的通道执行。
- 采集白名单决定补图资格。通道正则决定消息读取、媒体交付及导出的可见性。迁移保留既有消息身份、来源映射、游标与可用媒体。

## 文件职责

| 路径 | 职责 |
| --- | --- |
| `wechat_mobile_office_archive/mobile_office/reader.py` | 图片与已验证系统事件的消息规范化；CLI 和 Worker 共享的读取入口 |
| `wechat_mobile_office_archive/mobile_office/media.py` | 私有媒体引用解析、账号缓存文件读取、受限原图下载、字节与图片结构校验 |
| `wechat_mobile_office_archive/archive/media.py` | 已验证字节的内容寻址落盘、资产复用与变体关联 |
| `migrations/versions/` | 中移办公存量消息的类型升级，接在当前 `f82a1e8b7301` 后 |
| `wechat_mobile_office_archive/worker/media_backfill.py`、`worker/loop.py`、`worker/media_temp_scan.py` | 自动与手工路径共用领取和发布流程、回填进度、任务调度，明确微信缓存扫描的来源边界 |
| `wechat_mobile_office_archive/api/routes.py`、`api/channel_api.py`、`api/channel_ports.py`、`api/exports.py` | 媒体能力、范围授权及 ZIP 交付 |
| `web/src/source.ts`、`web/src/mobileOffice.ts`、`web/src/components/ChatReader.vue`、`web/src/components/ChatMediaCard.vue`、`web/src/views/ChannelDetailView.vue` | 图片、灯箱、系统消息和来源能力展示 |
| `tests/unit/`、`tests/archive/`、`web/src/` | 合成样本、事务、接口和界面回归 |
| `README.md` | 经实现验证的中移办公媒体能力、回填入口和运行限制 |

## 1. 核对样本并规范化消息

**接口**　保留 `MobileOfficeReader._message(row) -> MobileOfficeMessage` 及现有数据类。增加 `parse_image_reference(content_raw: str, content_encoding: str) -> MobileOfficeImageReference | None`，用于私有媒体路径。引用对象记录样本支持的本机原图、缩略图、文件名、远端原图、原图大小和哈希字段。公开的 `content_json` 继续保存来源与类型，已验证的系统事件只附加可公开的结构化字段。

- [ ] 对照报告，在现有归档原始记录或客户端样本中只读核对 `CMC|` 包裹、原图路径和哈希字段，以及撤回与群成员变更各一条的精确事件标识。仅记录字段名、类型与模板。未获得精确事件样本时保持该类型占位，记录未验证的类别并继续验证图片链路。
- [ ] 在 `tests/unit/test_mobile_office_reader.py` 增加真实 MIME 类型的合成行，断言 `base_type == 3`、`msg_type == "image"`、`content_text == "[图片]"`，并确认原图 URL 或本机路径不出现在 `content_json`。为已确认事件分别断言系统类型和对应标签，为未知 `notify/` 变体断言现有未知分支。
- [ ] 在 `tests/unit/test_mobile_office_media.py` 以脱敏结构覆盖包裹解析、编码错误、缺失字段和坏 JSON。坏载荷的预期是返回空引用，消息类型仍可识别。先运行两个单测文件确认用例能暴露旧行为。
- [ ] 在读取器接入图片和系统消息映射，在私有媒体模块提取引用。保留有效消息的既有身份优先级和读取语义。复跑相关单测并提交消息规范化这一批。

## 2. 实现本机读取与厂商原图补齐

**接口**　`resolve_mobile_office_image(reference, account_dir: Path, *, max_bytes: int, stopping=None)` 返回原图、缩略图及预设原因。两个变体分别返回验证通过的内容或空结果。此入口执行本机和网络 I/O。现有归档媒体模块接收验证结果，负责落盘并写入 `MessageMedia`。

- [ ] 在 `tests/unit/test_mobile_office_media.py` 增加本机原图命中时的零外呼断言、缩略图与远端原图同时存在、缺原图仅有缩略图、跨账号目录、重解析点、错误哈希、截断图片、异常尺寸、超限与取消。远端测试注入替身传输，验证不允许的目的地址、跳转、超时与失败后的暂存清理。
- [ ] 按当前账号目录建立本机 `temp` 边界。先读原图，同时保留有效缩略图。仅当无可用原图时请求样本所确认的厂商原图资源。以实际连接目标验证公网约束，并以厂商域名校验 TLS。禁用重定向和隐式代理，从域名解析到完成读取共用同一总截止时间。
- [ ] 发布前同时验证实际字节数、图片结构、真实宽高和像素上限。本机缓存原图采用通过验证的源哈希作为精确内容校验；只有源哈希缺失时才用客户端声明大小作精确字节匹配，不匹配时归档原图失败。厂商 CDN 远端副本不校验消息 `fileHash`/大小，但仍校验传输完整性与图片结构，并以 `message_media.source = 'cdn'` 标记为非原图，经 API 暴露给前端显示「非原图」。缩略图采用其自身实测大小和图片结构校验。原图缺失而已有缩略图时保留 `thumbnail_only`。其他失败复用已有媒体状态，附固定原因。用共享存储和关联逻辑写入验证结果，保留已有可用资产。
- [ ] 复跑媒体单测并提交本机与远端解析这一批。

## 3. 调度自动补图与人工回填

**接口**　保留 `execute_media_backfill(job_id: int, worker_id: str, stopping=None) -> None`。增加 `process_mobile_office_media_once(worker_id: str, stopping=None) -> bool` 供 Worker 低优先级调用。两条路径使用同一消息 ID 的领取锁、媒体获取函数和发布逻辑。微信回填继续使用现有入口。

- [ ] 在 `tests/archive/test_mobile_office.py` 构造两条通道共享同一账号会话的场景。验证启用、停用、暂停和移出白名单对自动候选的影响。手工回填覆盖停用排程通道。正则排除的消息仍按白名单归档，交付权限在第 5 节验证。
- [ ] 增加手工与自动竞争、租约过期、进程重启、白名单变更、正在下载时暂停和媒体已存在的用例。用替身下载计数证明同一消息正常竞争只请求一次。人工取消或失去资格时检查点与关联均保持原值。验证一次中移办公工作轮次结束后，已到期采集可先获得 Worker。
- [ ] Worker 在归档消息提交后才选择候选。自动候选为仍符合白名单资格且缺少 `original` 记录的中移办公图片。暂停回填的通道退出自动资格，另一个独立满足条件的通道可以继续获得资格。正常结束的尝试写入可用或失败状态，管理员可重试失败项。
- [ ] 在共享消息领取锁内先检查已存在媒体和当前范围，结束读取事务后进行本机或网络 I/O。发布时锁定相关通道与手工任务并再次核验账号、白名单、任务状态、租约和版本。媒体状态与手工检查点在同一事务提交。还有待处理消息时将任务归还 `pending` 并清除租约，沿用现有领取顺序复接。被其他 Worker 领取的条目原地等待，空转遵循 Worker 的现有空闲间隔。微信临时目录扫描显式限定 `source_type='wechat'`。
- [ ] 运行移动办公、调度及现有微信媒体测试，确认两类来源正常后提交调度这一批。

## 4. 升级存量记录

- [ ] 在 `tests/archive/test_migration_fresh.py` 和迁移用例中先构造当前修订下的中移办公 `image/jpeg`、`image/png`、已确认系统事件、未知类型、微信消息和已关联媒体，记录迁移前的主键、游标与媒体关联。
- [ ] 将新数据迁移接到 `f82a1e8b7301`。仅重写确认属于中移办公且匹配确定类型的记录，改写字段为类型、公开正文和安全的结构化元数据。迁移使用版本内固定条件，升级过程只操作归档数据库元数据。更新测试中的预期 Alembic head。回退保留归档消息与媒体文件。
- [ ] 验证从旧版本升级和空库升级，检查未命中记录、消息 ID、来源 ID、原始载荷与游标。已归档的图片应进入第 3 节的处理路径。运行 `alembic heads` 诊断迁移拓扑，确认单一 head 后提交迁移这一批。

## 5. 开放既有媒体入口并接通工作台

- [ ] 调整 `tests/archive/test_mobile_office.py` 里原有的来源禁用断言。分别测试管理端、主端口通道 API、独立端口 API 对中移办公图片交付成功，对另一个通道、移出白名单、正则排除和携带旧 ETag 的请求按现有授权规则拒绝。验证 ZIP 仅附带当前通道可见且可用的原图，检查响应和日志中的私有字段。
- [ ] 分开管理端和只读接口的媒体读取能力、每通道回填能力、微信辅助补采能力。前两项面向中移办公开放，微信辅助补采保持来源限制。媒体查询继续使用共享授权条件，确认授权后才处理条件请求。
- [ ] 先在 `web/src/mobileOfficeUi.test.ts` 与现有媒体测试中增加中移办公图片、仅缩略图、原图灯箱、系统事件及两种运维按钮的用例。前端依据规范化类型和媒体状态复用阅读器，不从原始载荷构造地址。更新图片行高、来源能力和与来源相符的失败提示，复用现有系统消息展示。
- [ ] 运行后端及前端回归，更新 README 对中移办公仅支持占位的说明，并提交交付入口这一批。

## 6. 验收与部署边界

- [ ] 在隔离测试库执行下面的命令，并记录各套结果。

```powershell
.\.venv311\Scripts\python.exe -m pytest tests/unit -q
.\.venv311\Scripts\python.exe -m pytest tests/archive -q
npm.cmd --prefix web test
npm.cmd --prefix web run typecheck
npm.cmd --prefix web run build
```

- [ ] 在授权环境用少量实际样本确认新图入库、存量回填、撤回与群成员变更、灯箱、两种通道 API 及 ZIP 导出。报告中的 13 条图片、4 条撤回和 1 条成员变更作为对照样本，记录当时原图、缩略图和无法取得的数量。
- [ ] 核对验收输出不含私有 URL、路径或身份字段。对停用通道、暂停任务及 CDN 失败各检查一次，确认操作状态与范围符合设计。记录合成结果和实际环境结果的差别。
