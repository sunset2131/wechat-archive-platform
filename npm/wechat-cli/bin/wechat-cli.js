#!/usr/bin/env node

const { execFileSync } = require('child_process');
const path = require('path');
const fs = require('fs');

const PLATFORM_PACKAGES = {
  'darwin-arm64': '@canghe_ai/wechat-cli-darwin-arm64',
  'darwin-x64':   '@canghe_ai/wechat-cli-darwin-x64',
  'linux-x64':    '@canghe_ai/wechat-cli-linux-x64',
  'linux-arm64':  '@canghe_ai/wechat-cli-linux-arm64',
  'win32-x64':    '@canghe_ai/wechat-cli-win32-x64',
};

const platformKey = `${process.platform}-${process.arch}`;
const ext = process.platform === 'win32' ? '.exe' : '';

function getBinaryPath() {
  // 1. 环境变量覆盖
  if (process.env.WECHAT_CLI_BINARY) {
    const overridePath = path.resolve(process.env.WECHAT_CLI_BINARY);
    if (!fs.existsSync(overridePath)) {
      throw new Error(`wechat-cli: WECHAT_CLI_BINARY does not exist: ${overridePath}`);
    }
    return overridePath;
  }

  // 2. 从平台包解析
  const pkg = PLATFORM_PACKAGES[platformKey];
  if (!pkg) {
    throw new Error(`wechat-cli: unsupported platform ${platformKey}`);
  }

  try {
    return require.resolve(`${pkg}/bin/wechat-cli${ext}`);
  } catch {
    try {
      const packageDir = path.dirname(require.resolve(`${pkg}/package.json`));
      const binaryPath = path.join(packageDir, `bin/wechat-cli${ext}`);
      if (fs.existsSync(binaryPath)) return binaryPath;
    } catch {
      // The optional platform package is not installed.
    }
  }

  throw new Error(
    `wechat-cli: binary package ${pkg} is not installed for ${platformKey}.\n` +
    'Reinstall with: npm install -g @canghe_ai/wechat-cli --include=optional'
  );
}

try {
  execFileSync(getBinaryPath(), process.argv.slice(2), {
    stdio: 'inherit',
    env: { ...process.env },
  });
} catch (e) {
  if (e && e.status != null) process.exit(e.status);
  console.error(e && e.message ? e.message : String(e));
  process.exit(1);
}
