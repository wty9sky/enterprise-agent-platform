// 把整个项目（后端 + 已构建的控制台 + 部署清单）打成完整发布包
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');

const ROOT = path.resolve(__dirname, '..');
const args = process.argv.slice(2);
const profileAt = args.findIndex((arg) => ['--profile', '--target', '-p'].includes(arg));
const profile = profileAt >= 0 ? args[profileAt + 1] || 'full' : 'full';
const isBaota = profile === 'baota';

const name = isBaota ? 'enterprise-agent-platform-baota' : 'enterprise-agent-platform';
const distRoot = path.join(ROOT, 'dist');
const outDir = path.join(distRoot, name);
const tarPath = path.join(distRoot, `${name}.tar.gz`);

const SKIP_DIRS = new Set([
  '.git', '.github', '.venv', '.uv-cache', '.npm-cache', 'node_modules',
  'dist', 'data', 'logs', '__pycache__', '.pytest_cache', '.ruff_cache',
  'test-results', 'playwright-report', 'legacy-web',
]);
const SKIP_FILES = new Set([
  '.env', '.env.local', 'config/platform.yaml', 'config/secret.key',
  'web/tsconfig.tsbuildinfo',
]);

function shouldSkip(relPath, isDirectory) {
  const parts = relPath.split(path.sep);
  if (parts.some((part) => SKIP_DIRS.has(part))) return true;
  if (SKIP_FILES.has(relPath)) return true;
  if (!isDirectory && /\.(pyc|tsbuildinfo|log)$/.test(relPath)) return true;
  return false;
}

function copyTree(from, to) {
  fs.mkdirSync(to, { recursive: true });
  for (const entry of fs.readdirSync(from, { withFileTypes: true })) {
    const src = path.join(from, entry.name);
    const rel = path.relative(ROOT, src);
    const isDirectory = entry.isDirectory();
    if (shouldSkip(rel, isDirectory)) continue;
    const dest = path.join(to, entry.name);
    if (isDirectory) copyTree(src, dest);
    else fs.copyFileSync(src, dest);
  }
}

fs.rmSync(outDir, { recursive: true, force: true });
fs.rmSync(tarPath, { force: true });
copyTree(ROOT, outDir);

const consoleEntry = path.join(outDir, 'app', 'web', 'index.html');
if (!fs.existsSync(consoleEntry)) {
  console.error('[package] 缺少 app/web/index.html，请先执行 npm run build:web');
  process.exit(1);
}

try {
  execFileSync('tar', ['-czf', tarPath, '-C', distRoot, name], { stdio: 'inherit' });
} catch {
  console.warn('[package] 当前环境无法调用 tar，已生成目录包：' + outDir);
}

console.log('[package] 目录包：' + path.relative(ROOT, outDir));
if (fs.existsSync(tarPath)) console.log('[package] 压缩包：' + path.relative(ROOT, tarPath));
if (isBaota) {
  console.log('[package] 宝塔部署参考包内 docs/DEPLOY_BAOTA.md；nginx/systemd 清单在 deploy/ 下。');
}
