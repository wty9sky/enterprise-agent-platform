// 一条命令：构建控制台 → 启动全部服务 → 就绪后打开浏览器 → 保持前台运行
const { spawn, spawnSync } = require('child_process');
const http = require('http');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');
const URL = process.env.DEV_OPEN_URL || 'http://127.0.0.1:8099';

function log(message) {
  console.log('[dev] ' + message);
}

function isHealthy() {
  return new Promise((resolve) => {
    const request = http.get(`${URL}/api/health`, (response) => {
      response.resume();
      resolve(response.statusCode === 200);
    });
    request.on('error', () => resolve(false));
    request.setTimeout(1000, () => {
      request.destroy();
      resolve(false);
    });
  });
}

async function waitHealthy(timeoutMs = 90000) {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    if (await isHealthy()) return true;
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  return false;
}

function openBrowser() {
  let command;
  let args;
  if (process.platform === 'darwin') {
    command = 'open';
    args = [URL];
  } else if (process.platform === 'win32') {
    command = 'cmd';
    args = ['/c', 'start', '', URL];
  } else {
    command = 'xdg-open';
    args = [URL];
  }
  try {
    const child = spawn(command, args, { stdio: 'ignore', detached: true });
    child.on('error', () => log(`无法自动打开浏览器，请手动访问 ${URL}`));
    child.unref();
  } catch {
    log(`无法自动打开浏览器，请手动访问 ${URL}`);
  }
}

function buildWeb() {
  log('构建控制台…');
  const result = spawnSync('npm', ['run', 'build:web'], {
    cwd: ROOT,
    stdio: 'inherit',
    shell: process.platform === 'win32',
  });
  if (result.status !== 0) process.exit(result.status || 1);
}

async function main() {
  if (await isHealthy()) {
    log('服务已在运行，直接打开页面');
    openBrowser();
    return;
  }

  buildWeb();
  log('启动平台、MCP 服务与演示模型…');

  const dev = spawn('bash', ['scripts/dev.sh'], {
    cwd: ROOT,
    stdio: 'inherit',
    detached: process.platform !== 'win32',
  });

  const shutdown = (signal = 'SIGTERM') => {
    if (dev.pid && !dev.killed) {
      try {
        if (process.platform === 'win32') dev.kill(signal);
        else process.kill(-dev.pid, signal);
      } catch {
        try { dev.kill(signal); } catch { /* 已退出 */ }
      }
    }
    process.exit(0);
  };
  process.on('SIGINT', () => shutdown('SIGINT'));
  process.on('SIGTERM', () => shutdown('SIGTERM'));
  dev.on('exit', (code) => process.exit(code === null ? 0 : code));

  if (!(await waitHealthy())) {
    log('服务启动超时，请查看上方日志');
    return;
  }
  log(`服务就绪，正在打开 ${URL}`);
  openBrowser();
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
