WeChat CLI Windows 快速说明
===========================

完整使用文档请查看 README.md。

一、准备
--------

1. 确保微信已经启动并登录。
2. 建议使用管理员 PowerShell。
3. 当前 Windows 扫描器已验证微信 4.1.8.x。

二、初始化
----------

直接自动检测：

    wechat-cli.exe init

如果自动检测不到目录，显式指定新版微信数据库目录：

    wechat-cli.exe init --db-dir "D:\System\Documents\xwechat_files\<wxid>\db_storage"

强制重新提取密钥：

    wechat-cli.exe init --force --db-dir "D:\System\Documents\xwechat_files\<wxid>\db_storage"

不要把旧版 WeChat Files 目录和新版 xwechat_files 目录混用。

多账号初始化（Windows）：

    wechat-cli.exe init --all

三、常用命令
------------

    wechat-cli.exe sessions --limit 10
    wechat-cli.exe history "联系人名称" --limit 20
    wechat-cli.exe search "关键词" --chat "群名称"
    wechat-cli.exe contacts --query "关键词"
    wechat-cli.exe members "群名称"
    wechat-cli.exe unread
    wechat-cli.exe new-messages
    wechat-cli.exe favorites --limit 20
    wechat-cli.exe stats "联系人名称"
    wechat-cli.exe export-html "联系人名称"

默认输出 JSON；需要文本输出时添加：

    --format text

查看完整参数：

    wechat-cli.exe COMMAND --help

四、状态文件
------------

默认保存在：

    C:\Users\<用户名>\.wechat-cli\

其中 `all_keys.json` 是敏感文件，请勿发送或提交到 Git 仓库。

五、常见问题
------------

- 找不到密钥：确认微信正在运行、使用正确的 xwechat_files 数据目录，并用管理员权限重试。
- npm 平台包缺失：改用 Python 源码安装，或使用本目录中的 Windows 可执行文件。
- 初始化后重新提取：使用 `init --force`。
