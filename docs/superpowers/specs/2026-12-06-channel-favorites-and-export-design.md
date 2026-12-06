# 通道收藏、归档筛选和范围导出

收藏归属当前管理员，使用管理员与通道的关系保存。总览与通道列表优先显示收藏，侧栏提供已收藏通道的快捷入口。

已归档消息按会话读取，可按正文关键词、发送者用户名、消息类型和时间范围筛选。日期采用带时区的时间戳，开始含边界、结束不含边界。筛选沿用既有白名单、只读 Token、排序与分页。Reader 增加按通道列出白名单会话的接口。

管理员可以选择一个通道内的多个会话，按相同条件预览匹配条数并导出 CSV、JSON 或离线 HTML。默认直接下载数据文件，可选择把可用归档原图和数据文件一并放入 ZIP。ZIP 内提供媒体清单，记录缺失或不可读取的原图。

首版使用有上限的单次请求，避免管理后台任务和持久导出文件。超限时提示缩小范围。开始和交付前核对通道白名单。临时文件仅在生成及下载期间存在。CSV 文本字段防止公式执行，HTML 转义展示文本，ZIP 文件名由服务端生成。

后端验收覆盖账号间收藏隔离、筛选一致性、时间边界、分页、白名单、导出上限和缺失原图。前端验收覆盖收藏切换、筛选分页和选择范围下载。

## 接口

- 管理面板用 `PUT /api/v1/channels/{channel_id}/favorite` 收藏，用 `DELETE` 取消收藏。两者返回 `is_favorite`。通道列表与详情也返回当前管理员的收藏状态。
- 管理面板的 `/api/v1/channels/{channel_id}/messages`、共享端口 `/api/channel/v1/messages`、独立端口 `/v1/messages` 和 Reader 的 `/api/v1/reader/messages` 新增可选参数 `q`、`sender_username`、`base_type`、`start_time`、`end_time`。条件可组合使用。取下一页时同时传入原筛选条件、`before_time` 和 `before_id`。
- Reader Token 可以调用 `GET /api/v1/reader/sources?channel_id=...` 列出该通道白名单会话。
- 管理面板用 `POST /api/v1/channels/{channel_id}/exports/preview` 和 `/exports/download` 预览和下载。请求包含 `conversation_ids`、`format`、可选 `include_images` 和相同筛选字段。上限为 100 个会话、10,000 条消息、32 MiB 数据和 500 MiB 原图。单进程同时处理两个下载。预览超限时条数是下界，生成时重新核对限制。

共享端口查询示例

```bash
curl --get 'http://127.0.0.1:8787/api/channel/v1/messages' \
  -H "X-Channel-Token: $WECHAT_ARCHIVE_CHANNEL_TOKEN" \
  --data-urlencode 'conversation_id=123' \
  --data-urlencode 'q=关键词' \
  --data-urlencode 'start_time=2026-12-01T00:00:00+08:00' \
  --data-urlencode 'end_time=2026-12-02T00:00:00+08:00'
```
