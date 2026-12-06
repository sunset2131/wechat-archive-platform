# 同账号合并采集实施计划

设计依据见[同账号合并采集设计](../specs/2026-12-07-same-account-merged-collection-design.md)。

- [x] 为 `ChannelRun` 增加可空 `collection_batch_id`、`collection_batch_size`、`scheduled_for`，同步 Alembic 与管理 API。验证旧记录和全新建库。
- [x] 在 `worker/scheduler.py` 实现 `claim_runs`，优先领取可执行的单个手动任务，否则合并同账号已到期自动通道，最多 8 个。验证未来任务、暂停通道、不同账号和并发领取。
- [x] 在 `worker/executor.py` 实现 `execute_runs`，共享快照和联系人同步，按会话订阅通道分发日志和结果。`archive/service.py` 提交批次前交给租约守卫复核并累计统计。验证重叠会话只进入采集器一次、白名单变更隔离、停止与租约过期。
- [x] Pi 前端在管理员运行列表和日志详情展示合并标识与调度等待，复用项目 Material 3 样式。对旧记录兼容，核对共享新增计数说明。
- [x] 运行后端、前端测试及构建，复核迁移、只读范围与运行记录。完成一轮前端审查及 Pi 修复。
