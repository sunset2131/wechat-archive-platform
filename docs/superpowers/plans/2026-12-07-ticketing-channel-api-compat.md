# 工单服务主端口接入实施计划

**目标** 让单账号工单服务用主端口 API 重建旧 CLI 消息键，修复网页发送者筛选候选丢失。

**架构** 后端主端口路由只追加归档中已有的字段，继续执行原鉴权和分页。网页从当前会话已接受的消息页累积候选，独立维护待应用的发送者筛选。

**技术栈** FastAPI、SQLAlchemy、PostgreSQL、Vue 3、Material 3、pytest、Vitest。

**设计** [工单服务接入主端口通道 API](../specs/2026-12-07-ticketing-channel-api-compat-design.md)

## 后端与调用文档

- [x] 在 `tests/archive/test_archive_queries.py` 增加回归。用合成源库检查一条大整数 `server_id` 和一条本地 ID 的 CLI/API 键，校验数组形状、两页的游标、白名单隔离和移除会话后的访问。
- [x] 在 `wechat_archive/api/channel_api.py` 追加三个字段，`/sources` 用 `conversation_id` 与 `account_id` 关联 `Conversation`，`/messages` 从归档行取得 `source_db`、`local_id`。现有分页、令牌检查和管理类接口保持兼容。
- [x] 在 `README.md` 的主端口章节写入实际响应形状、合成示例、两种去重键及历史对照范围。
- [x] 运行目标 API 测试与媒体接口回归。

## 网页筛选

- [x] 由 Antigravity Neon High 修改 `web/src/components/ChatReader.vue`、`MessageFilterForm.vue` 和 `web/src/views/ChannelDetailView.vue` 及相关测试。会话搜索提示明确 `username`，候选与当前结果解耦，保证键盘操作、精确匹配和单项清除。
- [x] 在初始页、上滑分页、过滤后空结果、来回切换会话和迟到响应的场景下验证候选。应用新的发送者前保留其他筛选草稿，选项范围限于当前会话已加载过的发送者。

## 复审与验收

- [x] 主代理复审后端和前端，前端输入法、键盘焦点和窄屏修正交回 Antigravity。
- [x] 运行后端测试、前端类型检查与单元测试、隔离生产构建及 `git diff --check`。脱敏联调响应见 README。浏览器交互使用合成消息在 Chromium 验证。
