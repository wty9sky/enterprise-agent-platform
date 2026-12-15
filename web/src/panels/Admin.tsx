// 管理面板：账号表（改角色/启停/新增）、邀请码、租户设置（开关/模型/配额/通知）
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../api';
import { useApp } from '../state';
import type { OrgSettings } from '../types';
import { Empty, ErrorBox, Field, Loading, SectionHead, Switch } from '../ui';
import { cls, relTime } from '../util';
import TenantManager from './TenantManager';

interface AccountRow {
  orgId: string;
  userId: string;
  email: string;
  name: string;
  role: string;
  status: string;
  lastLoginAt: string;
}

interface InviteRow {
  code: string;
  role: string;
  createdAt: string;
  expiresAt: string;
  usedAt: string | null;
  usedBy: string | null;
}

const str = (value: unknown): string => (value === null || value === undefined ? '' : String(value));

function toAccount(raw: Record<string, unknown>): AccountRow {
  return {
    orgId: str(raw.orgId),
    userId: str(raw.userId),
    email: str(raw.email),
    name: str(raw.name),
    role: str(raw.role),
    status: str(raw.status) || 'active',
    lastLoginAt: str(raw.lastLoginAt),
  };
}

function toInvite(raw: Record<string, unknown>): InviteRow {
  return {
    code: str(raw.code),
    role: str(raw.role),
    createdAt: str(raw.createdAt),
    expiresAt: str(raw.expiresAt),
    usedAt: str(raw.usedAt) || null,
    usedBy: str(raw.usedBy) || null,
  };
}

function stamp(iso: string | null | undefined): string {
  if (!iso) return '--';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString('zh-CN', { hour12: false });
}

// 简单复制：优先 clipboard，失败退回 execCommand
function copyText(text: string): Promise<boolean> {
  const value = String(text || '');
  const fallback = () => {
    const area = document.createElement('textarea');
    area.value = value;
    area.setAttribute('readonly', '');
    area.style.position = 'fixed';
    area.style.left = '-9999px';
    document.body.appendChild(area);
    area.select();
    let ok = false;
    try {
      ok = document.execCommand('copy');
    } catch {
      ok = false;
    }
    area.remove();
    return ok;
  };
  if (navigator.clipboard && window.isSecureContext) {
    return navigator.clipboard.writeText(value).then(() => true).catch(() => fallback());
  }
  return Promise.resolve(fallback());
}

function IconChev() {
  return (
    <svg viewBox="0 0 12 12" className="chev" aria-hidden="true">
      <path d="m2.5 4.5 3.5 3.5 3.5-3.5" />
    </svg>
  );
}

const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

export default function AdminPanel() {
  const { account, org, isAdmin, toast } = useApp();
  const orgId = org?.orgId || '';

  const [accounts, setAccounts] = useState<AccountRow[]>([]);
  const [accountsErr, setAccountsErr] = useState('');
  const [accountsLoading, setAccountsLoading] = useState(true);

  const [invites, setInvites] = useState<InviteRow[]>([]);
  const [invitesErr, setInvitesErr] = useState('');
  const [invitesLoading, setInvitesLoading] = useState(true);

  const [settings, setSettings] = useState<OrgSettings | null>(null);
  const [settingsErr, setSettingsErr] = useState('');
  const [settingsMsg, setSettingsMsg] = useState<{ text: string; tone: string }>({ text: '', tone: '' });
  const [settingsBusy, setSettingsBusy] = useState(false);

  const [planDefault, setPlanDefault] = useState(false);
  const [subagent, setSubagent] = useState(false);
  const [tokenQuota, setTokenQuota] = useState('');
  const [costQuota, setCostQuota] = useState('');
  const [webhook, setWebhook] = useState('');

  const [newEmail, setNewEmail] = useState('');
  const [newName, setNewName] = useState('');
  const [newRole, setNewRole] = useState('member');
  const [newPassword, setNewPassword] = useState('');
  const [accountErr, setAccountErr] = useState('');
  const [accountBusy, setAccountBusy] = useState(false);
  const [secret, setSecret] = useState<{ email: string; password: string } | null>(null);

  const [inviteRole, setInviteRole] = useState('member');
  const [inviteTtl, setInviteTtl] = useState('72');
  const [inviteErr, setInviteErr] = useState('');
  const [inviteBusy, setInviteBusy] = useState(false);
  const [copied, setCopied] = useState('');

  const seq = useRef(0);
  const copyTimer = useRef(0);

  const loadAll = useCallback(
    async (id: string) => {
      const ticket = ++seq.current;
      setAccountsLoading(true);
      setInvitesLoading(true);
      setAccountsErr('');
      setInvitesErr('');
      setSettingsErr('');

      const [accountRes, inviteRes, settingsRes] = await Promise.allSettled([
        api.accounts(id),
        api.invites(id),
        api.orgSettings(id),
      ]);
      if (ticket !== seq.current) return;

      if (accountRes.status === 'fulfilled') setAccounts((accountRes.value || []).map(toAccount));
      else {
        setAccounts([]);
        setAccountsErr((accountRes.reason as Error).message);
      }
      if (inviteRes.status === 'fulfilled') setInvites((inviteRes.value || []).map(toInvite));
      else {
        setInvites([]);
        setInvitesErr((inviteRes.reason as Error).message);
      }
      if (settingsRes.status === 'fulfilled') {
        const data = settingsRes.value;
        setSettings(data);
        setPlanDefault(!!data.planModeDefault);
        setSubagent(!!data.subagentEnabled);
        setTokenQuota(data.monthlyTokenQuota > 0 ? String(data.monthlyTokenQuota) : '');
        setCostQuota(data.monthlyCostQuota > 0 ? String(data.monthlyCostQuota) : '');
        setWebhook(data.notifyWebhook || '');
      } else {
        setSettings(null);
        setSettingsErr((settingsRes.reason as Error).message);
      }
      setAccountsLoading(false);
      setInvitesLoading(false);
    },
    [],
  );

  useEffect(() => {
    if (!orgId) {
      setAccounts([]);
      setInvites([]);
      setSettings(null);
      setAccountsLoading(false);
      setInvitesLoading(false);
      return;
    }
    setSecret(null);
    setCopied('');
    void loadAll(orgId);
    return () => {
      seq.current += 1;
      window.clearTimeout(copyTimer.current);
    };
  }, [orgId, loadAll]);

  const flash = (code: string) => {
    setCopied(code);
    window.clearTimeout(copyTimer.current);
    copyTimer.current = window.setTimeout(() => setCopied(''), 1600);
  };

  const updateRole = async (row: AccountRow, role: string) => {
    if (!orgId) return;
    try {
      await api.updateAccount(row.userId, { role }, orgId);
      setAccounts((prev) => prev.map((item) => (item.userId === row.userId ? { ...item, role } : item)));
      toast('ok', `角色已改为 ${role}`);
    } catch (err) {
      toast('err', `修改角色失败：${(err as Error).message}`);
    }
  };

  const toggleStatus = async (row: AccountRow) => {
    if (!orgId) return;
    const next = row.status === 'disabled' ? 'active' : 'disabled';
    try {
      await api.updateAccount(row.userId, { status: next }, orgId);
      setAccounts((prev) => prev.map((item) => (item.userId === row.userId ? { ...item, status: next } : item)));
      toast('ok', next === 'disabled' ? '账号已禁用' : '账号已启用');
    } catch (err) {
      toast('err', `修改账号状态失败：${(err as Error).message}`);
    }
  };

  const createAccount = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!orgId || !isAdmin) return;
    setAccountErr('');
    const email = newEmail.trim();
    if (!EMAIL_RE.test(email)) {
      setAccountErr('邮箱格式不正确。');
      return;
    }
    setAccountBusy(true);
    try {
      const res = await api.createAccount({
        orgId,
        email,
        name: newName.trim(),
        role: newRole,
        ...(newPassword ? { password: newPassword } : {}),
      });
      const created = (res.account || {}) as Record<string, unknown>;
      const initialPassword = str(res.initialPassword);
      setNewEmail('');
      setNewName('');
      setNewPassword('');
      if (initialPassword) {
        setSecret({ email: str(created.email) || email, password: initialPassword });
      }
      toast('ok', `账号 ${email} 已创建`);
      await loadAll(orgId);
    } catch (err) {
      setAccountErr(`新增账号失败：${(err as Error).message}`);
    } finally {
      setAccountBusy(false);
    }
  };

  const createInvite = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!orgId || !isAdmin) return;
    setInviteErr('');
    const ttl = Number(inviteTtl);
    if (!Number.isInteger(ttl) || ttl < 1 || ttl > 720) {
      setInviteErr('有效期需在 1–720 小时之间。');
      return;
    }
    setInviteBusy(true);
    try {
      const res = await api.createInvite({ orgId, role: inviteRole, ttlHours: ttl });
      await loadAll(orgId);
      toast('ok', `邀请码已生成：${str(res.code)}`);
    } catch (err) {
      setInviteErr(`生成邀请码失败：${(err as Error).message}`);
    } finally {
      setInviteBusy(false);
    }
  };

  const saveSettings = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!orgId || !isAdmin || settingsBusy) return;
    const tokenValue = tokenQuota.trim() === '' ? 0 : Number(tokenQuota);
    const costValue = costQuota.trim() === '' ? 0 : Number(costQuota);
    const hook = webhook.trim();
    if (!Number.isInteger(tokenValue) || tokenValue < 0) {
      setSettingsMsg({ text: '月度 token 配额需为不小于 0 的整数。', tone: 'err' });
      return;
    }
    if (!Number.isFinite(costValue) || costValue < 0) {
      setSettingsMsg({ text: '月度费用配额需为不小于 0 的数字。', tone: 'err' });
      return;
    }
    if (hook && !/^https?:\/\//i.test(hook)) {
      setSettingsMsg({ text: '通知地址需以 http:// 或 https:// 开头。', tone: 'err' });
      return;
    }
    setSettingsBusy(true);
    setSettingsMsg({ text: '保存中…', tone: 'busy' });
    try {
      const saved = await api.saveOrgSettings({
        orgId,
        planModeDefault: planDefault,
        subagentEnabled: subagent,
        monthlyTokenQuota: tokenValue,
        monthlyCostQuota: costValue,
        notifyWebhook: hook,
      });
      setSettings(saved);
      setSettingsMsg({ text: '租户设置已保存。', tone: 'ok' });
      toast('ok', '租户设置已更新');
    } catch (err) {
      setSettingsMsg({ text: `保存失败：${(err as Error).message}`, tone: 'err' });
    } finally {
      setSettingsBusy(false);
    }
  };

  const me = account;

  return (
    <>
      <TenantManager />
      <div className="pane-sec">
        <SectionHead title="账号" note={`${accounts.length} 个`} />
        {accountsErr ? (
          <ErrorBox>
            账号载入失败：{accountsErr}
            <div>
              <button className="btn neutral sm" type="button" onClick={() => void loadAll(orgId)}>
                重试
              </button>
            </div>
          </ErrorBox>
        ) : accountsLoading ? (
          <Loading text="载入账号…" />
        ) : (
          <div className="table-wrap">
            {!accounts.length ? (
              <p className="empty-line" style={{ padding: 10 }}>
                还没有账号
              </p>
            ) : (
              <table className="adm-tab accounts">
                <colgroup>
                  <col style={{ width: '44%' }} />
                  <col style={{ width: '26%' }} />
                  <col style={{ width: '12%' }} />
                  <col style={{ width: '18%' }} />
                </colgroup>
                <thead>
                  <tr>
                    <th>账号 / 最近登录</th>
                    <th>角色</th>
                    <th>状态</th>
                    <th aria-label="操作" />
                  </tr>
                </thead>
                <tbody>
                  {accounts.map((row) => {
                    const isSelf = !!me && row.orgId === me.orgId && row.userId === me.userId;
                    const roles = row.role === 'platform_admin' ? ['platform_admin', 'org_admin', 'member'] : ['org_admin', 'member'];
                    const disabled = row.status === 'disabled';
                    return (
                      <tr key={`${row.orgId}/${row.userId}`}>
                        <td className="c-acct">
                          <div className="c-email" title={row.email}>
                            {row.email || '--'}
                          </div>
                          <div className="c-name">
                            {row.name || '--'}
                            {isSelf ? <span className="hint">（我）</span> : null}
                          </div>
                          <div className="c-last" title={stamp(row.lastLoginAt)}>
                            最近登录 {row.lastLoginAt ? relTime(row.lastLoginAt) : '从未'}
                          </div>
                        </td>
                        <td>
                          <div className="select">
                            <select
                              value={row.role}
                              aria-label={`修改 ${row.email || row.userId} 的角色`}
                              disabled={isSelf}
                              title={isSelf ? '不能修改自己的角色' : '修改角色'}
                              onChange={(event) => void updateRole(row, event.target.value)}
                            >
                              {roles.map((role) => (
                                <option key={role} value={role}>
                                  {role}
                                </option>
                              ))}
                            </select>
                            <IconChev />
                          </div>
                        </td>
                        <td>
                          <span className="status-pill" data-status={disabled ? 'disabled' : 'active'}>
                            {disabled ? '禁用' : '启用'}
                          </span>
                        </td>
                        <td className="c-act">
                          <button
                            className={cls('row-act', !disabled && 'danger')}
                            type="button"
                            disabled={isSelf}
                            title={isSelf ? '不能对自己执行' : disabled ? '启用账号' : '禁用账号'}
                            onClick={() => void toggleStatus(row)}
                          >
                            {disabled ? '启用' : '禁用'}
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        )}

        <form className="form admin-form" autoComplete="off" onSubmit={createAccount}>
          <SectionHead title="新增账号" />
          <div className="form-grid2">
            <Field label="邮箱 / EMAIL" htmlFor="newAcctEmail">
              <input
                className="inp mono"
                id="newAcctEmail"
                type="email"
                value={newEmail}
                spellCheck={false}
                placeholder="new@acme.local"
                onChange={(event) => setNewEmail(event.target.value)}
              />
            </Field>
            <Field label="姓名 / NAME" htmlFor="newAcctName">
              <input
                className="inp"
                id="newAcctName"
                value={newName}
                maxLength={80}
                placeholder="显示名，可留空"
                onChange={(event) => setNewName(event.target.value)}
              />
            </Field>
          </div>
          <div className="form-grid2">
            <Field label="角色 / ROLE" htmlFor="newAcctRole">
              <div className="select">
                <select id="newAcctRole" value={newRole} onChange={(event) => setNewRole(event.target.value)}>
                  <option value="member">member</option>
                  <option value="org_admin">org_admin</option>
                </select>
                <IconChev />
              </div>
            </Field>
            <Field label="初始口令 / PASSWORD（可空）" htmlFor="newAcctPassword">
              <input
                className="inp mono"
                id="newAcctPassword"
                type="password"
                value={newPassword}
                autoComplete="new-password"
                placeholder="留空由后端生成"
                title="留空时后端生成一次性初始口令"
                onChange={(event) => setNewPassword(event.target.value)}
              />
            </Field>
          </div>
          {accountErr ? (
            <p className="form-err" role="alert">
              {accountErr}
            </p>
          ) : null}
          <button className="btn neutral block" type="submit" disabled={accountBusy}>
            {accountBusy ? '创建中…' : '新增账号'}
          </button>
        </form>

        {secret ? (
          <div className="secret-inline">
            <span className="si-k">初始口令</span>
            <code title="口令只显示这一次，关闭后只能重置">{secret.password}</code>
            <button
              className={cls('copy-btn', copied === `secret:${secret.email}` && 'done')}
              type="button"
              onClick={() => {
                void copyText(secret.password).then((ok) => {
                  if (ok) flash(`secret:${secret.email}`);
                });
              }}
            >
              {copied === `secret:${secret.email}` ? '已复制' : '复制'}
            </button>
            <button className="btn ghost xs" type="button" title="关闭" onClick={() => setSecret(null)}>
              关闭
            </button>
            <span className="si-note">
              {secret.email} 的一次性初始口令。请通过安全渠道交给对方，并提醒首次登录后修改。
            </span>
          </div>
        ) : null}
      </div>

      <div className="pane-sec">
        <SectionHead title="邀请码" note={`${invites.length} 个`} />
        <form className="form admin-form" autoComplete="off" onSubmit={createInvite}>
          <div className="form-grid2">
            <Field label="角色 / ROLE" htmlFor="inviteRole">
              <div className="select">
                <select id="inviteRole" value={inviteRole} onChange={(event) => setInviteRole(event.target.value)}>
                  <option value="member">member</option>
                  <option value="org_admin">org_admin</option>
                </select>
                <IconChev />
              </div>
            </Field>
            <Field label="有效期 / HOURS" htmlFor="inviteTtl">
              <input
                className="inp mono"
                id="inviteTtl"
                type="number"
                min={1}
                max={720}
                step={1}
                value={inviteTtl}
                inputMode="numeric"
                title="邀请码有效期，1–720 小时"
                onChange={(event) => setInviteTtl(event.target.value)}
              />
            </Field>
          </div>
          {inviteErr ? (
            <p className="form-err" role="alert">
              {inviteErr}
            </p>
          ) : null}
          <button className="btn neutral block" type="submit" disabled={inviteBusy}>
            {inviteBusy ? '生成中…' : '生成邀请码'}
          </button>
        </form>

        {invitesErr ? (
          <ErrorBox>
            邀请码载入失败：{invitesErr}
            <div>
              <button className="btn neutral sm" type="button" onClick={() => void loadAll(orgId)}>
                重试
              </button>
            </div>
          </ErrorBox>
        ) : invitesLoading ? (
          <Loading text="载入邀请码…" />
        ) : !invites.length ? (
          <Empty>还没有邀请码</Empty>
        ) : (
          <div>
            {invites.map((invite) => {
              const expired = invite.expiresAt ? new Date(invite.expiresAt).getTime() < Date.now() : false;
              const stateText = invite.usedAt
                ? `已使用${invite.usedBy ? ` · ${invite.usedBy}` : ''}`
                : expired
                  ? '已过期'
                  : '可用';
              return (
                <div key={invite.code} className="invite-row">
                  <span className="invite-code">{invite.code}</span>
                  <span className="invite-meta">
                    <span>{invite.role || 'member'}</span>
                    <span>{stateText}</span>
                    <span title={stamp(invite.expiresAt)}>到期 {stamp(invite.expiresAt)}</span>
                  </span>
                  <button
                    className={cls('copy-btn', copied === invite.code && 'done')}
                    type="button"
                    onClick={() => {
                      void copyText(invite.code).then((ok) => {
                        if (ok) flash(invite.code);
                      });
                    }}
                  >
                    {copied === invite.code ? '已复制' : '复制'}
                  </button>
                </div>
              );
            })}
          </div>
        )}
      </div>

      <div className="pane-sec">
        <SectionHead title="租户设置" note={orgId ? `${orgId} · 即时生效` : '--'} />
        {settingsErr ? (
          <ErrorBox>
            租户设置载入失败：{settingsErr}
            <div>
              <button className="btn neutral sm" type="button" onClick={() => void loadAll(orgId)}>
                重试
              </button>
            </div>
          </ErrorBox>
        ) : !settings ? (
          <Loading text="载入租户设置…" />
        ) : (
          <form className="form" autoComplete="off" onSubmit={saveSettings}>
            <Switch
              checked={planDefault}
              onChange={setPlanDefault}
              label="计划模式默认开启"
              title="新会话默认进入「先计划、后执行」，只读产出计划"
            />
            <Switch
              checked={subagent}
              onChange={setSubagent}
              label="允许子 Agent"
              title="打开后由主 Agent 委派 researcher / writer / reviewer"
            />

            <div className="form-grid2">
              <Field label="月度 TOKEN 配额" htmlFor="orgQuotaToken">
                <input
                  className="inp mono"
                  id="orgQuotaToken"
                  type="number"
                  min={0}
                  step={1}
                  value={tokenQuota}
                  inputMode="numeric"
                  placeholder="0 = 不限"
                  title="每月允许的 token 总量；0 或留空表示不限"
                  onChange={(event) => setTokenQuota(event.target.value)}
                />
              </Field>
              <Field label="月度费用配额 / 元" htmlFor="orgQuotaCost">
                <input
                  className="inp mono"
                  id="orgQuotaCost"
                  type="number"
                  min={0}
                  step={0.01}
                  value={costQuota}
                  inputMode="decimal"
                  placeholder="0 = 不限"
                  title="每月允许的费用（元）；0 或留空表示不限"
                  onChange={(event) => setCostQuota(event.target.value)}
                />
              </Field>
            </div>

            <Field label="通知 WEBHOOK" htmlFor="orgNotifyWebhook">
              <input
                className="inp mono"
                id="orgNotifyWebhook"
                value={webhook}
                spellCheck={false}
                inputMode="url"
                placeholder="https://…，留空用平台默认"
                title="配额预警与用尽通知的 webhook 地址；留空表示使用平台默认"
                onChange={(event) => setWebhook(event.target.value)}
              />
            </Field>

            {settingsMsg.text ? (
              <p className={cls('form-msg', settingsMsg.tone)} role="status">
                {settingsMsg.text}
              </p>
            ) : null}
            <button className="btn primary block" type="submit" disabled={settingsBusy}>
              {settingsBusy ? '保存中…' : '保存租户设置'}
            </button>
          </form>
        )}
      </div>
    </>
  );
}