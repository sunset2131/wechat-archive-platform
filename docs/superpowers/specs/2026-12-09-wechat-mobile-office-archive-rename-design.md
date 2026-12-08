# 微信与中移办公归档平台改名设计

日期：2026-12-09

## 意图

将项目目录和平台自身的发行名称改为同时涵盖微信与中移办公的名称，避免仓库及平台服务看起来只支持微信。新版本将安装到新名称下。旧安装包不需要兼容，旧微信 CLI 本机状态可重新初始化。

## 目标

- 项目根目录命名为 `wechat-mobile-office-archive`。
- GitHub 远程仓库改名为 `wechat-mobile-office-archive`，保留现有 owner。
- Python 发行包、平台后端包和平台服务命令使用同一套同时覆盖两个来源的平台名称。
- Windows 平台分发目录和开发/部署文档反映新平台名称。
- 将开发指南、CLI 快速指南、PyInstaller 入口、运行状态、日志及打包缓存分别收纳在有明确职责的目录中。
- 继续保留来源专用 CLI 命令 `wechat-cli` 与 `mobile-office-cli`，以及其各自准确的模块和配置名称。
- 现有 PostgreSQL 数据库、账号、通道、消息、媒体元数据、表结构和 Alembic 迁移历史全部保留。
- 用数据库备份的副本验证新程序，再将新程序切换到原数据库。

## 非目标

- 不重命名父目录 `xinju`。该目录包含多个无关项目和资料。
- 不迁移、删改或重建现有 PostgreSQL 数据。
- 不更改数据库名称、Schema、表名、迁移 revision、`DATABASE_URL` 指向或 `ARCHIVE_SECRET_KEY`。
- 不更改 `ARCHIVE_MEDIA_DIR` 默认路径。磁盘媒体文件与 PostgreSQL 中的相对路径相互依赖。
- 不搬移 `web/dist`、`web/node_modules` 或 `.venv311`，它们由现有开发和启动入口直接使用。
- 不重命名仍专属于微信的 `wechat-cli` 命令、`wechat_cli` 源码包、`WECHAT_CLI_*` 环境变量或 `~/.wechat-cli` 状态目录。
- 不要求旧的全局安装、快捷方式或脚本继续兼容。用户会删除旧安装并安装新版本。

## 方案比较

1. **只改本地项目根目录**：实现简单，运行风险低，但发行包和平台服务仍沿用微信专属命名，不能完整解决平台身份问题。
2. **改项目根目录和平台自身名称，保留来源专属组件名称**：项目目录、Python 平台发行包、后端平台包、服务命令、Windows 平台分发目录和相关文档统一改名。微信与中移办公各自的 CLI、环境变量和本机状态目录继续使用来源名称。数据库不迁移。采用此方案，因为它解决平台名称偏窄的问题，同时保留两套来源工具的语义。
3. **全量替换所有含 `wechat` 的名称**：还会重命名微信 CLI、状态目录、来源环境变量及数据库标识。它混淆了平台名称与微信来源名称，并扩大数据迁移风险，不采用。

## 名称

- 新项目根目录：`wechat-mobile-office-archive`。
- 平台发行包、后端 Python 包和服务命令以 `wechat_mobile_office_archive` / `wechat-mobile-office-archive` 为统一名称。
- 来源命令继续为 `wechat-cli` 和 `mobile-office-cli`。
- Windows 平台运行产物使用新的平台分发目录名称；其中来源 CLI 的可执行文件名保持不变。
- GitHub 仓库改名为 `sunset2131/wechat-mobile-office-archive`，owner 保持不变。
- 本地 `origin` remote 更新为新仓库 URL。父目录 `xinju` 保持原名。

## 目录布局

- 根目录保留项目入口和仓库级配置：`README.md`、`.env.example`、`pyproject.toml`、`start.ps1`、`start.bat`、`build_windows.py`、`alembic.ini`、`migrations/`、`sql/`、`tests/`、`web/`、`npm/` 及两个 Python 包。
- Windows 开发指南与微信 CLI 快速指南移入 `docs/development/` 和 `docs/cli/`。
- PyInstaller 的两个入口脚本移入 `scripts/entrypoints/`，构建脚本继续留在根目录。
- Python/Windows 构建产物集中到 `.artifacts/build/` 与 `.artifacts/dist/`。正式分发目录 `wechat-mobile-office-archive-dist/` 保持根级可见。
- 服务控制文件与日志集中到 `.runtime/service/` 和 `.runtime/logs/`。移动日志文件时保留其内容与文件名。
- 临时测试缓存可清理。旧虚拟环境在新项目目录下重新创建；数据库、媒体归档、`.env` 和正式分发目录保留。

## 数据与切换

- 现有数据库是唯一正式数据源。程序包和代码目录改名不改变数据库 schema 或数据模型。
- 默认媒体归档目录保持原路径，确保数据库中已有的 `relative_path` 继续解析到现存文件。
- 部署配置保留原 `DATABASE_URL` 与 `ARCHIVE_SECRET_KEY`，以便连接既有数据并保持现有派生身份稳定。保留其余 `.env` 设置，除非用户主动更改。
- 切换前生成 PostgreSQL 备份。新程序先连接备份恢复出的验证副本，检查迁移状态、账号、通道、消息和媒体元数据读取。
- 验证通过后，将新程序配置为连接原数据库，并检查 `/healthz`、`/readyz`、登录、通道和消息读取。
- 新项目路径使用全新的 `.venv311`，避免旧 editable install 和脚本入口仍指向原目录。
- 不对原数据库执行删除、重建或数据搬迁。若启动流程执行 Alembic upgrade，应确认没有新增破坏性迁移。

## 验收

- Python 开发安装、`wechat-cli`、`mobile-office-cli` 和新的平台服务命令可运行。
- Windows 打包能生成平台服务与两个来源 CLI，移动办公 SQLCipher 依赖被正确包含。
- 前端生产构建和相关自动化测试通过。
- 新项目目录可启动 Web 与 Worker，并通过健康和就绪检查。
- 在验证数据库副本上读取原有账号、通道、消息与媒体记录。
- 切换使用原数据库后，原有数据仍可读取，未丢失通道或归档消息。
- 父目录和无关文件未移动，工作区及 Windows 启动/构建脚本只引用新项目路径。
- GitHub 仓库显示新名称，推送/拉取在更新后的 `origin` URL 上成功。
- 根目录仅保留常用入口、仓库级配置和核心项目目录；辅助指南、PyInstaller 入口、运行状态、日志及构建缓存分别位于上述目录。

## 尚待实施者处理

- 将 `wechat_archive` 平台 Python 包重命名为 `wechat_mobile_office_archive`，并更新应用导入、PyInstaller 配置、启动入口、包发现配置、测试夹具与文档。
- 将平台发行名及服务入口重命名为 `wechat-mobile-office-archive`，继续注册两个来源 CLI。
- 更新 Windows 构建输出目录与平台分发目录，同时保留两个 CLI 可执行文件名称。
- 更新所有对开发指南、CLI 快速指南、入口脚本、运行时目录和构建目录的引用，并保留本机日志内容。
- 在不泄露任何数据库凭据或密钥的前提下执行备份、副本验证和上线检查。
- 不更改 `wechat_cli` 下只服务微信数据的模块和调用契约。
