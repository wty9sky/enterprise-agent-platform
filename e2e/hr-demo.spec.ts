// HR 共享服务 Demo：真实数据、评分表、邀约草稿、人工确认与审计。
import { expect, Page, test } from '@playwright/test';
import { login } from './helpers';

const HR_ADMIN = { email: 'hr.admin@demo.local', password: 'Hr@123456' };

async function ensureSession(page: Page) {
  const status = await page.evaluate(async () => {
    const session = await (await fetch('/api/auth/session')).json();
    const response = await fetch('/api/sessions', {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'X-CSRF-Token': session.csrfToken },
      body: JSON.stringify({
        orgId: 'hr-shared-service',
        userId: 'hr_admin',
        sessionId: 'hr-demo-session',
        title: 'HR 筛选工作台',
      }),
    });
    return response.status;
  });
  expect([200, 201]).toContain(status);
  await page.reload();
  await expect(page.locator('#openChatBtn')).toBeVisible({ timeout: 20_000 });
}

async function openChat(page: Page) {
  await page.locator('#openChatBtn').click();
  await expect(page.locator('#composerInput')).toBeEnabled({ timeout: 20_000 });
}

async function closeChat(page: Page) {
  await page.locator('#closeChatBtn').click();
  await expect(page.locator('#openChatBtn')).toBeVisible();
}

test.describe('招聘与 HR 共享服务 Demo', () => {
  test('首页展示实时卡片、岗位简历与评分排序', async ({ page }) => {
    await login(page, HR_ADMIN.email, HR_ADMIN.password, 'hr-shared-service');
    await ensureSession(page);

    await expect(page.locator('#hrWorkbench')).toBeVisible();
    await expect(page.locator('#hrMetrics .industry-metric')).toHaveCount(4);
    await expect(page.locator('#hrMetrics')).toContainText('在招岗位');
    await expect(page.locator('#hrMetrics')).toContainText('待筛简历');
    await expect(page.locator('#hrMetrics')).toContainText('今日面试');
    await expect(page.locator('#hrMetrics')).toContainText('入职待办');

    const rows = page.locator('#hrCandidateTable tbody tr');
    await expect(rows).toHaveCount(10);
    await expect(rows.first()).toContainText('张敏');
    await expect(rows.first()).toContainText('96%');
    await openChat(page);
    await expect(page.locator('#scenes')).toContainText('筛选产品经理候选人');
    await expect(page.locator('#scenes')).toContainText('生成高级销售 JD');
    await expect(page.locator('#industryHero')).toContainText('JD 生成');
    await expect(page.locator('#industryHero')).toContainText('岗位库');
  });

  test('演示脚本：评分表、邀约草稿、人工确认与审计', async ({ page }) => {
    await login(page, HR_ADMIN.email, HR_ADMIN.password, 'hr-shared-service');
    await ensureSession(page);
    await openChat(page);

    await page.locator('#composerInput').fill('筛选 10 份产品经理简历');
    await page.locator('#sendBtn').click();
    await expect(page.locator('#stream')).toContainText('简历筛选结果', { timeout: 30_000 });
    await expect(page.locator('#stream')).toContainText('96%', { timeout: 30_000 });
    await closeChat(page);

    const rows = page.locator('#hrCandidateTable tbody tr');
    await rows.nth(0).locator('input[type="checkbox"]').check();
    await rows.nth(1).locator('input[type="checkbox"]').check();
    await page.getByRole('button', { name: '生成邀约邮件草稿' }).click();
    await expect(page.locator('#hrInviteDraft')).toContainText('张敏');
    await expect(page.locator('#hrInviteDraft')).toContainText('面试邀约邮件草稿');

    await page.getByRole('button', { name: '发送邀约', exact: true }).click();
    await expect(page.getByRole('heading', { name: '确认发送面试邀约' })).toBeVisible();
    await expect(page.locator('.hr-confirm')).toContainText('风险提示');
    await page.locator('#hrConfirmAction').click();
    await expect(page.locator('.hr-audit-note')).toContainText('permission.ask');
    await expect(page.locator('.hr-audit-note')).toContainText('approval.allow');

    await page.getByRole('button', { name: '查看审计' }).click();
    await expect(page.locator('#panel-audit')).toContainText('hr_send_invite');
  });

  test('Agent 发起邀约时进入人工审批', async ({ page }) => {
    await login(page, HR_ADMIN.email, HR_ADMIN.password, 'hr-shared-service');
    await ensureSession(page);
    await openChat(page);

    await page.locator('#composerInput').fill('发送邀约');
    await page.locator('#sendBtn').click();
    const approval = page.locator('.appr').last();
    await expect(approval).toBeVisible({ timeout: 30_000 });
    await expect(approval).toContainText('hr_send_invite');
    await approval.locator('button[data-decision="allow"]').click();
    await expect(approval).toContainText('ALLOWED', { timeout: 30_000 });
    await page.close();
  });

  test('左右分栏、系统状态弹窗与多数据表切换', async ({ page }) => {
    await login(page, HR_ADMIN.email, HR_ADMIN.password, 'hr-shared-service');
    await ensureSession(page);

    await expect(page.locator('#hrSidebar')).toBeVisible();
    await expect(page.locator('.hr-nav-item[data-section="overview"]')).toContainText('业务概览');
    await expect(page.locator('#businessOverviewBtn')).toHaveCount(0);
    await expect(page.locator('#hrQuickCommands')).toHaveCount(0);
    await expect(page.locator('#hrPanelQuickCommands')).toContainText('筛选候选人');

    await page.locator('#hrSidebarToggle').click();
    await expect(page.locator('#hrSidebar')).toHaveClass(/collapsed/);
    await page.locator('#hrSidebarToggle').click();
    await expect(page.locator('#hrSidebar')).not.toHaveClass(/collapsed/);

    await page.locator('#systemStatusBtn').click();
    await expect(page.locator('#systemStatusPanel')).toContainText('平台状态');
    await expect(page.locator('#systemStatusPanel')).toContainText('DB');
    await expect(page.locator('#systemStatusPanel')).toContainText('STATE');
    await expect(page.locator('#systemStatusPanel')).toContainText('MODEL');
    await expect(page.locator('#systemStatusPanel')).toContainText('PERM');
    await page.locator('#systemStatusBtn').click();

    await page.locator('.hr-nav-item[data-section="jobs"]').click();
    await expect(page.locator('#hrJobTable')).toBeVisible();
    await expect(page.locator('#industryHero')).toHaveCount(0);
    await expect(page.locator('#hrMetrics')).toHaveCount(0);
    await expect(page.locator('#hrQuickCommands')).toHaveCount(0);
    await expect(page.locator('#hrPanelQuickCommands')).toHaveCount(0);
    await expect(page.locator('#scenes')).toHaveCount(0);
    await page.locator('#hrDataTable').selectOption('interviews');
    await expect(page.locator('#hrInterviewTable')).toBeVisible();
    await page.locator('.hr-nav-item[data-section="overview"]').click();
    await expect(page.locator('#hrCandidateTable tbody tr')).toHaveCount(10);
    const overflowY = await page.locator('#hrMain').evaluate((el) => getComputedStyle(el).overflowY);
    expect(overflowY).toBe('auto');
  });

  test('图文文档导入、增量去重与向量检索', async ({ page }) => {
    await login(page, HR_ADMIN.email, HR_ADMIN.password, 'hr-shared-service');
    await ensureSession(page);

    await page.locator('.hr-nav-item[data-section="knowledge"]').click();
    await expect(page.locator('#hrKnowledge')).toBeVisible();
    await expect(page.locator('.hr-doc-item').filter({ hasText: '员工手册' }).first()).toBeVisible();

    const stamp = Date.now().toString();
    await page.locator('#hrDocTitle').fill(`增量更新演示说明-${stamp}`);
    await page.locator('#hrDocText').fill(`演示标记 ${stamp}：增量更新演示，文档不会被截断，完整原文会进入向量库。`);
    await page.locator('#hrDocImportBtn').click();
    await expect(page.locator('#hrDocResult')).toContainText('已写入');

    await page.locator('#hrDocImportBtn').click();
    await expect(page.locator('#hrDocResult')).toContainText('已跳过重复向量化');

    await page.locator('#hrDocSearch').fill('增量更新');
    await page.locator('#hrDocSearchBtn').click();
    await expect(page.locator('.hr-hit').first()).toContainText('文档不会被截断');
  });

  test('HR 排在行业模板第一位，会话入口在页面内', async ({ page }) => {
    await login(page, HR_ADMIN.email, HR_ADMIN.password, 'hr-shared-service');
    await ensureSession(page);

    await expect(page.locator('#sessionMenuBtn')).toHaveCount(0);
    await expect(page.locator('#hrNewSessionBtn')).toBeVisible();
    await expect(page.locator('#hrSideSessions')).toBeVisible();

    await page.locator('#industryTemplateBtn').click();
    await expect(page.locator('.industry-option').first()).toHaveAttribute('data-industry-id', 'hr-shared-service');
  });

  test('对话中可选择多个智能体合作', async ({ page }) => {
    await login(page, HR_ADMIN.email, HR_ADMIN.password, 'hr-shared-service');
    await ensureSession(page);
    await openChat(page);

    await page.locator('#hrAgentPicker [data-agent-id="hr-screener"]').click();
    await page.locator('#hrAgentPicker [data-agent-id="hr-evaluator"]').click();
    await expect(page.locator('#hrAgentPicker')).toContainText('2 个智能体将按顺序协作');

    await page.locator('#composerInput').fill('筛选产品经理候选人并给出评价');
    await page.locator('#sendBtn').click();
    await expect(page.locator('#stream')).toContainText('团队 ad_hoc', { timeout: 60_000 });
    await expect(page.locator('#stream')).toContainText('hr-screener', { timeout: 60_000 });
    await expect(page.locator('#stream')).toContainText('hr-evaluator', { timeout: 60_000 });
  });
});
