# 通道消息正则筛选实施计划

> 执行方式遵循本会话协作安排，主代理实施后端并审查前端，Antigravity 实施 Material Design 3 前端。

**目标** 为通道提供可选的消息可见性规则，并在消息 API 与导出中支持临时正则交集筛选。

**架构** PostgreSQL `~*` 在分页与计数前过滤 `content_text`。共享谓词服务 HTTP 查询、媒体授权及 SQL 视图，独立可见性版本保护并发导出。

**技术栈** Python、FastAPI、SQLAlchemy、PostgreSQL、Alembic、Vue 3、TypeScript、Vitest。

**设计稿** [通道消息正则筛选设计](../specs/2026-12-08-channel-message-regex-design.md)

## 全局约束

- 全部白名单消息继续入库，通道规则默认关闭。
- 通道和请求表达式最长 512 字符，拒绝 NUL，使用 PostgreSQL 大小写不敏感正则语义。
- HTTP 正则查询超时为 2000 毫秒，语法错误返回 422，超时返回 504。
- 临时参数名为 `content_regex`，与全部既有筛选条件取交集。
- 前端沿用晴空靛主题、Material Design 3 和中文提示。

## 审查重点

- 旧客户端部分更新通道时，开关与规则的组合需根据已有配置校验。
- 同一消息属于不同通道时分别应用规则，媒体共享文件也须逐通道授权。
- 规则变化期间生成的导出需在交付前拒绝过期结果，采集任务继续正常工作。
- 无匹配消息时会话摘要清空，避免摘要展示被过滤的内容。
- PostgreSQL 语法错误及查询取消后事务需回滚，后续请求仍可使用连接。

## 任务 1 数据模型与 PostgreSQL 正则基础

涉及 `wechat_archive/db/models.py`、`wechat_archive/api/schemas.py`、`wechat_archive/api/message_filters.py`、新增 `wechat_archive/services/message_visibility.py` 和新 Alembic 迁移。

- [x] 添加关闭默认值、可空规则和 `visibility_version`，为更新模型保留部分更新语义。
- [x] 编写规则长度、NUL、空白与开启组合的回归测试，先验证缺失行为。
- [x] 实现 `channel_message_condition()` SQL 表达式、`validate_content_regex(db, pattern)` PostgreSQL 语法验证及事务超时上下文，使用绑定变量。
- [x] 使用测试库确认非法规则、合法空匹配、大小写、中文、换行及超时处理。

## 任务 2 所有 HTTP 读取与配置入口

涉及 `routes.py`、`channel_api.py`、`channel_ports.py`、`reader.py`、`exports.py`。

- [x] 新增创建、部分更新、关闭重新展示历史消息的集成用例。
- [x] 在管理、共享通道、独立端口、Reader 消息查询中加入规则及请求条件，在 LIMIT 前过滤。
- [x] 配置变更使用既有通道锁和只读连接暂停，递增独立可见性版本。
- [x] 会话摘要与计数按通道规则计算，通过批量查询避免逐会话聚合。
- [x] 媒体下载重新校验规则，采用私有重新验证缓存。
- [x] 导出预览与下载复用筛选，交付前同时复核两个版本。
- [x] 测试交集、分页、跨通道隔离、媒体拒绝、并发规则改变及正则错误响应。

## 任务 3 SQL 视图与迁移兼容

涉及 `wechat_archive/services/channel_db.py`、`sql/readonly_views.sql`、新迁移及迁移测试。

- [x] 在通道消息和媒体视图中加入共享规则，实例级消息与会话聚合遵守逐通道规则。
- [x] 升级时刷新已存在的通道视图，保留原有列顺序、授予权限与回退能力。
- [x] 验证全新建库、旧版本升级、已有只读角色读取、开关变更及降级。

## 任务 4 Material Design 3 前端

涉及通道编辑、消息筛选、导出、类型及 API 示例相关 `web/src` 文件。

- [x] 添加 `content_regex_enabled` / `content_regex` 通道字段，创建编辑时提供开关和表达式输入。
- [x] 临时筛选、筛选摘要、移除单条件、分页与导出完整传递 `content_regex`。
- [x] 展示生效中的通道规则，处理后端语法和超时错误，保留表单草稿。
- [x] 补充 API 参数表与可复制 URL 编码示例。
- [x] 运行前端类型检查、全部单测和构建，主代理审查后修复问题。

## 任务 5 文档与最终验证

- [x] README 补充规则作用范围、PostgreSQL 语法、AND 组合及 SQL 超时配置。
- [x] 运行完整 Python 测试、前端类型检查与测试及生产构建、`git diff --check`。
- [x] 核对所有消息和媒体入口、部署迁移与旧通道兼容性，报告实际验证情况。
