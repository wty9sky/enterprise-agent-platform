// 控制台结构：tab 可见性、输入锁与模型状态一致、无横向溢出、成员只读。
import { expect, test } from '@playwright/test';
import { DEMO, gotoTab, login } from './helpers';

test.describe('控制台', () => {
  test('成员只看到基础 tab', async ({ page }) => {
    await login(page, DEMO.member.email, DEMO.member.password);
    await page.locator('#settingsBtn').click();
    const labels = (await page.locator('[role=tab]:visible').allInnerTexts()).map((t) => t.trim());
    expect(labels).not.toContain('管理');
    expect(labels).not.toContain('平台');
    expect(labels).not.toContain('大模型');
  });

  test('输入框状态与是否配置模型一致', async ({ page }) => {
    await login(page, DEMO.tenantAdmin.email, DEMO.tenantAdmin.password);
    const configured = await page.evaluate(async () => {
      const payload = await (await fetch('/api/models/current?orgId=acme')).json();
      return payload.configured as boolean;
    });
    const composer = page.locator('#composerInput');
    if (configured) {
      await expect(composer).toBeEnabled();
    } else {
      await expect(composer).toBeDisabled();
      await expect(composer).toHaveAttribute('placeholder', /模型/);
    }
  });

  test('1500x940 无横向溢出', async ({ page }) => {
    await login(page, DEMO.tenantAdmin.email, DEMO.tenantAdmin.password);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow).toBeLessThanOrEqual(1);
  });

  test('移动端 390x844 无横向溢出', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await login(page, DEMO.tenantAdmin.email, DEMO.tenantAdmin.password);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow).toBeLessThanOrEqual(1);
  });

  test('成员权限页只读', async ({ page }) => {
    await login(page, DEMO.member.email, DEMO.member.password);
    await gotoTab(page, '权限');
    await expect(page.locator('#panel-permissions')).toBeVisible();
    await expect(page.locator('#panel-permissions form')).toHaveCount(0);
  });
});
