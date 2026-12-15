// 端到端测试公共方法：登录、读平台管理员口令、等待控制台就绪。
import { expect, Page } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';

const ROOT = path.resolve(__dirname, '..');

export const DEMO = {
  tenantAdmin: { email: 'alice@acme.local', password: 'Alice@123456' },
  member: { email: 'bob@acme.local', password: 'Bob@123456' },
  otherTenant: { email: 'carol@globex.local', password: 'Carol@123456' },
};

export function platformAdminCredential() {
  const file = path.join(ROOT, 'data', 'bootstrap-credentials.txt');
  if (!fs.existsSync(file)) return null;
  const lines = fs.readFileSync(file, 'utf-8').split('\n');
  const email = lines.find((l) => l.startsWith('邮箱：'))?.split('：')[1]?.trim();
  const password = lines.find((l) => l.startsWith('口令：'))?.split('：')[1]?.trim();
  return email && password ? { email, password } : null;
}

/** 走真实登录接口（比点表单稳），然后整页刷新进入控制台。 */
export async function login(page: Page, email: string, password: string, expectedOrg?: string) {
  await page.goto('/');
  await page.waitForFunction(() => (window as any).fetch !== undefined);
  const status = await page.evaluate(
    async ({ email, password }) => {
      const session = await (await fetch('/api/auth/session')).json();
      const response = await fetch('/api/auth/login', {
        method: 'POST',
        headers: { 'content-type': 'application/json', 'X-CSRF-Token': session.csrfToken },
        body: JSON.stringify({ email, password }),
      });
      return response.status;
    },
    { email, password },
  );
  expect(status, `登录失败：${email}`).toBe(200);
  await page.reload();
  // 等 UI 真正拿到会话（而不是等某个文案恰好刷新）
  await page.waitForFunction(
    async () => {
      const payload = await (await fetch('/api/auth/session')).json();
      return payload.authenticated === true;
    },
    { timeout: 20_000 },
  );
  if (expectedOrg === 'hr-shared-service') {
    await expect(page.locator('#openChatBtn')).toBeVisible({ timeout: 20_000 });
  } else {
    await expect(page.locator('#composerInput')).toBeVisible({ timeout: 20_000 });
  }
  const accountBtn = page.locator('#accountBtn');
  await expect(accountBtn).toBeVisible({ timeout: 20_000 });
  const orgPattern = expectedOrg || email.split('@')[1].split('.')[0];
  await expect(accountBtn).toHaveAttribute('data-org', new RegExp(orgPattern), { timeout: 20_000 });
}

export async function logout(page: Page) {
  await page.evaluate(async () => {
    const session = await (await fetch('/api/auth/session')).json();
    await fetch('/api/auth/logout', {
      method: 'POST',
      headers: { 'X-CSRF-Token': session.csrfToken },
    });
  });
  await page.reload();
}

export async function gotoTab(page: Page, label: string) {
  const settings = page.locator('#settingsBtn');
  if (await settings.count()) await settings.click();
  const tab = page.locator(`[role=tab]:text-is("${label}")`);
  await tab.click();
  await expect(tab).toHaveAttribute('aria-selected', 'true');
}
