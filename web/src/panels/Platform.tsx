// 平台面板：总览、组织与组织设置、向量模型、知识库（仅平台管理员可见）
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../api';
import { useApp } from '../state';
import { useNav } from '../navigation';
import type { OrgSettings } from '../types';
import { ErrorBox, Field, Loading, SectionHead } from '../ui';
import { cls, fmtNum, truncate } from '../util';

const MODES = ['EXPLORE', 'ASK', 'ACCEPT_EDITS', 'DONT_ASK'];
const MODE_LABEL: Record<string, string> = {
  EXPLORE: '只读探索',
  ASK: '每次询问',
  ACCEPT_EDITS: '修改免确认',
  DONT_ASK: '自动执行',
};
const SKILL_BACKENDS = ['postgres', 'git', 'configmap'];
const EMBED_PROVIDERS = [
  { id: 'openai_compatible', label: 'OpenAI 兼容' },
  { id: 'openai', label: 'OpenAI' },
  { id: 'deepseek', label: 'DeepSeek' },
];
const ASSIGN_HIDDEN_ORG = 'platform';

interface Overview {
  authEnabled?: boolean;
  model?: {
    configured?: boolean;
    total?: number;
    provider?: string | null;
    name?: string | null;
    model?: string | null;
  };
  orgs?: number;
  accounts?: number;
  admins?: number;
  disabledAccounts?: number;
  backends?: Record<string, string | null | undefined>;
  planModeDefault?: boolean;
}

interface OrgRow {
  orgId: string;
  name?: string;
  slug?: string;
  status?: string;
  mode?: string;
  users?: Array<{ userId: string }>;
  settings?: OrgSettings;
}

interface EmbeddingRow {
  id: string;
  name?: string;
  provider?: string;
  model?: string;
  baseUrl?: string;
  dim?: number;
  enabled?: boolean;
  isDefault?: boolean;
  hasApiKey?: boolean;
  apiKeyMasked?: string;
}

interface KnowledgeStats {
  orgId?: string;
  chunks?: number;
  documents?: number;
  embeddingModels?: EmbeddingRow[];
  configured?: boolean;
  backend?: string;
}

interface KnowledgeHit {
  source?: string;
  docId?: string;
  chunkNo?: number | null;
  content?: string;
  score?: number;
}

interface KnowledgeSearch {
  hits: KnowledgeHit[];
  degraded?: boolean;
  mode?: string;
}

interface SettingsDraft {
  planModeDefault: boolean;
  subagentEnabled: boolean;
  skillBackend: string;
  modelId: string;
  monthlyTokenQuota: string;
  monthlyCostQuota: string;
  notifyWebhook: string;
}

interface EmbeddingDraft {
  name: string;
  provider: string;
  model: string;
  baseUrl: string;
  dim: string;
  apiKey: string;
  isDefault: boolean;
}

function providerLabel(provider?: string | null): string {
  return EMBED_PROVIDERS.find((item) => item.id === provider)?.label || provider || '--';
}

function draftFrom(settings: OrgSettings): SettingsDraft {
  return {
    planModeDefault: !!settings.planModeDefault,
    subagentEnabled: !!settings.subagentEnabled,
    skillBackend: settings.skillBackend || 'postgres',
    modelId: settings.modelId || '',
    monthlyTokenQuota: String(settings.monthlyTokenQuota ?? 0),
    monthlyCostQuota: String(settings.monthlyCostQuota ?? 0),
    notifyWebhook: settings.notifyWebhook || '',
  };
}

const EMPTY_EMBEDDING: EmbeddingDraft = {
  name: '',
  provider: 'openai_compatible',
  model: '',
  baseUrl: '',
  dim: '1024',
  apiKey: '',
  isDefault: false,
};

// 下拉箭头：沿用 .select 容器里的 .chev 样式
function SelectChev() {
  return (
    <svg viewBox="0 0 12 12" className="chev" aria-hidden="true">
      <path d="m2.5 4.5 3.5 3.5 3.5-3.5" />
    </svg>
  );
}

export default function PlatformPanel() {
  const { org, tenants, refreshTenants, toast } = useApp();
  const { navigate } = useNav();
  const currentOrgId = org?.orgId || '';

  // 总览
  const [overview, setOverview] = useState<Overview | null>(null);
  const [overviewLoading, setOverviewLoading] = useState(true);
  const [overviewError, setOverviewError] = useState('');

  // 组织
  const [orgs, setOrgs] = useState<OrgRow[]>([]);
  const [orgsLoading, setOrgsLoading] = useState(true);
  const [orgsError, setOrgsError] = useState('');
  const [busyOrg, setBusyOrg] = useState('');
  const [newOrgId, setNewOrgId] = useState('');
  const [newOrgName, setNewOrgName] = useState('');
  const [newOrgMode, setNewOrgMode] = useState('EXPLORE');
  const [newOrgAdmin, setNewOrgAdmin] = useState('');
  const [orgFormErr, setOrgFormErr] = useState('');
  const [creatingOrg, setCreatingOrg] = useState(false);
  const [secret, setSecret] = useState<{ title: string; note: string; code: string } | null>(null);

  // 组织设置（默认落到第一个业务组织）
  const [settingsOrg, setSettingsOrg] = useState('');
  const [settings, setSettings] = useState<OrgSettings | null>(null);
  const [settingsDraft, setSettingsDraft] = useState<SettingsDraft | null>(null);
  const [settingsLoading, setSettingsLoading] = useState(false);
  const [settingsError, setSettingsError] = useState('');
  const [settingsSaving, setSettingsSaving] = useState(false);
  const [settingsMsg, setSettingsMsg] = useState<{ tone: string; text: string } | null>(null);
  const [orgCatalog, setOrgCatalog] = useState<Array<{ id: string; name: string }>>([]);
  const [orgCatalogError, setOrgCatalogError] = useState('');

  // 向量模型
  const [embeddings, setEmbeddings] = useState<EmbeddingRow[]>([]);
  const [embedLoading, setEmbedLoading] = useState(true);
  const [embedError, setEmbedError] = useState('');
  const [embedFormOpen, setEmbedFormOpen] = useState(false);
  const [embedDraft, setEmbedDraft] = useState<EmbeddingDraft>(EMPTY_EMBEDDING);
  const [embedErr, setEmbedErr] = useState('');
  const [embedSaving, setEmbedSaving] = useState(false);
  const [embedArmed, setEmbedArmed] = useState('');
  const embedArmTimer = useRef(0);

  // 知识库
  const [knowledge, setKnowledge] = useState<KnowledgeStats | null>(null);
  const [knowLoading, setKnowLoading] = useState(true);
  const [knowError, setKnowError] = useState('');
  const [reindexing, setReindexing] = useState(false);
  const [reindexMsg, setReindexMsg] = useState<{ tone: string; text: string; title?: string } | null>(null);
  const [knowQuery, setKnowQuery] = useState('');
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState('');
  const [searchResult, setSearchResult] = useState<KnowledgeSearch | null>(null);
  const knowSeq = useRef(0);

  const loadOverview = useCallback(async () => {
    setOverviewLoading(true);
    setOverviewError('');
    try {
      const data = (await api.overview()) as Overview;
      setOverview(data || null);
    } catch (err) {
      setOverview(null);
      setOverviewError((err as Error).message);
    } finally {
      setOverviewLoading(false);
    }
  }, []);

  const loadOrgs = useCallback(async () => {
    setOrgsLoading(true);
    setOrgsError('');
    try {
      const rows = (await api.orgs()) as unknown as OrgRow[];
      const list = Array.isArray(rows) ? rows : [];
      setOrgs(list);
      const business = list.filter((item) => item.orgId !== ASSIGN_HIDDEN_ORG);
      setSettingsOrg((prev) => {
        if (prev && list.some((item) => item.orgId === prev)) return prev;
        return business.find((item) => item.orgId === currentOrgId)?.orgId || business[0]?.orgId || '';
      });
      return list;
    } catch (err) {
      setOrgs([]);
      setOrgsError((err as Error).message);
      return [];
    } finally {
      setOrgsLoading(false);
    }
  }, [currentOrgId]);

  const loadEmbeddings = useCallback(async () => {
    setEmbedLoading(true);
    setEmbedError('');
    try {
      const rows = (await api.embeddings()) as unknown as EmbeddingRow[];
      setEmbeddings(Array.isArray(rows) ? rows : []);
    } catch (err) {
      setEmbeddings([]);
      setEmbedError((err as Error).message);
    } finally {
      setEmbedLoading(false);
    }
  }, []);

  const loadKnowledge = useCallback(async (orgId: string) => {
    const ticket = ++knowSeq.current;
    setKnowLoading(true);
    setKnowError('');
    try {
      const stats = (await api.knowledgeStats(orgId)) as KnowledgeStats;
      if (ticket !== knowSeq.current) return;
      setKnowledge(stats || null);
    } catch (err) {
      if (ticket !== knowSeq.current) return;
      setKnowledge(null);
      setKnowError((err as Error).message);
    } finally {
      if (ticket === knowSeq.current) setKnowLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadOverview();
    void loadOrgs();
    void loadEmbeddings();
  }, [loadOverview, loadOrgs, loadEmbeddings]);

  useEffect(() => {
    if (!currentOrgId) {
      setKnowledge(null);
      setKnowLoading(false);
      return;
    }
    setSearchResult(null);
    setSearchError('');
    setKnowQuery('');
    void loadKnowledge(currentOrgId);
  }, [currentOrgId, loadKnowledge]);

  // 组织设置：切换目标组织时重新读取设置与可用模型目录
  useEffect(() => {
    if (!settingsOrg) {
      setSettings(null);
      setSettingsDraft(null);
      setOrgCatalog([]);
      return;
    }
    let alive = true;
    setSettingsLoading(true);
    setSettingsError('');
    setSettingsMsg(null);
    setSettings(null);
    setSettingsDraft(null);
    setOrgCatalog([]);
    setOrgCatalogError('');
    Promise.allSettled([api.orgSettings(settingsOrg), api.modelCatalog(settingsOrg)])
      .then(([settingsRes, catalogRes]) => {
        if (!alive) return;
        if (settingsRes.status === 'fulfilled') {
          const data = settingsRes.value as OrgSettings;
          setSettings(data);
          setSettingsDraft(draftFrom(data));
        } else {
          setSettingsError((settingsRes.reason as Error).message);
        }
        if (catalogRes.status === 'fulfilled') {
          setOrgCatalog((catalogRes.value as Array<{ id: string; name: string }>) || []);
        } else {
          setOrgCatalogError((catalogRes.reason as Error).message);
        }
      })
      .finally(() => {
        if (alive) setSettingsLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [settingsOrg]);

  const patchOrg = async (target: string, body: Record<string, unknown>) => {
    if (busyOrg) return;
    setBusyOrg(target);
    try {
      await api.updateOrg(target, body);
      await loadOrgs();
      await refreshTenants();
      toast('ok', `组织 ${target} 已更新`);
    } catch (err) {
      toast('err', `更新组织失败：${(err as Error).message}`);
      await loadOrgs();
    } finally {
      setBusyOrg('');
    }
  };

  const submitNewOrg = async (event: React.FormEvent) => {
    event.preventDefault();
    if (creatingOrg) return;
    const orgId = newOrgId.trim().toLowerCase();
    const name = newOrgName.trim();
    const adminEmail = newOrgAdmin.trim();
    if (!/^[a-z][a-z0-9-]{1,31}$/.test(orgId)) {
      setOrgFormErr('组织标识需小写字母开头，只含小写字母、数字与连字符，2–32 位。');
      return;
    }
    if (name.length < 2) {
      setOrgFormErr('组织名至少 2 个字符。');
      return;
    }
    if (adminEmail && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(adminEmail)) {
      setOrgFormErr('管理员邮箱格式不正确。');
      return;
    }
    setCreatingOrg(true);
    setOrgFormErr('');
    try {
      const res = await api.createOrg({ orgId, name, mode: newOrgMode, ...(adminEmail ? { adminEmail } : {}) });
      const admin = (res && (res.admin as { account?: { email?: string }; initialPassword?: string } | null)) || null;
      setNewOrgId('');
      setNewOrgName('');
      setNewOrgAdmin('');
      if (admin?.initialPassword) {
        setSecret({
          title: '组织管理员初始口令',
          note: `${orgId} 已创建，管理员 ${admin.account?.email || adminEmail}。这是初始口令，只显示一次。`,
          code: admin.initialPassword,
        });
      } else {
        toast('ok', `组织 ${orgId} 已创建`);
      }
      await refreshTenants();
      await loadOrgs();
      await loadOverview();
    } catch (err) {
      setOrgFormErr(`新建组织失败：${(err as Error).message}`);
    } finally {
      setCreatingOrg(false);
    }
  };

  const saveSettings = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!settingsOrg || !settingsDraft || settingsSaving) return;
    const tokenQuota = Number(settingsDraft.monthlyTokenQuota || 0);
    const costQuota = Number(settingsDraft.monthlyCostQuota || 0);
    if (!Number.isInteger(tokenQuota) || tokenQuota < 0) {
      setSettingsMsg({ tone: 'err', text: '月度 token 配额需为不小于 0 的整数（0 = 不限）。' });
      return;
    }
    if (!Number.isFinite(costQuota) || costQuota < 0) {
      setSettingsMsg({ tone: 'err', text: '月度金额配额需为不小于 0 的数字（0 = 不限）。' });
      return;
    }
    setSettingsSaving(true);
    setSettingsMsg({ tone: 'busy', text: '正在保存…' });
    try {
      const payload: Record<string, unknown> = {
        orgId: settingsOrg,
        planModeDefault: settingsDraft.planModeDefault,
        subagentEnabled: settingsDraft.subagentEnabled,
        skillBackend: settingsDraft.skillBackend,
        monthlyTokenQuota: tokenQuota,
        monthlyCostQuota: costQuota,
        notifyWebhook: settingsDraft.notifyWebhook.trim(),
      };
      if (settingsDraft.modelId) payload.modelId = settingsDraft.modelId;
      else payload.clearModel = true;
      const saved = await api.saveOrgSettings(payload);
      setSettings(saved);
      setSettingsDraft(draftFrom(saved));
      setSettingsMsg({ tone: 'ok', text: '设置已保存，即时生效。' });
      toast('ok', '组织设置已保存');
    } catch (err) {
      setSettingsMsg({ tone: 'err', text: `保存失败：${(err as Error).message}` });
      toast('err', `保存组织设置失败：${(err as Error).message}`);
    } finally {
      setSettingsSaving(false);
    }
  };

  const submitEmbedding = async (event: React.FormEvent) => {
    event.preventDefault();
    if (embedSaving) return;
    const name = embedDraft.name.trim();
    const model = embedDraft.model.trim();
    const baseUrl = embedDraft.baseUrl.trim();
    const dim = Number(embedDraft.dim);
    const apiKey = embedDraft.apiKey.trim();
    if (name.length < 2) return setEmbedErr('向量模型名称至少 2 个字符。');
    if (!model) return setEmbedErr('请填写向量模型名（例如 bge-m3）。');
    if (!/^https?:\/\//i.test(baseUrl)) return setEmbedErr('Base URL 需以 http:// 或 https:// 开头。');
    if (!Number.isInteger(dim) || dim < 64 || dim > 4096) return setEmbedErr('维度需为 64–4096 之间的整数。');
    if (!apiKey) return setEmbedErr('首次配置向量模型必须提供 API Key。');
    setEmbedSaving(true);
    setEmbedErr('');
    try {
      await api.createEmbedding({
        name,
        provider: embedDraft.provider,
        model,
        baseUrl,
        apiKey,
        dim,
        isDefault: embedDraft.isDefault,
      });
      setEmbedFormOpen(false);
      setEmbedDraft(EMPTY_EMBEDDING);
      await loadEmbeddings();
      if (currentOrgId) await loadKnowledge(currentOrgId);
      toast('ok', `向量模型「${name}」已创建${embedDraft.isDefault ? '并设为默认' : ''}`);
    } catch (err) {
      setEmbedErr(`保存失败：${(err as Error).message}`);
    } finally {
      setEmbedSaving(false);
    }
  };

  const deleteEmbedding = async (row: EmbeddingRow) => {
    setEmbedArmed('');
    try {
      await api.deleteEmbedding(row.id);
      await loadEmbeddings();
      if (currentOrgId) await loadKnowledge(currentOrgId);
      toast('ok', `向量模型「${row.name || row.id}」已删除`);
    } catch (err) {
      toast('err', `删除向量模型失败：${(err as Error).message}`);
    }
  };

  const setDefaultEmbedding = async (row: EmbeddingRow) => {
    try {
      await api.setDefaultEmbedding(row.id);
      await loadEmbeddings();
      if (currentOrgId) await loadKnowledge(currentOrgId);
      toast('ok', `向量模型「${row.name || row.id}」已设为默认`);
    } catch (err) {
      toast('err', `设为默认失败：${(err as Error).message}`);
    }
  };

  const armEmbedDelete = (id: string) => {
    setEmbedArmed(id);
    window.clearTimeout(embedArmTimer.current);
    embedArmTimer.current = window.setTimeout(() => setEmbedArmed(''), 3200);
  };

  const runReindex = async () => {
    if (!currentOrgId || reindexing) return;
    setReindexing(true);
    setReindexMsg({ tone: 'busy', text: '正在重建索引…' });
    try {
      const result = (await api.reindexKnowledge(currentOrgId)) as {
        documents?: number;
        chunks?: number;
        embedded?: number;
        degraded?: boolean;
        reason?: string;
      };
      const degraded = !!result?.degraded;
      const text = `重建完成：文档 ${Number(result?.documents) || 0} · 分块 ${Number(result?.chunks) || 0} · 已向量化 ${Number(result?.embedded) || 0}${
        degraded ? ' · 未向量化' : ''
      }`;
      setReindexMsg({ tone: degraded ? 'warn' : 'ok', text, title: result?.reason || '' });
      toast(degraded ? 'warn' : 'ok', degraded ? '索引已重建，未向量化' : '索引已重建并完成向量化');
      await loadKnowledge(currentOrgId);
    } catch (err) {
      setReindexMsg({ tone: 'err', text: `重建失败：${(err as Error).message}` });
    } finally {
      setReindexing(false);
    }
  };

  const runSearch = async (event: React.FormEvent) => {
    event.preventDefault();
    const query = knowQuery.trim();
    if (!currentOrgId || !query || searching) return;
    setSearching(true);
    setSearchError('');
    try {
      const res = (await api.searchKnowledge(currentOrgId, query, 5)) as unknown as KnowledgeSearch;
      setSearchResult({ hits: Array.isArray(res?.hits) ? res.hits : [], mode: res?.mode, degraded: res?.degraded });
    } catch (err) {
      setSearchResult(null);
      setSearchError((err as Error).message);
    } finally {
      setSearching(false);
    }
  };

  const businessOrgs = useMemo(() => orgs.filter((item) => item.orgId !== ASSIGN_HIDDEN_ORG), [orgs]);
  const settingsTarget = settingsOrg || businessOrgs[0]?.orgId || '';

  const tiles: Array<{ k: string; v: string; sub: string; tone: string; goto?: boolean }> = overview
    ? [
        { k: 'ORGS', v: String(overview.orgs ?? '--'), sub: '', tone: 'good' },
        { k: 'ACCOUNTS', v: String(overview.accounts ?? '--'), sub: '', tone: '' },
        { k: 'ADMINS', v: String(overview.admins ?? '--'), sub: '', tone: '' },
        {
          k: 'DISABLED',
          v: String(overview.disabledAccounts ?? '--'),
          sub: overview.disabledAccounts ? '需要复核' : '无',
          tone: overview.disabledAccounts ? 'warn' : '',
        },
        {
          k: 'MODEL',
          v: `${overview.model?.total ?? 0} 个模型`,
          sub: overview.model?.configured ? `默认：${overview.model?.name || '--'}` : '未配置',
          tone: overview.model?.configured ? 'good' : 'warn',
          goto: true,
        },
        {
          k: 'BACKEND',
          v: overview.backends?.database || '--',
          sub: overview.backends?.state || '',
          tone: '',
        },
      ]
    : [];

  const backendChips = overview
    ? [
        ['DB', overview.backends?.database],
        ['STATE', overview.backends?.state],
        ['LIMITER', overview.backends?.rateLimiter],
        ['SKILL', overview.backends?.skillBackend],
        ['AUTH', overview.authEnabled ? 'enabled' : 'off'],
        ['PLAN', overview.planModeDefault ? 'default on' : 'default off'],
      ].filter(([, value]) => value != null && value !== '')
    : [];

  return (
    <>
      <div className="pane-sec">
        <SectionHead title="平台总览" note={overviewLoading ? '--' : '实时'} />
        {overviewError ? (
          <ErrorBox>
            平台总览载入失败：{overviewError}
            <div>
              <button className="btn ghost sm" type="button" onClick={() => void loadOverview()}>
                重试
              </button>
            </div>
          </ErrorBox>
        ) : overviewLoading && !overview ? (
          <Loading text="载入平台总览…" />
        ) : (
          <>
            <div className="kpi-grid kpi-grid-3">
              {tiles.map((tile) =>
                tile.goto ? (
                  <button
                    className="kpi kpi-btn"
                    type="button"
                    key={tile.k}
                    data-tone={tile.tone}
                    data-goto-models
                    title="打开模型管理"
                    onClick={() => navigate('access')}
                  >
                    <div className="kpi-k">{tile.k}</div>
                    <div className="kpi-v">{tile.v}</div>
                    {tile.sub ? <div className="kpi-sub">{tile.sub}</div> : null}
                  </button>
                ) : (
                  <div className="kpi" key={tile.k} data-tone={tile.tone}>
                    <div className="kpi-k">{tile.k}</div>
                    <div className="kpi-v">{tile.v}</div>
                    {tile.sub ? <div className="kpi-sub">{tile.sub}</div> : null}
                  </div>
                ),
              )}
            </div>
            <div className="backend-chips">
              {backendChips.length
                ? backendChips.map(([key, value]) => (
                    <span className="backend-chip" key={String(key)}>
                      <b>{key}</b>
                      {String(value)}
                    </span>
                  ))
                : null}
            </div>
            <button className="btn neutral block" type="button" onClick={() => navigate('access')}>
              打开模型管理
            </button>
          </>
        )}
      </div>

      <div className="pane-sec">
        <SectionHead title="组织" note={`${orgs.length} 个`} />
        {orgsError ? (
          <ErrorBox>
            组织载入失败：{orgsError}
            <div>
              <button className="btn ghost sm" type="button" onClick={() => void loadOrgs()}>
                重试
              </button>
            </div>
          </ErrorBox>
        ) : orgsLoading && !orgs.length ? (
          <Loading text="载入组织…" />
        ) : orgs.length === 0 ? (
          <p className="empty-line">还没有组织</p>
        ) : (
          <div className="table-wrap">
            <table className="adm-tab compact">
              <colgroup>
                <col style={{ width: '46%' }} />
                <col style={{ width: '20%' }} />
                <col style={{ width: '34%' }} />
              </colgroup>
              <thead>
                <tr>
                  <th>组织 / 名称</th>
                  <th>状态</th>
                  <th>模式</th>
                </tr>
              </thead>
              <tbody>
                {orgs.map((row) => {
                  const isPlatformOrg = row.orgId === ASSIGN_HIDDEN_ORG;
                  const status = row.status || 'active';
                  const mode = MODES.includes(row.mode || '') ? (row.mode as string) : 'EXPLORE';
                  const members = Array.isArray(row.users) ? row.users.length : 0;
                  return (
                    <tr key={row.orgId} data-org={row.orgId}>
                      <td>
                        <div className="c-org">{row.orgId}</div>
                        <div className="c-name">{row.name || '--'}</div>
                        <div className="c-last">成员 {members} 人</div>
                      </td>
                      <td>
                        <select
                          aria-label={`修改 ${row.orgId} 的状态`}
                          value={status}
                          disabled={isPlatformOrg || busyOrg === row.orgId}
                          title={isPlatformOrg ? '平台组织不能停用' : '切换组织启用状态'}
                          onChange={(event) => void patchOrg(row.orgId, { status: event.target.value })}
                        >
                          <option value="active">启用</option>
                          <option value="disabled">停用</option>
                        </select>
                      </td>
                      <td>
                        <select
                          aria-label={`修改 ${row.orgId} 的模式`}
                          value={mode}
                          disabled={busyOrg === row.orgId}
                          title="修改本租户的默认权限模式"
                          onChange={(event) => void patchOrg(row.orgId, { mode: event.target.value })}
                        >
                          {MODES.map((item) => (
                            <option key={item} value={item}>
                              {MODE_LABEL[item] || item}
                            </option>
                          ))}
                        </select>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        <form className="form admin-form" onSubmit={submitNewOrg} autoComplete="off">
          <div className="sec-head">
            <h2 className="sec-t">新建组织</h2>
          </div>
          <div className="form-grid2">
            <Field label="组织标识 / ORG ID" htmlFor="newOrgId">
              <input
                className="inp mono"
                id="newOrgId"
                placeholder="nova-labs"
                maxLength={32}
                spellCheck={false}
                title="小写字母开头，可含数字与连字符（2–32 位）"
                value={newOrgId}
                onChange={(event) => setNewOrgId(event.target.value)}
              />
            </Field>
            <Field label="名称 / NAME" htmlFor="newOrgName">
              <input
                className="inp"
                id="newOrgName"
                placeholder="Nova 实验室"
                maxLength={80}
                value={newOrgName}
                onChange={(event) => setNewOrgName(event.target.value)}
              />
            </Field>
          </div>
          <div className="form-grid2">
            <Field label="模式 / MODE" htmlFor="newOrgMode">
              <div className="select">
                <select id="newOrgMode" aria-label="组织权限模式" value={newOrgMode} onChange={(event) => setNewOrgMode(event.target.value)}>
                  {MODES.map((item) => (
                    <option key={item} value={item}>
                      {MODE_LABEL[item] || item}
                    </option>
                  ))}
                </select>
                <SelectChev />
              </div>
            </Field>
            <Field label="管理员邮箱 / ADMIN EMAIL（可空）" htmlFor="newOrgAdmin">
              <input
                className="inp mono"
                id="newOrgAdmin"
                type="email"
                placeholder="owner@nova.local"
                spellCheck={false}
                value={newOrgAdmin}
                onChange={(event) => setNewOrgAdmin(event.target.value)}
              />
            </Field>
          </div>
          {orgFormErr ? (
            <p className="form-err" role="alert">
              {orgFormErr}
            </p>
          ) : null}
          <button className="btn neutral block" type="submit" disabled={creatingOrg}>
            {creatingOrg ? '正在创建…' : '创建组织'}
          </button>
        </form>

        {secret ? (
          <div className="pa-secret" role="status">
            <span className="pa-secret-k mono">ONE-TIME CREDENTIAL</span>
            <span className="pa-secret-t">{secret.title}</span>
            <code className="mono">{secret.code}</code>
            <button
              className="btn neutral sm"
              type="button"
              onClick={async () => {
                try {
                  await navigator.clipboard.writeText(secret.code);
                  toast('ok', '初始口令已复制');
                } catch {
                  toast('err', '复制失败，请手动选中口令');
                }
              }}
            >
              复制
            </button>
            <span className="pa-secret-note">{secret.note}</span>
            <button className="btn ghost sm" type="button" onClick={() => setSecret(null)}>
              我已保存
            </button>
          </div>
        ) : null}
      </div>

      <div className="pane-sec">
        <SectionHead title="组织设置" note={settingsTarget ? `${settingsTarget} · 即时生效` : '--'} />
        {businessOrgs.length ? (
          <Field label="目标组织 / TENANT" htmlFor="platformOrgSelect">
            <div className="select">
              <select
                id="platformOrgSelect"
                aria-label="选择要配置的组织"
                value={settingsTarget}
                onChange={(event) => setSettingsOrg(event.target.value)}
              >
                {businessOrgs.map((row) => (
                  <option key={row.orgId} value={row.orgId}>
                    {row.name || row.orgId} · {row.orgId}
                  </option>
                ))}
              </select>
              <SelectChev />
            </div>
          </Field>
        ) : null}

        {settingsError ? (
          <ErrorBox>
            组织设置载入失败：{settingsError}
            <div>
              <button
                className="btn ghost sm"
                type="button"
                onClick={() => {
                  const target = settingsTarget;
                  setSettingsOrg('');
                  window.setTimeout(() => setSettingsOrg(target), 0);
                }}
              >
                重试
              </button>
            </div>
          </ErrorBox>
        ) : settingsLoading && !settingsDraft ? (
          <Loading text="载入组织设置…" />
        ) : settingsDraft && settings ? (
          <form className="form admin-form" onSubmit={saveSettings} autoComplete="off">
            <label className="check-row" title="新会话默认进入计划模式（先出计划，确认后执行）">
              <input
                type="checkbox"
                id="osPlanMode"
                checked={settingsDraft.planModeDefault}
                onChange={(event) => setSettingsDraft({ ...settingsDraft, planModeDefault: event.target.checked })}
              />
              <span>
                <b>计划模式默认开启</b>
              </span>
            </label>
            <label className="check-row" title="允许该租户使用子 Agent（researcher / writer / reviewer）">
              <input
                type="checkbox"
                id="osSubagent"
                checked={settingsDraft.subagentEnabled}
                onChange={(event) => setSettingsDraft({ ...settingsDraft, subagentEnabled: event.target.checked })}
              />
              <span>
                <b>启用子 Agent</b>
              </span>
            </label>
            <Field label="技能后端 / SKILL BACKEND" htmlFor="osSkillBackend">
              <div className="select">
                <select
                  id="osSkillBackend"
                  aria-label="租户技能存储后端"
                  value={settingsDraft.skillBackend}
                  onChange={(event) => setSettingsDraft({ ...settingsDraft, skillBackend: event.target.value })}
                >
                  {SKILL_BACKENDS.map((item) => (
                    <option key={item} value={item}>
                      {item}
                    </option>
                  ))}
                </select>
                <SelectChev />
              </div>
            </Field>
            <Field label="绑定模型 / MODEL" htmlFor="osModel">
              <div className="select">
                <select
                  id="osModel"
                  aria-label="该组织绑定的模型"
                  value={settingsDraft.modelId}
                  disabled={orgCatalog.length === 0}
                  title={orgCatalog.length === 0 ? '当前没有分配给该组织的模型，只能在平台默认模型里选' : '绑定后该租户使用这个模型'}
                  onChange={(event) => setSettingsDraft({ ...settingsDraft, modelId: event.target.value })}
                >
                  <option value="">跟随平台默认</option>
                  {orgCatalog.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name}
                    </option>
                  ))}
                </select>
                <SelectChev />
              </div>
            </Field>
            {orgCatalogError ? <p className="form-err">可用模型载入失败：{orgCatalogError}</p> : null}
            <div className="form-grid2">
              <Field label="月度 token 配额" htmlFor="osTokenQuota">
                <input
                  className="inp mono"
                  id="osTokenQuota"
                  type="number"
                  min={0}
                  step={1}
                  inputMode="numeric"
                  title="每月 token 上限，0 表示不限"
                  value={settingsDraft.monthlyTokenQuota}
                  onChange={(event) => setSettingsDraft({ ...settingsDraft, monthlyTokenQuota: event.target.value })}
                />
              </Field>
              <Field label="月度金额配额（元）" htmlFor="osCostQuota">
                <input
                  className="inp mono"
                  id="osCostQuota"
                  type="number"
                  min={0}
                  step={0.01}
                  inputMode="decimal"
                  title="每月金额上限（按单价折算），0 表示不限"
                  value={settingsDraft.monthlyCostQuota}
                  onChange={(event) => setSettingsDraft({ ...settingsDraft, monthlyCostQuota: event.target.value })}
                />
              </Field>
            </div>
            <Field label="通知 Webhook / NOTIFY" htmlFor="osWebhook">
              <input
                className="inp mono"
                id="osWebhook"
                type="url"
                placeholder="https://…"
                spellCheck={false}
                title="配额预警等通知推送到这个地址，可留空"
                value={settingsDraft.notifyWebhook}
                onChange={(event) => setSettingsDraft({ ...settingsDraft, notifyWebhook: event.target.value })}
              />
            </Field>
            {settingsMsg ? (
              <p className={cls('form-msg', settingsMsg.tone)} role="status">
                {settingsMsg.text}
              </p>
            ) : null}
            <button className="btn primary block" type="submit" disabled={settingsSaving}>
              {settingsSaving ? '保存中…' : '保存设置'}
            </button>
          </form>
        ) : null}
      </div>

      <div className="pane-sec">
        <div className="sec-head">
          <h2 className="sec-t">向量模型</h2>
          <span className="sec-note mono">
            {embeddings.length} 个
            {embeddings.find((item) => item.isDefault) ? ` · 默认 ${embeddings.find((item) => item.isDefault)?.name}` : ''}
          </span>
          <button
            className="btn neutral sm"
            type="button"
            disabled={embedFormOpen}
            onClick={() => {
              setEmbedFormOpen(true);
              setEmbedDraft({ ...EMPTY_EMBEDDING, isDefault: !embeddings.some((item) => item.isDefault) });
              setEmbedErr('');
            }}
          >
            新增
          </button>
        </div>

        {embedError ? (
          <ErrorBox>
            向量模型载入失败：{embedError}
            <div>
              <button className="btn ghost sm" type="button" onClick={() => void loadEmbeddings()}>
                重试
              </button>
            </div>
          </ErrorBox>
        ) : embedLoading && !embeddings.length ? (
          <Loading text="载入向量模型…" />
        ) : embeddings.length === 0 ? (
          <p className="empty-line">还没有向量模型</p>
        ) : (
          embeddings.map((row) => (
            <article className={cls('embed-card', row.isDefault && 'is-default')} key={row.id} data-embed-id={row.id}>
              <div className="ec-head">
                <span className="ec-name" title={row.name || ''}>
                  {row.name || '--'}
                </span>
                <span className="ec-badges">
                  {row.isDefault ? <span className="mc-badge default">默认</span> : null}
                  {row.enabled === false ? <span className="mc-badge off">停用</span> : null}
                </span>
              </div>
              <div className="ec-sub mono" title={row.baseUrl || ''}>
                {providerLabel(row.provider)} · {row.model || '--'} · {row.dim == null ? '--' : `${row.dim} 维`}
              </div>
              <div className="ec-meta">
                <span>
                  <span className="k">KEY</span> <span className="v">{row.hasApiKey ? row.apiKeyMasked || '已配置' : '未配置'}</span>
                </span>
              </div>
              <div className="ec-actions">
                <span className="ec-id" title={row.id}>
                  {row.id}
                </span>
                {row.isDefault ? null : (
                  <button className="btn ghost xs" type="button" onClick={() => void setDefaultEmbedding(row)}>
                    设为默认
                  </button>
                )}
                <button
                  className={cls('ec-del', embedArmed === row.id && 'armed')}
                  type="button"
                  aria-label={`删除向量模型 ${row.name || row.id}`}
                  title={embedArmed === row.id ? '再点一次确认删除' : '删除向量模型'}
                  onClick={() => (embedArmed === row.id ? void deleteEmbedding(row) : armEmbedDelete(row.id))}
                >
                  {embedArmed === row.id ? '确认' : '删除'}
                </button>
              </div>
            </article>
          ))
        )}

        {embedFormOpen ? (
          <form className="form admin-form" onSubmit={submitEmbedding} autoComplete="off">
            <div className="sec-head">
              <h2 className="sec-t">新增向量模型</h2>
            </div>
            <div className="form-grid2">
              <Field label="名称 / NAME" htmlFor="embName">
                <input
                  className="inp mono"
                  id="embName"
                  placeholder="bge-m3"
                  maxLength={64}
                  spellCheck={false}
                  value={embedDraft.name}
                  onChange={(event) => setEmbedDraft({ ...embedDraft, name: event.target.value })}
                />
              </Field>
              <Field label="服务商 / PROVIDER" htmlFor="embProvider">
                <div className="select">
                  <select
                    id="embProvider"
                    aria-label="向量模型服务商"
                    value={embedDraft.provider}
                    onChange={(event) => setEmbedDraft({ ...embedDraft, provider: event.target.value })}
                  >
                    {EMBED_PROVIDERS.map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.label}
                      </option>
                    ))}
                  </select>
                  <SelectChev />
                </div>
              </Field>
            </div>
            <div className="form-grid2">
              <Field label="模型名 / MODEL" htmlFor="embModel">
                <input
                  className="inp mono"
                  id="embModel"
                  placeholder="bge-m3"
                  maxLength={120}
                  spellCheck={false}
                  value={embedDraft.model}
                  onChange={(event) => setEmbedDraft({ ...embedDraft, model: event.target.value })}
                />
              </Field>
              <Field label="维度 / DIM" htmlFor="embDim">
                <input
                  className="inp mono"
                  id="embDim"
                  type="number"
                  min={64}
                  max={4096}
                  step={1}
                  inputMode="numeric"
                  title="向量维度，需与模型输出一致；常用 1024"
                  value={embedDraft.dim}
                  onChange={(event) => setEmbedDraft({ ...embedDraft, dim: event.target.value })}
                />
              </Field>
            </div>
            <Field label="BASE URL" htmlFor="embBaseUrl">
              <input
                className="inp mono"
                id="embBaseUrl"
                placeholder="http://127.0.0.1:8000/v1"
                spellCheck={false}
                inputMode="url"
                title="OpenAI 兼容的 embeddings 服务地址，末尾无需 /embeddings"
                value={embedDraft.baseUrl}
                onChange={(event) => setEmbedDraft({ ...embedDraft, baseUrl: event.target.value })}
              />
            </Field>
            <Field label="API KEY" htmlFor="embApiKey">
              <input
                className="inp mono"
                id="embApiKey"
                type="password"
                placeholder="sk-…"
                spellCheck={false}
                autoComplete="new-password"
                value={embedDraft.apiKey}
                onChange={(event) => setEmbedDraft({ ...embedDraft, apiKey: event.target.value })}
              />
            </Field>
            <label className="check-row" title="新建后作为平台默认向量模型；知识库重建与检索优先使用它">
              <input
                type="checkbox"
                id="embDefault"
                checked={embedDraft.isDefault}
                onChange={(event) => setEmbedDraft({ ...embedDraft, isDefault: event.target.checked })}
              />
              <span>
                <b>设为默认向量模型</b>
              </span>
            </label>
            {embedErr ? (
              <p className="form-err" role="alert">
                {embedErr}
              </p>
            ) : null}
            <div className="form-actions">
              <button
                className="btn ghost"
                type="button"
                onClick={() => {
                  setEmbedFormOpen(false);
                  setEmbedDraft(EMPTY_EMBEDDING);
                  setEmbedErr('');
                }}
              >
                取消
              </button>
              <button className="btn primary" type="submit" disabled={embedSaving}>
                {embedSaving ? '保存中…' : '保存向量模型'}
              </button>
            </div>
          </form>
        ) : null}
      </div>

      <div className="pane-sec">
        <SectionHead
          title="知识库"
          note={
            knowledge
              ? `${knowledge.orgId || currentOrgId} · ${fmtNum(knowledge.documents)} 篇 · ${fmtNum(knowledge.chunks)} 块`
              : currentOrgId || '--'
          }
        />
        {knowError ? (
          <ErrorBox>
            知识库载入失败：{knowError}
            <div>
              <button className="btn ghost sm" type="button" onClick={() => void loadKnowledge(currentOrgId)}>
                重试
              </button>
            </div>
          </ErrorBox>
        ) : knowLoading && !knowledge ? (
          <Loading text="载入知识库…" />
        ) : knowledge ? (
          <div className="know-stats">
            <dl className="kv-list">
              <div className="kv-row">
                <dt>文档</dt>
                <dd>{fmtNum(knowledge.documents)} 篇</dd>
              </div>
              <div className="kv-row">
                <dt>分块</dt>
                <dd>{fmtNum(knowledge.chunks)} 块</dd>
              </div>
              <div className="kv-row">
                <dt>后端</dt>
                <dd>{knowledge.backend || '--'}</dd>
              </div>
              <div className="kv-row">
                <dt>向量模型</dt>
                <dd title={(knowledge.embeddingModels || []).map((item) => item.name).join('、')}>
                  {(() => {
                    const models = knowledge.embeddingModels || [];
                    const def = models.find((item) => item.isDefault) || models[0] || null;
                    return def ? `${def.name || def.model || '--'}${models.length > 1 ? ` 等 ${models.length} 个` : ''}` : '未配置';
                  })()}
                </dd>
              </div>
              <div className="kv-row">
                <dt>状态</dt>
                <dd>{knowledge.configured ? '已配置向量模型' : '关键词检索（未向量化）'}</dd>
              </div>
            </dl>
          </div>
        ) : null}

        <div className="form-actions know-actions">
          <button className="btn neutral" type="button" disabled={reindexing || !currentOrgId} onClick={() => void runReindex()}>
            {reindexing ? '重建中…' : '重建索引'}
          </button>
        </div>
        {reindexMsg ? (
          <p className={cls('form-msg', reindexMsg.tone)} role="status" title={reindexMsg.title || undefined}>
            {reindexMsg.text}
          </p>
        ) : null}

        <form className="form know-search" onSubmit={runSearch} autoComplete="off">
          <Field label="检索试跑 / SEARCH" htmlFor="knowQuery">
            <div className="know-search-row">
              <input
                className="inp"
                id="knowQuery"
                placeholder="例如：退款多久到账"
                value={knowQuery}
                onChange={(event) => setKnowQuery(event.target.value)}
              />
              <button className="btn neutral" type="submit" disabled={searching || !knowQuery.trim()}>
                {searching ? '检索中…' : '检索'}
              </button>
            </div>
          </Field>
        </form>

        {searchError ? <ErrorBox>检索失败：{searchError}</ErrorBox> : null}
        {searchResult ? (
          <>
            <div className="kh-head">
              <span>命中 {searchResult.hits.length} 条</span>
              <span className={cls('badge', searchResult.mode === 'vector' ? 'ok' : 'warn')}>
                {searchResult.mode === 'vector' ? '向量模式' : '关键词模式'}
              </span>
              {searchResult.degraded ? <span className="badge warn">降级</span> : null}
            </div>
            {searchResult.hits.length === 0 ? (
              <p className="empty-line">没有命中。</p>
            ) : (
              <div className="kh-list">
                {searchResult.hits.map((hit, index) => (
                  <article className="kh" key={`${hit.docId || hit.source || 'hit'}-${hit.chunkNo ?? index}-${index}`}>
                    <div className="kh-top">
                      <span className="kh-src" title={hit.source || ''}>
                        {hit.source || '--'}#{hit.chunkNo == null ? '--' : hit.chunkNo}
                      </span>
                      <span className="kh-score">{Number.isFinite(Number(hit.score)) ? Number(hit.score).toFixed(3) : '--'}</span>
                    </div>
                    <p className="kh-text">{truncate(String(hit.content || ''), 200)}</p>
                  </article>
                ))}
              </div>
            )}
          </>
        ) : null}
      </div>
    </>
  );
}