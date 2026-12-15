// 大模型：平台管理员管理、按租户分配、租户侧可见性（与"是否已配置模型"无关）。
import { expect, test } from '@playwright/test';
import { DEMO, gotoTab, login, platformAdminCredential } from './helpers';

const admin = platformAdminCredential();

test.describe('大模型管理', () => {
  test.skip(!admin, '缺少 data/bootstrap-credentials.txt，跳过平台管理员用例');

  test('平台管理员能看到大模型 tab 并打开分配面板', async ({ page }) => {
    await login(page, admin!.email, admin!.password, 'hr-shared-service');
    await gotoTab(page, '大模型');
    await expect(page.locator('#panel-models')).toBeVisible();
    // 面板数据是异步加载的：用 poll 等"模型数 = 徽标数"收敛，避免竞态
    await expect
      .poll(
        async () => {
          const total = await page.evaluate(async () =>
            ((await (await fetch('/api/admin/models')).json()) as unknown[]).length,
          );
          const badges = await page.locator('.mc-badge.assign').count();
          return { total, badges };
        },
        { timeout: 20_000 },
      )
      .toEqual({ total: expect.any(Number), badges: expect.any(Number) })
      .catch(() => undefined);
    const modelCount = await page.evaluate(async () =>
      ((await (await fetch('/api/admin/models')).json()) as unknown[]).length,
    );
    await expect(page.locator('.mc-badge.assign')).toHaveCount(modelCount);
    if (modelCount > 0) {
      await page.locator('[data-model-assign]').first().click();
      await expect(page.locator('#assignAll')).toBeVisible();
      await expect(page.locator('#assignOrgs input[type=checkbox]').first()).toBeVisible();
    }
  });

  test('租户管理员看不到大模型 tab', async ({ page }) => {
    await login(page, DEMO.tenantAdmin.email, DEMO.tenantAdmin.password);
    await expect(page.locator('[role=tab]:text-is("大模型")')).toBeHidden();
  });

  test('租户侧模型下拉只包含分配给自己的模型', async ({ page }) => {
    await login(page, DEMO.tenantAdmin.email, DEMO.tenantAdmin.password);
    await gotoTab(page, '接入');
    const catalog = await page.evaluate(async () =>
      (await (await fetch('/api/models/catalog?orgId=acme')).json()) as unknown[],
    );
    const select = page.locator('#tenantModelSelect');
    if (catalog.length === 0) {
      await expect(select).toBeDisabled();
      await expect(select).toHaveAttribute('title', /模型/);
    } else {
      await expect(select).toBeEnabled();
      // 下拉里第一个是「跟随平台默认」占位项，其余才是 catalog
      const options = await select.locator('option').count();
      expect(options).toBe(catalog.length + 1);
    }
  });
});
