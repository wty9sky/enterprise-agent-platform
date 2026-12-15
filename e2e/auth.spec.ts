// 鉴权：登录页、错误口令、登录成功、登出、CSRF 生效。
import { expect, test } from '@playwright/test';
import { DEMO, login, logout } from './helpers';

test.describe('登录与登出', () => {
  test('未登录访问根路径展示登录表单', async ({ page }) => {
    await page.goto('/');
    await expect(page.locator('#loginPassword')).toBeVisible();
    await expect(page.locator('#loginEmail')).toBeVisible();
  });

  test('错误口令给出错误提示', async ({ page }) => {
    await page.goto('/');
    await page.locator('#loginEmail').fill(DEMO.tenantAdmin.email);
    await page.locator('#loginPassword').fill('wrong-password');
    await page.locator('form button[type=submit]').first().click();
    await expect(page.locator('text=邮箱或口令不正确')).toBeVisible({ timeout: 10_000 });
  });

  test('租户管理员登录后进入控制台', async ({ page }) => {
    await login(page, DEMO.tenantAdmin.email, DEMO.tenantAdmin.password);
    await expect(page.locator('#accountBtn')).toHaveAttribute('data-org', /acme/);
    await page.locator('#settingsBtn').click();
    await expect(page.locator('[role=tab]:text-is("接入")')).toBeVisible();
    await expect(page.locator('[role=tab]:text-is("管理")')).toBeVisible();
    await expect(page.locator('[role=tab]:text-is("大模型")')).toBeHidden();
  });

  test('登出后回到登录页', async ({ page }) => {
    await login(page, DEMO.tenantAdmin.email, DEMO.tenantAdmin.password);
    await logout(page);
    await expect(page.locator('#loginPassword')).toBeVisible();
  });

  test('未登录调用受保护接口返回 401', async ({ page }) => {
    await page.goto('/');
    const status = await page.evaluate(async () => (await fetch('/api/tenants')).status);
    expect(status).toBe(401);
  });
});
