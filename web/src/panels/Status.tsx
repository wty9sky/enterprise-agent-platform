// 运行面板：用量与配额（四卡 / 双额度条 / 30 天柱状图 / 最近调用）、指标、团队规格
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../api';
import { useApp } from '../state';
import type { ModelProvider, OrgSettings, UsageSummary } from '../types';
import { ErrorBox, Field, Loading, SectionHead } from '../ui';
import { cls, fmtMoney, fmtNum } from '../util';

function pad2(value: number): string {
  return value < 10 ? `0${value}` : String(value);
}

function shortK(value: number | null | undefined): string {
  const n = Number(value) || 0;
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(0)}k`;
  return String(Math.round(n));
}

function quotaPercent(used: number, limit: number): number | null {
  if (!(Number(limit) > 0)) return null;
  return Math.max(0, (Math.max(0, Number(used) || 0) / Number(limit)) * 100);
}

function quotaTone(percent: number | null): string {
  if (percent === null) return '';
  if (percent >= 100) return 'danger';
  if (percent >= 80) return 'warn';
  return '';
}

// 后端只返回有调用的日期，这里补齐成连续 30 天，缺口按 0 画
function dailySeries(data: UsageSummary | null): Array<{ day: string; tokens: number; cost: number }> {
  const byDay = new Map<string, { tokens: number; cost: number }>();
  (data?.daily || []).forEach((row) => {
    byDay.set(String(row.day), {
      tokens: (Number(row.inputTokens) || 0) + (Number(row.outputTokens) || 0),
      cost: Number(row.cost) || 0,
    });
  });
  const out: Array<{ day: string; tokens: number; cost: number }> = [];
  const now = new Date();
  for (let i = 29; i >= 0; i -= 1) {
    const date = new Date(now.getFullYear(), now.getMonth(), now.getDate() - i);
    const key = `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}`;
    const hit = byDay.get(key);
    out.push({ day: key, tokens: hit?.tokens || 0, cost: hit?.cost || 0 });
  }
  return out;
}

function shortTime(iso: string): string {
  if (!iso) return '--';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString('zh-CN', { hour12: false, month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
}

function stamp(iso: string | null | undefined): string {
  if (!iso) return '--';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString('zh-CN', { hour12: false });
}

export default function StatusPanel() {
  const { org, user, health, isAdmin, toast } = useApp();
  const orgId = org?.orgId || '';
  const userId = user?.userId || '';

  const [usage, setUsage] = useState<UsageSummary | null>(null);
  const [usageLoading, setUsageLoading] = useState(true);
  const [usageErr, setUsageErr] = useState('');

  const [metrics, setMetrics] = useState<Record<string, unknown> | null>(null);
  const [metricsErr, setMetricsErr] = useState('');

  const [specs, setSpecs] = useState<Array<{ name: string; description: string; roles: string[] }>>([]);
  const [specsErr, setSpecsErr] = useState('');

  const [settings, setSettings] = useState<OrgSettings | null>(null);

  const [tokenQuota, setTokenQuota] = useState('');
  const [costQuota, setCostQuota] = useState('');
  const [quotaMsg, setQuotaMsg] = useState<{ text: string; tone: string }>({ text: '', tone: '' });
  const [quotaBusy, setQuotaBusy] = useState(false);

  const [providers, setProviders] = useState<ModelProvider[]>([]);
  const [providerData, setProviderData] = useState<Record<string, unknown>>({});
  const [providerMsg, setProviderMsg] = useState<{ tone: string; text: string } | null>(null);
  const [providerBusy, setProviderBusy] = useState('');

  const [webhook, setWebhook] = useState('');
  const [notifyMsg, setNotifyMsg] = useState<{ text: string; tone: string }>({ text: '', tone: '' });
  const [notifyBusy, setNotifyBusy] = useState(false);

  const usageSeq = useRef(0);
  const metricsSeq = useRef(0);
  const specsSeq = useRef(0);

  const loadUsage = useCallback(async (id: string) => {
    const ticket = ++usageSeq.current;
    setUsageLoading(true);
    setUsageErr('');
    try {
      const data = await api.usage(id, 30);
      if (ticket !== usageSeq.current) return;
      setUsage(data);
    } catch (err) {
      if (ticket !== usageSeq.current) return;
      setUsage(null);
      setUsageErr((err as Error).message);
    } finally {
      if (ticket === usageSeq.current) setUsageLoading(false);
    }
  }, []);

  const loadMetrics = useCallback(async (id: string) => {
    const ticket = ++metricsSeq.current;
    setMetricsErr('');
    try {
      const data = await api.metrics(id);
      if (ticket !== metricsSeq.current) return;
      setMetrics(data);
    } catch (err) {
      if (ticket !== metricsSeq.current) return;
      setMetrics(null);
      setMetricsErr((err as Error).message);
    }
  }, []);

  const loadSpecs = useCallback(async (id: string, actorId: string) => {
    const ticket = ++specsSeq.current;
    setSpecsErr('');
    try {
      const data = await api.teamSpecs(id, actorId);
      if (ticket !== specsSeq.current) return;
      setSpecs(data.map((item) => ({ name: item.name, description: item.description, roles: item.roles || [] })));
    } catch (err) {
      if (ticket !== specsSeq.current) return;
      setSpecs([]);
      setSpecsErr((err as Error).message);
    }
  }, []);

  const loadSettings = useCallback(async (id: string) => {
    try {
      const data = await api.orgSettings(id);
      setSettings(data);
      setTokenQuota(data.monthlyTokenQuota > 0 ? String(data.monthlyTokenQuota) : '');
      setCostQuota(data.monthlyCostQuota > 0 ? String(data.monthlyCostQuota) : '');
      setWebhook(data.notifyWebhook || '');
    } catch {
      /* 读不到设置时保留上次值，表单会给出保存错误 */
      setSettings(null);
    }
  }, []);

  useEffect(() => {
    if (!orgId) {
      setUsage(null);
      setMetrics(null);
      setUsageLoading(false);
      return;
    }
    void loadUsage(orgId);
    void loadMetrics(orgId);
    void loadSettings(orgId);
    api.modelProviders().then((rows) => setProviders(Array.isArray(rows) ? rows : [])).catch(() => setProviders([]));
    return () => {
      usageSeq.current += 1;
      metricsSeq.current += 1;
    };
  }, [orgId, loadUsage, loadMetrics, loadSettings]);

  useEffect(() => {
    if (!orgId || !userId) {
      setSpecs([]);
      return;
    }
    void loadSpecs(orgId, userId);
    return () => {
      specsSeq.current += 1;
    };
  }, [orgId, userId, loadSpecs]);

  const saveQuota = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!orgId || !isAdmin || quotaBusy) return;
    const rawToken = tokenQuota.trim();
    const rawCost = costQuota.trim();
    const tokenValue = rawToken === '' ? 0 : Number(rawToken);
    const costValue = rawCost === '' ? 0 : Number(rawCost);
    if (!Number.isInteger(tokenValue) || tokenValue < 0) {
      setQuotaMsg({ text: '月度 token 配额需为不小于 0 的整数。', tone: 'err' });
      return;
    }
    if (!Number.isFinite(costValue) || costValue < 0) {
      setQuotaMsg({ text: '月度费用配额需为不小于 0 的数字。', tone: 'err' });
      return;
    }
    setQuotaBusy(true);
    setQuotaMsg({ text: '保存中…', tone: 'busy' });
    try {
      const saved = await api.saveOrgSettings({
        orgId,
        monthlyTokenQuota: tokenValue,
        monthlyCostQuota: costValue,
      });
      setSettings(saved);
      await loadUsage(orgId);
      setQuotaMsg({ text: '配额已保存。', tone: 'ok' });
      toast('ok', '配额已更新');
    } catch (err) {
      setQuotaMsg({ text: `保存失败：${(err as Error).message}`, tone: 'err' });
      toast('err', `配额保存失败：${(err as Error).message}`);
    } finally {
      setQuotaBusy(false);
    }
  };

  const saveNotify = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!orgId || !isAdmin || notifyBusy) return;
    const value = webhook.trim();
    if (value && !/^https?:\/\//i.test(value)) {
      setNotifyMsg({ text: '通知地址需以 http:// 或 https:// 开头。', tone: 'err' });
      return;
    }
    setNotifyBusy(true);
    setNotifyMsg({ text: '保存中…', tone: 'busy' });
    try {
      const saved = await api.saveOrgSettings({ orgId, notifyWebhook: value });
      setSettings(saved);
      setNotifyMsg({ text: value ? '通知地址已保存。' : '已清空，将使用平台默认通知。', tone: 'ok' });
      toast('ok', value ? '通知地址已保存' : '已恢复平台默认通知');
    } catch (err) {
      setNotifyMsg({ text: `保存失败：${(err as Error).message}`, tone: 'err' });
      toast('err', `通知保存失败：${(err as Error).message}`);
    } finally {
      setNotifyBusy(false);
    }
  };

  const syncProviderUsage = async (provider: ModelProvider) => {
    setProviderBusy(provider.id);
    setProviderMsg(null);
    try {
      const result = await api.providerUsage({ provider: provider.id, usageApi: provider.usageApi || undefined });
      if (result.error) {
        setProviderMsg({ tone: 'err', text: result.error });
      } else {
        setProviderData((current) => ({ ...current, [provider.id]: result.data }));
        setProviderMsg({ tone: 'ok', text: `已同步 ${provider.label} 的用量数据。` });
      }
    } catch (err) {
      setProviderMsg({ tone: 'err', text: `同步失败：${(err as Error).message}` });
    } finally {
      setProviderBusy('');
    }
  };

  // ---- 用量派生值 ----
  const month = usage?.month;
  const quota = usage?.quota;
  const inputTokens = Number(month?.inputTokens) || 0;
  const outputTokens = Number(month?.outputTokens) || 0;
  const totalTokens = inputTokens + outputTokens;
  const requests = Number(month?.requests) || 0;
  const cost = Number(month?.cost) || 0;
  const usedTokens = quota?.usedTokens ?? totalTokens;
  const usedCost = quota?.usedCost ?? cost;
  const tokenLimit = Number(quota?.monthlyTokenQuota) || 0;
  const costLimit = Number(quota?.monthlyCostQuota) || 0;
  const tokenPct = quotaPercent(usedTokens, tokenLimit);
  const costPct = quotaPercent(usedCost, costLimit);
  const rates = [tokenPct, costPct].filter((item): item is number => item !== null);
  const maxPct = rates.length ? Math.max(...rates) : null;
  const days = dailySeries(usage);
  const peak = days.reduce((max, item) => Math.max(max, item.tokens), 0);
  const seriesTotal = days.reduce((sum, item) => sum + item.tokens, 0);
  const recent = (usage?.recent || []).slice(0, 20);

  // ---- 指标派生值 ----
  const auditBox = (metrics?.audit || {}) as Record<string, unknown>;
  const eventMap = (auditBox.events || {}) as Record<string, unknown>;
  const eventTotal = Object.values(eventMap).reduce<number>((sum, value) => sum + (Number(value) || 0), 0);
  const pending = Number(metrics?.pendingApprovals) || 0;
  const kpis = [
    { k: 'SESSIONS', sub: orgId || '--', value: fmtNum(Number(metrics?.sessions) || 0), tone: '' },
    { k: 'PENDING', sub: pending > 0 ? '需要人工处置' : '无挂起', value: fmtNum(pending), tone: pending > 0 ? 'warn' : '' },
    { k: 'SKILLS', sub: '技能库', value: fmtNum(Number(metrics?.skills) || 0), tone: '' },
    { k: 'AUDIT', sub: '事件累计', value: fmtNum(eventTotal), tone: '' },
  ];
  const backendEntries = Object.entries(health?.backends || {});

  return (
    <>
      <div className="pane-sec">
        <SectionHead title="用量与配额" note={month?.month ? `${month.month} · 本月至今` : '--'} />
        {usageErr ? (
          <ErrorBox>
            用量载入失败：{usageErr}
            <div>
              <button className="btn neutral sm" type="button" onClick={() => void loadUsage(orgId)}>
                重试
              </button>
            </div>
          </ErrorBox>
        ) : usageLoading && !usage ? (
          <Loading text="载入用量…" />
        ) : (
          <>
            <div className="kpi-grid usage-kpis">
              <div className="kpi">
                <div className="kpi-k">本月请求数</div>
                <div className="kpi-v">{fmtNum(requests)}</div>
                <div className="kpi-sub">{month?.month || '--'}</div>
              </div>
              <div className="kpi">
                <div className="kpi-k">本月 TOKEN</div>
                <div className="kpi-v">{fmtNum(totalTokens)}</div>
                <div className="kpi-sub" title={`输入 ${fmtNum(inputTokens)} / 输出 ${fmtNum(outputTokens)}`}>
                  入 {shortK(inputTokens)} · 出 {shortK(outputTokens)}
                </div>
              </div>
              <div className="kpi" title="按各模型的输入/输出单价累计">
                <div className="kpi-k">本月费用</div>
                <div className="kpi-v">{fmtMoney(cost)}</div>
                <div className="kpi-sub">{month?.byModel?.length ? `${month.byModel.length} 个模型` : '--'}</div>
              </div>
              <div className="kpi kpi-quota" data-tone={quotaTone(maxPct)}>
                <div className="kpi-k">配额使用率</div>
                <div className="kpi-v">{maxPct === null ? '不限' : `${Math.min(999, Math.round(maxPct))}%`}</div>
                {tokenPct !== null || costPct !== null ? (
                  <div className="quota-rows">
                    {tokenPct !== null ? (
                      <div
                        className="quota-row"
                        data-tone={quotaTone(tokenPct)}
                        title={`TOKEN 已用 ${fmtNum(usedTokens)} / ${fmtNum(tokenLimit)}`}
                      >
                        <span className="quota-lab">TOKEN</span>
                        <span className="quota-track">
                          <i className="quota-fill" style={{ width: `${Math.min(100, tokenPct).toFixed(1)}%` }} />
                        </span>
                        <span className="quota-pct">{Math.round(tokenPct)}%</span>
                      </div>
                    ) : null}
                    {costPct !== null ? (
                      <div
                        className="quota-row"
                        data-tone={quotaTone(costPct)}
                        title={`费用 已用 ${fmtMoney(usedCost)} / ${fmtMoney(costLimit)}`}
                      >
                        <span className="quota-lab">COST</span>
                        <span className="quota-track">
                          <i className="quota-fill" style={{ width: `${Math.min(100, costPct).toFixed(1)}%` }} />
                        </span>
                        <span className="quota-pct">{Math.round(costPct)}%</span>
                      </div>
                    ) : null}
                  </div>
                ) : null}
                {quota?.exceeded ? (
                  <div className="kpi-sub quota-alert">{quota.exceeded === 'token' ? 'TOKEN 已超限' : '费用已超限'}</div>
                ) : null}
              </div>
            </div>

            <div className="provider-usage-head">
              <span className="lab">供应商用量 / PROVIDERS</span>
              <span className="mono">{month?.byProvider?.length || 0} 个供应商</span>
            </div>
            <div className="table-wrap provider-usage">
              {month?.byProvider?.length ? (
                <table className="adm-tab compact">
                  <colgroup>
                    <col style={{ width: '30%' }} />
                    <col style={{ width: '17%' }} />
                    <col style={{ width: '20%' }} />
                    <col style={{ width: '16%' }} />
                    <col style={{ width: '17%' }} />
                  </colgroup>
                  <thead>
                    <tr>
                      <th>供应商</th>
                      <th style={{ textAlign: 'right' }}>请求</th>
                      <th style={{ textAlign: 'right' }}>TOKEN</th>
                      <th style={{ textAlign: 'right' }}>费用</th>
                      <th>API 数据</th>
                    </tr>
                  </thead>
                  <tbody>
                    {month.byProvider.map((row) => {
                      const provider = providers.find((item) => item.id === row.provider);
                      return (
                        <tr key={row.provider}>
                          <td>{provider?.label || row.provider}</td>
                          <td className="c-num">{fmtNum(row.requests)}</td>
                          <td className="c-num">{fmtNum(row.inputTokens + row.outputTokens)}</td>
                          <td className="c-num">{fmtMoney(row.cost)}</td>
                          <td>
                            {provider?.usageApi ? (
                              <button className="btn ghost xs" type="button" disabled={!!providerBusy} onClick={() => void syncProviderUsage(provider)}>
                                {providerBusy === provider.id ? '同步中…' : '同步'}
                              </button>
                            ) : <span className="c-dim">未配置</span>}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              ) : (
                <p className="empty-line" style={{ padding: '9px 10px' }}>暂无按供应商统计的用量</p>
              )}
            </div>
            {!providers.some((item) => item.usageApi) ? (
              <p className="hint">供应商用量 API 可通过环境变量 &lt;PROVIDER_ID&gt;_USAGE_API 配置，例如 TENCENT_TOKEN_PLAN_USAGE_API。</p>
            ) : null}
            {providerMsg ? <p className={`form-msg ${providerMsg.tone}`} role="status">{providerMsg.text}</p> : null}
            {Object.entries(providerData).map(([id, data]) => (
              <pre className="job-jd-preview" key={id}>{JSON.stringify(data, null, 2)}</pre>
            ))}

            <div className="usage-chart-head">
              <span className="lab">近 30 天 / TOKEN</span>
              <span className="mono">近 30 天 {fmtNum(seriesTotal)} token</span>
            </div>
            <div className="usage-chart" role="img" aria-label="近 30 天每日 token 用量柱状图">
              {days.map((item) => {
                const height = peak > 0 && item.tokens > 0 ? Math.max(3, (item.tokens / peak) * 100) : 0;
                return (
                  <div key={item.day} className="uc-col" title={`${item.day} · ${fmtNum(item.tokens)} token · ${fmtMoney(item.cost)}`}>
                    <div
                      className={cls('uc-bar', item.tokens === 0 && 'is-zero')}
                      style={{ height: item.tokens > 0 ? `${height.toFixed(1)}%` : '2%' }}
                    />
                  </div>
                );
              })}
              {seriesTotal === 0 ? <div className="uc-empty">近 30 天暂无调用</div> : null}
            </div>
            <div className="usage-chart-foot mono">
              <span>{days[0]?.day || '--'}</span>
              <span>{days[days.length - 1]?.day || '--'}</span>
            </div>

            <div className="usage-recent-head">
              <span className="lab">最近调用 / RECENT</span>
              <span className="mono">{recent.length} 条</span>
            </div>
            <div className="table-wrap usage-recent">
              {!recent.length ? (
                <p className="empty-line" style={{ padding: '9px 10px' }}>
                  最近没有调用记录
                </p>
              ) : (
                <table className="adm-tab compact">
                  <colgroup>
                    <col style={{ width: '21%' }} />
                    <col style={{ width: '12%' }} />
                    <col style={{ width: '16%' }} />
                    <col style={{ width: '22%' }} />
                    <col style={{ width: '14%' }} />
                    <col style={{ width: '15%' }} />
                  </colgroup>
                  <thead>
                    <tr>
                      <th>时间</th>
                      <th>用户</th>
                      <th>会话</th>
                      <th>模型</th>
                      <th style={{ textAlign: 'right' }}>TOKEN</th>
                      <th style={{ textAlign: 'right' }}>费用</th>
                    </tr>
                  </thead>
                  <tbody>
                    {recent.map((row) => {
                      const rowTokens = (Number(row.inputTokens) || 0) + (Number(row.outputTokens) || 0);
                      return (
                        <tr key={row.id}>
                          <td className="c-dim" title={stamp(row.ts)}>
                            {shortTime(row.ts)}
                          </td>
                          <td title={row.userId || ''}>{row.userId || '--'}</td>
                          <td className="c-dim" title={row.sessionId || ''}>
                            {row.sessionId || '--'}
                          </td>
                          <td title={row.modelName || ''}>{row.modelName || '--'}</td>
                          <td className="c-num" title={`输入 ${fmtNum(row.inputTokens)} / 输出 ${fmtNum(row.outputTokens)}`}>
                            {fmtNum(rowTokens)}
                          </td>
                          <td className="c-num">{fmtMoney(row.cost)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </div>

            <form className="form usage-form" autoComplete="off" onSubmit={saveQuota}>
              <SectionHead
                title="配额"
                note={
                  (settings ? settings.monthlyTokenQuota > 0 || settings.monthlyCostQuota > 0 : tokenLimit > 0 || costLimit > 0)
                    ? '已限额'
                    : '不限'
                }
              />
              <div className="form-grid2">
                <Field label="月度 TOKEN 配额" htmlFor="quotaToken">
                  <input
                    className="inp mono"
                    id="quotaToken"
                    type="number"
                    min={0}
                    step={1}
                    value={tokenQuota}
                    disabled={!isAdmin}
                    placeholder="0 = 不限"
                    inputMode="numeric"
                    title="每月允许的 token 总量；0 或留空表示不限"
                    onChange={(event) => setTokenQuota(event.target.value)}
                  />
                </Field>
                <Field label="月度费用配额 / 元" htmlFor="quotaCost">
                  <input
                    className="inp mono"
                    id="quotaCost"
                    type="number"
                    min={0}
                    step={0.01}
                    value={costQuota}
                    disabled={!isAdmin}
                    placeholder="0 = 不限"
                    inputMode="decimal"
                    title="每月允许的费用（元）；0 或留空表示不限"
                    onChange={(event) => setCostQuota(event.target.value)}
                  />
                </Field>
              </div>
              {quotaMsg.text ? (
                <p className={cls('form-msg', quotaMsg.tone)} role="status">
                  {quotaMsg.text}
                </p>
              ) : null}
              <button className="btn neutral block" type="submit" disabled={quotaBusy || !isAdmin}>
                {quotaBusy ? '保存中…' : '保存配额'}
              </button>
            </form>

            <form className="form usage-form" autoComplete="off" onSubmit={saveNotify}>
              <SectionHead title="通知" />
              <Field label="WEBHOOK" htmlFor="notifyWebhook">
                <input
                  className="inp mono"
                  id="notifyWebhook"
                  value={webhook}
                  spellCheck={false}
                  disabled={!isAdmin}
                  placeholder="https://…，留空用平台默认"
                  inputMode="url"
                  title="配额预警与用尽通知的 webhook 地址；留空表示使用平台默认"
                  onChange={(event) => setWebhook(event.target.value)}
                />
              </Field>
              {notifyMsg.text ? (
                <p className={cls('form-msg', notifyMsg.tone)} role="status">
                  {notifyMsg.text}
                </p>
              ) : null}
              <button className="btn neutral block" type="submit" disabled={notifyBusy || !isAdmin}>
                {notifyBusy ? '保存中…' : '保存通知'}
              </button>
            </form>
          </>
        )}
      </div>

      <div className="pane-sec">
        <SectionHead title="指标" note={orgId ? `${orgId} · 实时` : '--'} />
        {metricsErr ? (
          <ErrorBox>
            指标载入失败：{metricsErr}
            <div>
              <button className="btn neutral sm" type="button" onClick={() => void loadMetrics(orgId)}>
                重试
              </button>
            </div>
          </ErrorBox>
        ) : !metrics ? (
          <Loading text="载入指标…" />
        ) : (
          <>
            <div className="kpi-grid">
              {kpis.map((item) => (
                <div key={item.k} className="kpi" data-tone={item.tone}>
                  <div className="kpi-k">{item.k}</div>
                  <div className="kpi-v">{item.value}</div>
                  {item.sub ? <div className="kpi-sub">{item.sub}</div> : null}
                </div>
              ))}
            </div>
            <div className="backend-chips metric-chips">
              <span className="backend-chip" title="当前租户的权限模式">
                <b>PERM</b> {String(metrics.mode || org?.mode || '--')}
              </span>
              {backendEntries.map(([key, value]) => (
                <span key={key} className="backend-chip" title={`${key}：${value}`}>
                  <b>{key}</b> {value}
                </span>
              ))}
            </div>
          </>
        )}
      </div>

      <div className="pane-sec">
        <SectionHead title="团队规格" note={`${specs.length} 个`} />
        {specsErr ? (
          <ErrorBox>
            团队规格载入失败：{specsErr}
            <div>
              <button className="btn neutral sm" type="button" onClick={() => void loadSpecs(orgId, userId)}>
                重试
              </button>
            </div>
          </ErrorBox>
        ) : !specs.length ? (
          <p className="empty-line">没有可用的团队规格</p>
        ) : (
          specs.map((spec) => (
            <div key={spec.name} className="tm-spec">
              <div className="tm-spec-head">
                <span className="tm-spec-name" title={spec.name}>
                  {spec.name}
                </span>
                <span className="mono" style={{ marginLeft: 'auto', fontSize: 9, color: 'var(--ink-4)' }}>
                  {spec.roles.length} 角色
                </span>
              </div>
              {spec.description ? (
                <div className="tm-spec-desc" title={spec.description}>
                  {spec.description}
                </div>
              ) : null}
              <div className="tm-spec-roles" title={`角色顺序：${spec.roles.join(' → ')}`}>
                {spec.roles.map((role, index) => (
                  <React.Fragment key={`${spec.name}-${role}`}>
                    {index > 0 ? <span className="arrow">→</span> : null}
                    <span className="mono">{role}</span>
                  </React.Fragment>
                ))}
              </div>
            </div>
          ))
        )}
      </div>
    </>
  );
}