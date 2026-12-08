# 微信图片补采（客户端辅助）设计

- 日期：2026-12-08
- 状态：已按评审意见修订（子代理 grilling 结论：修改后批准）
- 相关：`2026-12-06-wechat-archive-image-recovery-design.md`、`2026-12-06-wechat-archive-media-design.md`

## 背景

方案 A（本地索引 + 微信 4.x V2 解码）已经上线：`hardlink.db` 的 `image_hardlink_info_v4` 把消息 MD5 映射到真实附件名，解码后按消息 MD5 校验，两个通道共补回 827 张。

当前仍缺 **329 张**，全部属于同一个群会话。判断依据：

- `message_media.variant='original'` 为 `not_downloaded`；
- 把这些消息所在月份的 **30,733 个本地附件全部解码并计算 MD5**，与目标 MD5 **0 命中**（24 秒）。因此不是索引遗漏，而是文件确实不在本机；
- `cache/<月>/Message/<会话>/Bubble/*_b.dat` 气泡缓存可解码，但对缺失集合只多覆盖 1 张。

## 目标

1. 可复现地把“已经存在于本机任何位置”的图片补进归档，按消息 MD5 校验。
2. 对确实不在本机的图片，提供一条让客户端自己下载的路径，账号安全优先。
3. 所有写入都可审计、可中断、不产生半截状态。

## 非目标

- 不保证 100%。微信服务端可能已删除过期图片；这种情况会明确记录，不静默。
- 不处理语音、视频、文件。
- 不做后台常驻自动操作；必须显式触发。
- **副作用要承认**：用客户端打开会话会把消息置为已读，下次 metadata 同步可能把 `unread_count` 写 0。Phase 1 的驱动只在明确 `--apply` 时执行。

## 已验证事实与证据

| 事实 | 证据 |
|---|---|
| 打开图片查看器会让客户端下载原图 | 前一轮实测 6/6 落盘并通过 MD5 校验 |
| 查看器暴露可编程导航 | UIA 树含 `上一张` / `下一张` / `放大` / `预览` 按钮 |
| 聊天记录窗口支持日期与“图片与视频”筛选 | 群资料 → 查找聊天内容 → `文件 / 图片与视频 / … / 日期 / 群成员` |
| 聊天主窗口内容不可通过 UIA 枚举 | `mmui::MainWindow` 只有外壳与侧边栏按钮；聊天列表、气泡为 Skia 自绘 |
| 聊天记录窗口在主窗口内以浮层打开 | 关闭后主窗口恢复；无独立顶层窗口 |
| 全量本地解码扫描可行 | 30,733 文件 24 秒；本轮 `sweep` 实测 200 文件全解码 |

### CDN 直连为什么放弃

消息 XML 只有 DER 编码的 `cdnthumburl` / `cdnmidimgurl`（不是 URL）。真实下载 URL 形如：

```
http://vweixinf.tc.qq.com/110/2040x/stodownload?m=<content-md5>&filekey=<DER>&hy=<SZ|SH>&storeid=<server-token>
```

实测：

1. `m` 不参与校验（改成全 0 仍能取到同一文件）。
2. `storeid` 由服务端按文件/分片签发：内存里 331 个历史 token 跨文件复用 **1,514 次全部 400**；本地按时间戳+序列+已知中段合成 **120 次全部 400**；删掉 `storeid` 直接 404。
3. 腾讯官方机器人 CDN（`novac2c.cdn.weixin.qq.com/c2c/download?encrypted_query_param=`）对 PC filekey 返回 **400 / 408**。
4. 第三方 Hook（`aixed/WeChat-Hook` 商用接口 `DownPic` / `DownPic4ID` / `CDN_Init`）证明“调用客户端内部下载”可行，但需注入闭源 DLL、锁定 4.1.10.27（本机 4.1.8.28），账号与信任风险不可接受。

结论：**要拿到服务端还没下发过的文件，必须让客户端自己发起下载。**

## 方案与分期

| 阶段 | 内容 | 门槛 |
|---|---|---|
| Phase 0 | `plan`（清单）+ `sweep`（全量解码扫描）+ `guided`（边看边补） | 立即开工 |
| Phase 1 | `auto`（UIA 驱动查看器） | Phase 0 跑完后仍缺 ≥50 张，且手点体验不可接受 |
| 面板 | 通道详情「客户端图片补采」卡片（sweep/watch，M3） | 已完成并实测 |

评审明确否决了“先写驱动”：驱动最贵最脆，而 Phase 0 可能已经把缺口降到零头。

### Phase 0（已实现）

- `plan`：按通道/会话/月份列出仍缺的图片，输出分组与日期范围；`--json` 供脚本消费。
- `sweep`：遍历 `msg/attach`、`cache`、`temp`，逐个解码并按 MD5 匹配；默认 dry-run，`--apply` 才写库。
- `guided`：按固定间隔重复 `sweep`，用于“操作者在微信里逐张打开、工具自动入库”。

写入路径：`_save_decoded`（内容寻址 + `message_media` upsert），入库前必须 MD5 命中。

### Phase 1（`walk`，已实现并验证）

实测发现：查看器打开后，**只用方向键**向后翻页就会让客户端把经过的每张图下载到
`msg/attach/<talker>/<月>/Img/`。因此 Phase 1 从“点击图库 + 点开图片”降级成
“只发送方向键”，比原设计安全得多：

- 不点击任何按钮，误触通话/发送/删除/清空的风险为零；
- 不依赖图库坐标，只需要查看器窗口存在；
- 前台不是微信或查看器关闭即停。

代价：需要人工先打开任意一张目标会话的图片；走到目标月份需要翻页（实测每步约
0.42s，几百步可跨越多天）。

`walk` 的停止条件：单次 180 分钟、4000 步、连续 240 秒无新增目标 MD5、前台丢失、
查看器关闭。每 100 步做一次“仅本会话目录 + 仅新文件”的增量解码，命中即入库。

原始 `driver.py` / `runner.py`（点击式自动导航）保留为 Phase 2 参考，不接线。

原设计保持不变（仅存档）：

- 驱动接口：`attach / open_conversation / open_gallery / open_first_image / step / foreground_ok / close`。
- 所有坐标由窗口矩形相对计算；进程级 `PER_MONITOR_AWARE_V2`。
- 列表粒度到**日**：每个日期重新打开图库定位，避免“走过头 + K 次无进展”把未验证的图误判为过期。
- 停止条件：单步落盘超时 15s；连续 **12 步或 90 秒**目标 MD5 集合零增长；前台丢失；超时；上限。
- 只点击白名单控件；控件 `Name` 必须精确匹配；主窗口左侧栏为禁区。
- `uiautomation` 作为可选 extra `windows-warmup`，惰性导入；缺失时回退方向键。

## 评审要求落实项

| 编号 | 问题 | 处理 |
|---|---|---|
| P0-1 | 顺序倒置 | Phase 0 先行，驱动不接线 |
| P0-2 | 半写入 `.dat` 会把 `available` 打回失败 | `_upsert_reference` 新增 `allow_downgrade=False`，已有 `available` 不被覆盖；新增单测 |
| P0-3 | 并发写 `message_media` | `sweep/guided --apply` 使用 `advisory_session(f"wechat-image-warmup:{wxid}")`；存在 pending/running 回填任务时拒绝启动（退出码 3） |
| P0-4 | 目标身份不可观测 | Phase 0 不依赖身份；Phase 1 以“日”为粒度重开图库，未验证项输出清单，不写过期 |
| P0-5 | 不得新增 media 状态 | 不新增 `unavailable`；用 `error_summary='server_expired'` 打标，状态保持可重试 |
| P0-6 | 账号歧义 | `--account` 在多账号时必填；`--conversation` 以 username 为准；dry-run 打印账号/会话/日期/张数 |
| P0-7 | 落盘路径未钉死 | `sweep` 同时覆盖 `msg/attach`、`cache`、`temp`（含 `_b.dat`） |
| P0-8 | 依赖打包 | 新增 optional extra `windows-warmup`；非 Windows 下导入不报错 |
| P0-9 | 验收不可测 | 驱动替身断言不触碰 `SetCursorPos/SendInput`；dry-run 前后窗口矩形/前台窗口/未读数不变 |

## 评审拍板结论

1. **必须指定账号、会话、日期**，不做“所有通道”。
2. **K=6 否决**：改为“单步 15s 落盘超时 + 连续 12 步或 90 秒 MD5 集合零增长”。
3. **只写本地摘要**（JSONL + stderr），不进 Web 面板；将来最多加只读的“仍缺 N 张”入口。

## 实测结果（2026-12-08 凌晨）

- 起点：329 张 `not_downloaded`（全部在 AI小组）。
- 执行：先 `walk` 走查（查看器方向键），再 `sweep --apply` 全量解码扫描。
- 结果：**补回 47 张，剩余 282 张**。其中 2026-12 的 25 张全部补齐，2026-11 补回 20 张，
  2026-09 补回 2 张；2026-07/08/10 没有新增。
- 关键发现：走查进入较早区间时，查看器直接显示 **“图片已过期或被清理”**，且不再触发下载。
  说明微信服务端只保留近期图片（本机实测约 2–3 周），更早的未下载图片**无法通过客户端补回**。
- 性能：`sweep` 全量 156,272 个文件约 60 秒；`walk` 约 0.7 秒/步，每 100 步增量入库一次。

因此 Phase 1 只能覆盖“仍在服务端保留期内”的图片；对已过期图片，正确做法是记录并停止，
不无限重试。

## 面板集成（2026-12-08）

通道详情「运行记录」新增「客户端图片补采」卡片，数据来自：

- `GET /api/channels/{id}/media-warmup`：实时待补采清单（会话/月份/张数）+ 最近一次任务；
- `POST /api/channels/{id}/media-warmup/start`：`{mode: sweep|watch, minutes}`，全局串行；
- `POST /api/channels/{id}/media-warmup/stop`：pending 直接取消，running 置 `stop_requested`。

后台由 `media_warmup_jobs` 表 + Worker 认领执行（`claim_media_warmup` / `execute_media_warmup`），
沿用回填的租约与 advisory lock。为降低开销，扫描只遍历该通道会话对应的 `msg/attach/<talkerhash>`
与 `cache/*/Message/<talkerhash>`；watch 模式后续轮次只处理新文件（`since`）。

界面严格使用项目既有的 Material 3 令牌与组件：填充卡片、`md-*` 字阶、filled/tonal/outlined 按钮、
M3 wavy 进度条、filter chip、connected button group。走查仍只提供命令行（复制即可），
不在服务端驱动微信界面。

### 面板任务的可靠性约束（按两轮评审修正）

- 租约 300 秒；扫描过程中每 500 个文件回调心跳续租，续租/完成均为
  `UPDATE … WHERE status='running' AND worker_id=…` 的条件更新，失去所有权立即停止。
- 账号锁改为 `pg_try_advisory_lock`：拿不到锁时 watch 跳过本轮、sweep 重试 6 次后失败，
  不再让 Worker 无限等待 CLI 的 `walk`。
- watch 每轮扫描后把任务改回 `pending` + `next_pass_at`，交还 Worker 主循环，
  采集与回填不会被 watch 独占。
- 回填与补采的启动入口在检查活动任务前共用
  `pg_advisory_xact_lock('wechat-media-maintenance')`，并发点击会串行检查，后到请求返回 409。
- 面板轮询使用 `include_groups=false` 时，待补采总数由 SQL `COUNT` 估算，不解析逐行 `content_json`；默认分组结果仍沿用 `build_plan`。
- 租约续期、扫描统计更新和 watch 交还均校验 `worker_id + running`；任一条件更新影响 0 行即停止旧执行者，不能覆盖新 owner 状态。
- 走查命令只拼接符合 `[A-Za-z0-9_@.-]` 的 username，避免把库内字符串直接注入 PowerShell。

## 验收标准

1. `plan` 与数据库一致，按会话/月份分组。
2. `sweep --apply` 在存在本地副本时能把 `not_downloaded → available`，且 MD5 校验通过；不匹配的文件不得入库。
3. dry-run 不写库；`--apply` 前后 `message_media` 仅目标行变化。
4. 已有回填任务运行时，`--apply` 返回忙（退出码 3）。
5. 半写入 `.dat` 不会把已归档的 `available` 降级（单测）。
6. 新增用例通过，现有 155 项不回归（在项目 `.venv311` 内运行）。
7. 日志不含聊天正文、图片内容、密钥、CDN 参数。

## 风险

| 风险 | 缓解 |
|---|---|
| 服务端图片已过期 | 连续零增长即停；`error_summary='server_expired'` 记录，不无限重试 |
| 微信改版导致 Phase 1 失效 | 失败即停 + `guided` 兜底；Phase 1 未接线 |
| 打开会话把消息置为已读 | 承认副作用；只在显式 `--apply` 时发生 |
| 与归档器同时写附件 | 只读客户端文件；入库走既有事务、MD5 校验和 advisory lock |
| 全量扫描耗时 | 默认限额 + 可限定月份；实测 200 文件 < 1 秒 |
