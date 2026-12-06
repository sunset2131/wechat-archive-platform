# WeChat CLI

> 二开版：微信聊天归档服务器（PostgreSQL + Web 面板 + 定时抓取）见 [README-ARCHIVE.md](README-ARCHIVE.md)。

一个本地命令行工具，用于查询和导出电脑上的微信数据。支持会话、聊天记录、联系人、群成员、收藏、未读消息、搜索、统计和 HTML/Markdown 导出。

所有数据都在本机处理。初始化时提取的数据库密钥保存在本机，请勿分享 `~/.wechat-cli/all_keys.json`。

## 安装

### Windows（推荐源码安装）

要求 Python 3.10 或更高版本。项目目录中执行：

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
```

后续使用虚拟环境中的命令：

```powershell
.\.venv\Scripts\wechat-cli.exe --help
```

也可以先激活环境：

```powershell
.\.venv\Scripts\Activate.ps1
wechat-cli --help
```

### macOS/Linux

```bash
python3 -m venv .venv
./.venv/bin/python -m pip install -e .
```

macOS/Linux 的进程内存读取可能需要管理员权限，使用时将命令替换为 `sudo .venv/bin/wechat-cli`。

### npm

```bash
npm install -g @canghe_ai/wechat-cli
```

npm 安装需要对应平台的二进制包。如果提示找不到平台包，使用上面的 Python 源码安装方式，或使用本仓库构建的本地可执行文件。

## 初始化

初始化前请确保微信已经启动并登录。初始化会查找数据库、从微信进程内存提取密钥，并写入 `~/.wechat-cli/`。

### Windows

建议使用管理员 PowerShell：

```powershell
.\.venv\Scripts\wechat-cli.exe init
```

如果自动检测不到数据目录，显式传入新版微信的 `db_storage` 目录：

```powershell
.\.venv\Scripts\wechat-cli.exe init --db-dir "D:\System\Documents\xwechat_files\<wxid>\db_storage"
```

新版微信通常使用 `xwechat_files\<wxid>\db_storage`，不要把旧版 `WeChat Files` 目录和它混用。初始化失败后重新提取密钥：

```powershell
.\.venv\Scripts\wechat-cli.exe init --force --db-dir "D:\System\Documents\xwechat_files\<wxid>\db_storage"
```

当前 Windows 内存扫描器已验证微信 `4.1.8.x` 系列。不同微信版本可能改变密钥在内存中的表示，遇到新版本无法提取时请使用已验证版本。

### macOS/Linux

```bash
sudo .venv/bin/wechat-cli init
```

macOS 还需要给运行命令的终端授予“完全磁盘访问权限”。

### 多账号（Windows）

```powershell
.\.venv\Scripts\wechat-cli.exe init --all
```

该模式为每个账号分别保存配置和密钥，之后可使用 `export-all-accounts` 批量导出。

## 基本用法

所有命令默认输出 JSON，适合脚本或 AI 工具读取。需要人类可读文本时加 `--format text`。

`history --media` 会按消息内的图片 MD5 定位本机 `.dat`，尝试解码微信旧 XOR 或新版 AES/XOR/WXGF 图片，并在 JSON `message_records[].media` 返回状态和可直接打开的解码文件路径。微信 4.x 动态图片需要 wxkey image-key 配置，WXGF 原图转换需要 ffmpeg。未下载到本机的图片会返回 `not_downloaded`，不会用同目录的其他图片冒充。

```powershell
# 查看最近会话
.\.venv\Scripts\wechat-cli.exe sessions --limit 10

# 查看聊天记录
.\.venv\Scripts\wechat-cli.exe history "张三" --limit 20
.\.venv\Scripts\wechat-cli.exe history "项目群" --start-time 2026-04-01 --end-time 2026-04-30

# 搜索消息
.\.venv\Scripts\wechat-cli.exe search "截止日期" --limit 20
.\.venv\Scripts\wechat-cli.exe search "报告" --chat "项目群" --type file

# 输出文本格式
.\.venv\Scripts\wechat-cli.exe history "张三" --limit 20 --format text
```

时间参数支持以下格式：`YYYY-MM-DD`、`YYYY-MM-DD HH:MM`、`YYYY-MM-DD HH:MM:SS`。

## 命令参考

运行任意命令的 `--help` 可以查看完整参数：

```powershell
.\.venv\Scripts\wechat-cli.exe COMMAND --help
```

### 会话和消息

```powershell
# 最近会话；默认 20 条
wechat-cli sessions --limit 20 [--format json|text]

# 聊天记录
wechat-cli history CHAT [--limit N] [--offset N]
                    [--start-time TIME] [--end-time TIME]
                    [--type text|image|voice|video|sticker|location|link|file|call|system]
                    [--media] [--format json|text]

# 全局或指定聊天搜索；--chat 可重复使用
wechat-cli search KEYWORD [--chat CHAT]
                   [--start-time TIME] [--end-time TIME]
                   [--limit N] [--offset N]
                   [--type text|image|voice|video|sticker|location|link|file|call|system]
                   [--format json|text]

# 未读会话
wechat-cli unread [--limit N] [--format json|text]

# 自上次调用以来的新会话消息
wechat-cli new-messages [--format json|text]
```

`new-messages` 会把检查时间保存在 `~/.wechat-cli/last_check.json`。删除该文件可以重置增量状态。

### 联系人和群聊

```powershell
# 搜索联系人
wechat-cli contacts [--query KEYWORD] [--limit N] [--format json|text]

# 查看联系人详情
wechat-cli contacts --detail NAME_OR_WXID [--format json|text]

# 查看群成员
wechat-cli members GROUP_NAME [--format json|text]
```

联系人查询会匹配昵称、备注和微信 ID。群聊可以使用群名称或 `@chatroom` ID。

### 收藏和统计

```powershell
# 查看收藏
wechat-cli favorites [--limit N]
                     [--type text|image|article|card|video]
                     [--query KEYWORD] [--format json|text]

# 统计指定聊天
wechat-cli stats CHAT [--start-time TIME] [--end-time TIME]
                       [--format json|text]
```

### 导出

```powershell
# 导出为 Markdown 或纯文本
wechat-cli export CHAT [--format markdown|txt] [--output FILE]
                        [--start-time TIME] [--end-time TIME]
                        [--limit N]

# 导出单个聊天为 HTML，同时生成 Markdown
wechat-cli export-html CHAT [--output DIRECTORY]
                            [--start-time TIME] [--end-time TIME]
                            [--limit N]

# 导出最近会话中的多个聊天
wechat-cli export-all-html [--output DIRECTORY]
                            [--limit N] [--max-chats N]

# 导出所有已初始化账号的聊天（Windows 多账号模式）
wechat-cli export-all-accounts [--output DIRECTORY]
                                [--limit N] [--max-chats N]
                                [--start-time YYYY-MM-DD]
                                [--end-time YYYY-MM-DD]
                                [--only-active]
                                [--active-since YYYY-MM-DD]
                                [--daily]
                                [--index-file FILE]
                                [--skip-existing]
                                [--debug]
```

`--active-since` 用于筛选指定日期有消息的聊天，但导出这些聊天的全部历史。`--daily` 自动使用昨天作为日期。`--skip-existing` 在 HTML 和 Markdown 文件都存在时跳过该聊天。

## 配置和文件

默认状态目录是 `~/.wechat-cli`（Windows 中通常为 `C:\Users\<用户名>\.wechat-cli`）：

- `config.json`：数据库目录和运行配置
- `all_keys.json`：数据库密钥索引
- `decrypted/`：解密数据库缓存
- `decoded_images/`：媒体解码输出目录
- `last_check.json`：`new-messages` 的增量检查状态

可以使用全局参数 `--config PATH` 或环境变量 `WECHAT_CLI_CONFIG` 指定配置文件：

```powershell
wechat-cli --config "D:\path\to\config.json" sessions
```

## 故障排查

### 找不到微信数据目录

确认传入的是包含 `db_storage` 的目录，例如：

```text
D:\System\Documents\xwechat_files\wxid_xxx\db_storage
```

不要传入 `xwechat_files` 的上一级目录，也不要把旧版 `WeChat Files` 和新版目录混用。

### 找不到密钥

1. 确认微信已经启动并登录。
2. Windows 使用管理员 PowerShell 运行。
3. 确认微信版本与扫描器兼容；Windows 当前优先使用 `4.1.8.x`。
4. 使用正确的 `xwechat_files\<wxid>\db_storage` 路径。
5. 使用 `init --force` 重新提取。

### npm 报 `MODULE_NOT_FOUND` 或缺少平台包

这是 npm 平台二进制没有安装，不是 Python 密钥扫描错误。Windows 可直接使用源码安装：

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\wechat-cli.exe init
```

## 许可证

Apache-2.0
