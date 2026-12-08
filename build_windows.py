#!/usr/bin/env python3
"""
Windows exe 打包脚本

使用方法（在 Windows 上运行）：
1. pip install pyinstaller
2. python build_windows.py
3. exe 自动复制到 wechat-mobile-office-archive-dist/wechat-cli.exe
"""

import os
import sys
import shutil
import subprocess

# 确保在项目根目录运行
script_dir = os.path.dirname(os.path.abspath(__file__))
os.chdir(script_dir)

print("=" * 60)
print("  微信与中移办公 CLI Windows exe 打包")
print("=" * 60)

# 1. Use isolated output directories so existing build/dist artifacts are preserved.
print("\n[1/5] 使用独立构建目录...")
artifact_root = ".artifacts"
wechat_build = os.path.join(artifact_root, "build", "wechat-cli")
wechat_dist = os.path.join(artifact_root, "dist", "wechat-cli")
mobile_build = os.path.join(artifact_root, "build", "mobile-office-cli")
mobile_dist = os.path.join(artifact_root, "dist", "mobile-office-cli")
for directory in (wechat_build, wechat_dist, mobile_build, mobile_dist):
    os.makedirs(directory, exist_ok=True)

# 2. 确保 PyInstaller 已安装
print("\n[2/5] 检查 PyInstaller...")
try:
    import PyInstaller
    print("  PyInstaller 已安装")
except ImportError:
    print("  安装 PyInstaller...")
    subprocess.run([sys.executable, "-m", "pip", "install", "pyinstaller"], check=True)

# 3. 创建 spec 文件（更好的控制）
print("\n[3/5] 创建 spec 文件...")
entry_path = os.path.join(script_dir, "scripts", "entrypoints", "entry.py")
spec_content = '''# -*- mode: python ; coding: utf-8 -*-

block_cipher = None

a = Analysis(
    [__ENTRY_PATH__],
    pathex=[__PROJECT_ROOT__],
    binaries=[],
    datas=[],
    hiddenimports=[
        'wechat_cli',
        'wechat_cli.main',
        'wechat_cli.core',
        'wechat_cli.core.config',
        'wechat_cli.core.context',
        'wechat_cli.core.crypto',
        'wechat_cli.core.messages',
        'wechat_mobile_office_archive.collector.media',
        'wechat_cli.core.contacts',
        'wechat_cli.core.db_cache',
        'wechat_cli.core.key_utils',
        'wechat_cli.keys',
        'wechat_cli.keys.scanner_windows',
        'wechat_cli.keys.common',
        'wechat_cli.commands',
        'wechat_cli.commands.init',
        'wechat_cli.commands.sessions',
        'wechat_cli.commands.history',
        'wechat_cli.commands.search',
        'wechat_cli.commands.contacts',
        'wechat_cli.commands.new_messages',
        'wechat_cli.commands.members',
        'wechat_cli.commands.export',
        'wechat_cli.commands.stats',
        'wechat_cli.commands.unread',
        'wechat_cli.commands.favorites',
        'wechat_cli.output',
        'Crypto',
        'Crypto.Cipher',
        'Crypto.Cipher.AES',
        'zstandard',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'wechat_cli.keys.scanner_macos',
        'wechat_cli.keys.scanner_linux',
        'PyObjCTools',
        'objc',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='wechat-cli',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
'''
spec_content = spec_content.replace("__ENTRY_PATH__", repr(entry_path))
spec_content = spec_content.replace("__PROJECT_ROOT__", repr(script_dir))

wechat_spec = os.path.join(wechat_build, "wechat-cli.spec")
with open(wechat_spec, "w", encoding="utf-8") as f:
    f.write(spec_content)
print(f"  创建: {wechat_spec}")

# 4. 运行 PyInstaller
print("\n[4/5] 构建 wechat-cli...")
result = subprocess.run(
    [sys.executable, "-m", "PyInstaller", "--clean", "--distpath", wechat_dist,
     "--workpath", wechat_build, wechat_spec],
    check=False
)

if result.returncode == 0:
    exe_path = os.path.join(wechat_dist, "wechat-cli.exe")
    if os.path.exists(exe_path):
        size_mb = os.path.getsize(exe_path) / 1024 / 1024
        
        # 复制到分发目录
        dist_dir = "wechat-mobile-office-archive-dist"
        if os.path.exists(dist_dir):
            dest_path = os.path.join(dist_dir, "wechat-cli.exe")
            shutil.copy2(exe_path, dest_path)
            print(f"\n  已复制到: {dest_path}")
        
        mobile_dll = os.path.abspath(os.path.join(
            "wechat_mobile_office_archive", "mobile_office", "bin", "e_sqlcipher_x64.dll"
        ))
        mobile_args = [
            sys.executable,
            "-m",
            "PyInstaller",
            "--clean",
            "--onefile",
            "--name",
            "mobile-office-cli",
            "--distpath",
            mobile_dist,
            "--workpath",
            mobile_build,
            "--specpath",
            mobile_build,
            "--paths",
            script_dir,
        ]
        if os.path.exists(mobile_dll):
            mobile_args += [
                "--add-data",
                f"{mobile_dll}{os.pathsep}wechat_mobile_office_archive/mobile_office/bin",
            ]
        else:
            print("\n[!] 未找到 wechat_mobile_office_archive/mobile_office/bin/e_sqlcipher_x64.dll，打包产物不含 SQLCipher 库")
        mobile_args.append(os.path.join("scripts", "entrypoints", "entry_mobile_office.py"))
        mobile_result = subprocess.run(mobile_args, check=False)
        if mobile_result.returncode != 0:
            print("\n[!] mobile-office-cli PyInstaller 失败")
            sys.exit(1)
        mobile_exe_path = os.path.join(mobile_dist, "mobile-office-cli.exe")
        if os.path.exists(dist_dir):
            shutil.copy2(
                mobile_exe_path,
                os.path.join(dist_dir, "mobile-office-cli.exe"),
            )
            print(f"  已复制到: {os.path.join(dist_dir, 'mobile-office-cli.exe')}")

        print("\n" + "=" * 60)
        print("  两个 CLI 打包成功!")
        print("=" * 60)
        print(f"\n  WeChat 构建: {os.path.abspath(exe_path)}")
        print(f"  Mobile Office 构建: {os.path.abspath(mobile_exe_path)}")
        print(f"  分发: {os.path.abspath(os.path.join(dist_dir, 'wechat-cli.exe'))}")
        print(f"  WeChat 大小: {size_mb:.1f} MB")
        print("\n使用方法:")
        print("  cd wechat-mobile-office-archive-dist")
        print("  wechat-cli.exe init          # 初始化")
        print("  wechat-cli.exe sessions      # 查看会话")
        print("  wechat-cli.exe --daily       # 每日导出")
    else:
        print("\n[!] 未找到输出文件")
        sys.exit(1)
else:
    print("\n[!] PyInstaller 失败")
    sys.exit(1)
