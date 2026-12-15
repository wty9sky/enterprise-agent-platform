// 垂直行业 Demo：租户级模板切换、两套白底主题、角色切换边界。
import { expect, Page, test } from '@playwright/test';
import { DEMO, login } from './helpers';

async function switchIndustry(page: Page, id: string) {
  await page.locator('#industryTemplateBtn').click();
  const option = page.locator(`.industry-option[data-industry-id="${id}"]`);
  await expect(option).toBeVisible();
  await option.click();
  await page.getByRole('button', { name: '确认切换' }).click();
}

test.describe('垂直行业 Demo', () => {
  test('两个行业可切换，欢迎语与主题色联动', async ({ page }) => {
    await login(page, DEMO.tenantAdmin.email, DEMO.tenantAdmin.password);
    await page.locator('#industryTemplateBtn').click();
    await expect(page.locator('.industry-option')).toHaveCount(2);
    await page.getByRole('button', { name: '取消' }).click();

    const cases = [
      { id: 'retail-ops', org: 'retail-ops', welcome: '先看订单履约和退款风险', color: '#3d70d7' },
      { id: 'hr-shared-service', org: 'hr-shared-service', welcome: 'HRBP / 招聘负责人的筛选与协同工作台', color: '#2d5bd8' },
    ];

    for (const item of cases) {
      await switchIndustry(page, item.id);
      await expect(page.locator('#consoleView')).toHaveAttribute('data-industry', item.id);
      await expect(page.locator('#accountBtn')).toHaveAttribute('data-org', item.org);
      await expect(page.locator('#industryHero')).toContainText(item.welcome);
      const metrics = item.id === 'hr-shared-service' ? '#hrMetrics' : '#industryMetrics';
      await expect(page.locator(`${metrics} .industry-metric`)).toHaveCount(4);
      const color = await page.evaluate(() =>
        getComputedStyle(document.documentElement).getPropertyValue('--cobalt').trim(),
      );
      expect(color).toBe(item.color);
    }
  });

  test('切换角色只改变操作人，不改变行业模板', async ({ page }) => {
    await login(page, DEMO.tenantAdmin.email, DEMO.tenantAdmin.password);
    await switchIndustry(page, 'retail-ops');
    await expect(page.locator('#consoleView')).toHaveAttribute('data-industry', 'retail-ops');

    await page.locator('#accountBtn').click();
    await page.getByRole('menuitem', { name: '切换角色' }).click();
    const currentUser = await page.locator('#userSelect').inputValue();
    const nextUser = currentUser === 'retail_ops' ? 'retail_admin' : 'retail_ops';
    await page.locator('#userSelect').selectOption(nextUser);
    await page.getByRole('button', { name: '确认切换' }).click();

    await expect(page.locator('#accountBtn')).toHaveAttribute('data-user', nextUser);
    await expect(page.locator('#consoleView')).toHaveAttribute('data-industry', 'retail-ops');
  });
});
