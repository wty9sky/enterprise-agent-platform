// 模型管理：当前模型与模型供应商卡片。租户绑定已移到「租户管理」。
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Button as ArcoButton, Modal as ArcoModal, Space } from '@arco-design/web-react';
import { api } from '../api';
import { useApp } from '../state';
import { Modal } from '../components/Overlay';
import type { ModelProvider, ModelRow } from '../types';
import { ErrorBox, Field, Loading, SectionHead, Switch } from '../ui';
import { cls } from '../util';
import '../styles/panels-a.css';

interface ModelBrief {
  id?: string;
  name?: string;
  provider?: string;
  model?: string;
  groupName?: string;
  isDefault?: boolean;
}

interface CurrentModel {
  orgId?: string;
  configured?: boolean;
  total?: number;
  model?: ModelBrief | null;
  available?: ModelBrief[];
}

type GroupModel = Pick<ModelRow, 'id' | 'name' | 'provider' | 'model'> &
  Partial<Pick<ModelRow, 'enabled' | 'isDefault' | 'priceInputPerMtok' | 'priceOutputPerMtok' | 'groupName'>>;

interface GroupView {
  name: string;
  models: GroupModel[];
}

function providerLabel(provider?: string | null): string {
  if (!provider) return '--';
  return ({
    openai: 'OpenAI',
    anthropic: 'Anthropic（Claude）',
    'amazon-bedrock': '亚马逊云科技 Bedrock',
    azure: '微软 Azure OpenAI',
    deepseek: '深度求索 DeepSeek',
    'moonshotai-cn': '月之暗面 Kimi',
    kimi: '月之暗面 Kimi',
    'kimi-coding': '月之暗面 Kimi 编程计划',
    'tencent-token-plan': '腾讯云 Token Plan（混元）',
    'volcengine-token-plan': '火山引擎 Token Plan（豆包）',
    'qwen-token-plan': '通义千问 Token Plan',
    'qwen-token-plan-cn': '通义千问 Token Plan（中国）',
    'qwen-token-plan-individual': '通义千问 Token Plan（个人）',
    qwen: '阿里云通义千问',
    'xiaomi-token-plan-cn': '小米 MiLM Token Plan（中国）',
    'xiaomi-token-plan-ams': '小米 MiLM Token Plan（阿姆斯特丹）',
    'xiaomi-token-plan-sgp': '小米 MiLM Token Plan（新加坡）',
    'zai-coding-cn': '智谱 Z.ai 编程计划',
    zai: '智谱 AI（Z.ai）',
    minimax: 'MiniMax',
    google: '谷歌 Gemini',
    gemini: '谷歌 Gemini',
    groq: 'Groq',
    mistral: 'Mistral AI',
    nvidia: '英伟达 NVIDIA NIM',
    openrouter: 'OpenRouter',
    together: 'Together AI',
    xai: 'xAI（Grok）',
    openai_compatible: 'OpenAI 兼容',
  } as Record<string, string>)[provider] || provider;
}

const FALLBACK_PROVIDERS: ModelProvider[] = [
  { id: 'openai', label: 'OpenAI', baseUrl: 'https://api.openai.com/v1', keyEnv: 'OPENAI_API_KEY', extraEnv: [], keyDetected: false },
  { id: 'anthropic', label: 'Anthropic（Claude）', baseUrl: 'https://api.anthropic.com/v1', keyEnv: 'ANTHROPIC_API_KEY', extraEnv: [], keyDetected: false },
  { id: 'amazon-bedrock', label: '亚马逊云科技 Bedrock', baseUrl: 'https://bedrock-runtime.us-east-1.amazonaws.com', keyEnv: 'AWS_BEARER_TOKEN_BEDROCK', extraEnv: ['AWS_REGION', 'AWS_DEFAULT_REGION'], keyDetected: false },
  { id: 'azure', label: '微软 Azure OpenAI', baseUrl: 'https://api.openai.azure.com', keyEnv: 'AZURE_OPENAI_API_KEY', extraEnv: ['AZURE_OPENAI_ENDPOINT', 'OPENAI_API_VERSION'], keyDetected: false },
  { id: 'deepseek', label: '深度求索 DeepSeek', baseUrl: 'https://api.deepseek.com', keyEnv: 'DEEPSEEK_API_KEY', extraEnv: [], keyDetected: false },
  { id: 'moonshotai-cn', label: '月之暗面 Kimi', baseUrl: 'https://api.moonshot.cn/v1', keyEnv: 'MOONSHOT_API_KEY', extraEnv: [], keyDetected: false },
  { id: 'kimi-coding', label: '月之暗面 Kimi 编程计划（TokenPlan）', baseUrl: 'https://api.moonshot.cn/v1', keyEnv: 'KIMI_CODING_API_KEY', extraEnv: ['MOONSHOT_API_KEY'], category: 'token-plan', keyDetected: false },
  { id: 'tencent-token-plan', label: '腾讯云 Token Plan（混元）', baseUrl: 'https://api.hunyuan.cloud.tencent.com/v1', keyEnv: 'TENCENT_TOKEN_PLAN_API_KEY', extraEnv: ['HUNYUAN_API_KEY', 'TENCENTCLOUD_API_KEY'], category: 'token-plan', keyDetected: false },
  { id: 'volcengine-token-plan', label: '火山引擎 Token Plan（豆包）', baseUrl: 'https://ark.cn-beijing.volces.com/api/v3', keyEnv: 'VOLCENGINE_TOKEN_PLAN_API_KEY', extraEnv: ['ARK_API_KEY', 'VOLCENGINE_API_KEY'], category: 'token-plan', keyDetected: false },
  { id: 'qwen-token-plan', label: '阿里云通义千问 Token Plan', baseUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1', keyEnv: 'DASHSCOPE_API_KEY', extraEnv: [], category: 'token-plan', keyDetected: false },
  { id: 'qwen-token-plan-cn', label: '阿里云通义千问 Token Plan（中国）', baseUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1', keyEnv: 'DASHSCOPE_API_KEY', extraEnv: [], category: 'token-plan', keyDetected: false },
  { id: 'qwen-token-plan-individual', label: '阿里云通义千问 Token Plan（个人）', baseUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1', keyEnv: 'DASHSCOPE_API_KEY', extraEnv: [], category: 'token-plan', keyDetected: false },
  { id: 'xiaomi-token-plan-cn', label: '小米 MiLM Token Plan（中国）', baseUrl: 'https://api.xiaomimilm.com/v1', keyEnv: 'XIAOMI_API_KEY', extraEnv: [], category: 'token-plan', keyDetected: false },
  { id: 'xiaomi-token-plan-ams', label: '小米 MiLM Token Plan（阿姆斯特丹）', baseUrl: 'https://api.xiaomimilm.com/v1', keyEnv: 'XIAOMI_API_KEY', extraEnv: [], category: 'token-plan', keyDetected: false },
  { id: 'xiaomi-token-plan-sgp', label: '小米 MiLM Token Plan（新加坡）', baseUrl: 'https://api.xiaomimilm.com/v1', keyEnv: 'XIAOMI_API_KEY', extraEnv: [], category: 'token-plan', keyDetected: false },
  { id: 'zai-coding-cn', label: '智谱 Z.ai 编程计划（TokenPlan·中国）', baseUrl: 'https://open.bigmodel.cn/api/paas/v4', keyEnv: 'ZAI_CODING_API_KEY', extraEnv: ['ZHIPU_API_KEY'], category: 'token-plan', keyDetected: false },
  { id: 'zai', label: '智谱 AI（Z.ai）', baseUrl: 'https://open.bigmodel.cn/api/paas/v4', keyEnv: 'ZHIPU_API_KEY', extraEnv: [], keyDetected: false },
  { id: 'minimax', label: 'MiniMax', baseUrl: 'https://api.minimax.chat/v1', keyEnv: 'MINIMAX_API_KEY', extraEnv: [], keyDetected: false },
  { id: 'google', label: '谷歌 Gemini', baseUrl: 'https://generativelanguage.googleapis.com/v1beta/openai', keyEnv: 'GEMINI_API_KEY', extraEnv: [], keyDetected: false },
  { id: 'groq', label: 'Groq', baseUrl: 'https://api.groq.com/openai/v1', keyEnv: 'GROQ_API_KEY', extraEnv: [], keyDetected: false },
  { id: 'mistral', label: 'Mistral AI', baseUrl: 'https://api.mistral.ai/v1', keyEnv: 'MISTRAL_API_KEY', extraEnv: [], keyDetected: false },
  { id: 'nvidia', label: '英伟达 NVIDIA NIM', baseUrl: 'https://integrate.api.nvidia.com/v1', keyEnv: 'NVIDIA_API_KEY', extraEnv: [], keyDetected: false },
  { id: 'openrouter', label: 'OpenRouter', baseUrl: 'https://openrouter.ai/api/v1', keyEnv: 'OPENROUTER_API_KEY', extraEnv: [], keyDetected: false },
  { id: 'together', label: 'Together AI', baseUrl: 'https://api.together.xyz/v1', keyEnv: 'TOGETHER_API_KEY', extraEnv: [], keyDetected: false },
  { id: 'xai', label: 'xAI（Grok）', baseUrl: 'https://api.x.ai/v1', keyEnv: 'XAI_API_KEY', extraEnv: [], keyDetected: false },
];

function groupModels(rows: GroupModel[]): GroupView[] {
  const map = new Map<string, GroupModel[]>();
  for (const row of rows) {
    const name = row.groupName?.trim() || providerLabel(row.provider);
    map.set(name, [...(map.get(name) || []), row]);
  }
  return Array.from(map, ([name, models]) => ({ name, models })).sort((a, b) =>
    a.name.localeCompare(b.name, 'zh-CN'),
  );
}

function priceRange(models: GroupModel[], field: 'priceInputPerMtok' | 'priceOutputPerMtok'): string {
  const prices = models.map((item) => Number(item[field]) || 0).filter((value) => value > 0);
  return prices.length ? `¥${Math.min(...prices)}–¥${Math.max(...prices)}` : '未计费';
}

function GroupDialog({
  name,
  models,
  onClose,
  onSaved,
}: {
  name: string;
  models: ModelRow[];
  onClose: () => void;
  onSaved: () => Promise<void> | void;
}) {
  const { toast } = useApp();
  const [draftName, setDraftName] = useState(name);
  const [enabled, setEnabled] = useState(name ? models.some((item) => item.groupName === name && item.enabled) : true);
  const [selected, setSelected] = useState<Set<string>>(
    new Set(name ? models.filter((item) => item.groupName === name).map((item) => item.id) : []),
  );
  const [prices, setPrices] = useState<Record<string, { in: string; out: string }>>(() =>
    Object.fromEntries(
      models.map((item) => [item.id, { in: String(item.priceInputPerMtok || 0), out: String(item.priceOutputPerMtok || 0) }]),
    ),
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    const finalName = draftName.trim();
    if (!finalName) return setError('请填写模型供应商名称。');
    if (!selected.size) return setError('请至少选择一个模型加入该组。');
    setSaving(true);
    setError('');
    try {
      for (const row of models) {
        const include = selected.has(row.id);
        const wasInGroup = !!name && row.groupName === name;
        if (!include && !wasInGroup) continue;
        const price = prices[row.id] || { in: '0', out: '0' };
        await api.updateModel(row.id, {
          name: row.name,
          provider: row.provider,
          model: row.model,
          baseUrl: row.baseUrl,
          timeoutSeconds: row.timeoutSeconds,
          maxRetries: row.maxRetries,
          note: row.note || '',
          groupName: include ? finalName : '',
          enabled: include ? enabled : row.enabled,
          priceInputPerMtok: Number(price.in) || 0,
          priceOutputPerMtok: Number(price.out) || 0,
        });
      }
      await onSaved();
      toast('ok', `模型供应商「${finalName}」已保存`);
      onClose();
    } catch (err) {
      setError(`保存失败：${(err as Error).message}`);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal open wide onClose={onClose} title={name ? '编辑模型供应商' : '添加模型供应商'} description="选择模型加入该供应商，并设置启用状态与计费单价。">
      <form className="form" autoComplete="off" onSubmit={save}>
        <Field label="组名称 / GROUP" htmlFor="groupName">
          <input id="groupName" className="inp" value={draftName} maxLength={64} placeholder="例如：Token Plan" onChange={(event) => setDraftName(event.target.value)} />
        </Field>
        <div className="dialog-switch-row" title="启用后该组内模型均可被租户选择">
          <Switch label="启用模型供应商" checked={enabled} onChange={setEnabled} />
        </div>
        <div className="group-model-picker">
          {models.length === 0 ? <p className="muted">暂无模型，请先在平台登记模型。</p> : null}
          {models.map((row) => {
            const checked = selected.has(row.id);
            const price = prices[row.id] || { in: '0', out: '0' };
            return (
              <div className={cls('group-model-row', checked && 'on')} key={row.id}>
                <label className="gm-select">
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={(event) => {
                      const next = new Set(selected);
                      if (event.target.checked) next.add(row.id);
                      else next.delete(row.id);
                      setSelected(next);
                    }}
                  />
                  <span>
                    <b>{row.name}</b>
                    <small>{providerLabel(row.provider)} · {row.model}</small>
                  </span>
                </label>
                {checked ? (
                  <div className="gm-price">
                    <label>IN ¥<input className="price-input" value={price.in} onChange={(event) => setPrices({ ...prices, [row.id]: { ...price, in: event.target.value } })} /></label>
                    <label>OUT ¥<input className="price-input" value={price.out} onChange={(event) => setPrices({ ...prices, [row.id]: { ...price, out: event.target.value } })} /></label>
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
        {error ? <p className="form-msg err" role="alert">{error}</p> : null}
        <div className="form-actions">
          <button className="btn neutral" type="button" onClick={onClose}>取消</button>
          <button className="btn primary" type="submit" disabled={saving}>{saving ? '保存中…' : '保存模型供应商'}</button>
        </div>
      </form>
    </Modal>
  );
}

function ProviderDialog({
  editingGroup,
  onClose,
  onSaved,
}: {
  editingGroup?: { name: string; models: ModelRow[] };
  onClose: () => void;
  onSaved: () => Promise<void> | void;
}) {
  const { toast } = useApp();
  const firstModel = editingGroup?.models[0];
  const [providers, setProviders] = useState<ModelProvider[]>(FALLBACK_PROVIDERS);
  const [mode, setMode] = useState<'builtin' | 'custom'>('builtin');
  const [providerId, setProviderId] = useState(firstModel?.provider || 'openai');
  const [customProviderId, setCustomProviderId] = useState('');
  const [displayName, setDisplayName] = useState(editingGroup?.name || '');
  const [protocol, setProtocol] = useState<'openai' | 'anthropic' | 'gemini'>('openai');
  const [apiKey, setApiKey] = useState('');
  const [apiKeyDirty, setApiKeyDirty] = useState(false);
  const [keyLoading, setKeyLoading] = useState(!!editingGroup);
  const [baseUrl, setBaseUrl] = useState(firstModel?.baseUrl || '');
  const [baseUrlTouched, setBaseUrlTouched] = useState(!!firstModel?.baseUrl);
  const [retry, setRetry] = useState<'default' | 'always' | 'none'>(
    firstModel?.maxRetries === 5 ? 'always' : firstModel?.maxRetries === 0 ? 'none' : 'default',
  );
  const [discovered, setDiscovered] = useState<string[]>([]);
  const [manualModels, setManualModels] = useState<string[]>(
    editingGroup?.models.map((row) => row.model) || [],
  );
  const [selected, setSelected] = useState<string[]>(
    editingGroup?.models.map((row) => row.model) || [],
  );
  const [manualInput, setManualInput] = useState('');
  const [discovering, setDiscovering] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [discoverError, setDiscoverError] = useState('');

  useEffect(() => {
    let alive = true;
    api.modelProviders()
      .then((rows) => {
        if (!alive || !Array.isArray(rows) || !rows.length) return;
        setProviders(rows);
        if (firstModel) {
          const known = rows.some((row) => row.id === firstModel.provider);
          setMode(known ? 'builtin' : 'custom');
          if (known) setProviderId(firstModel.provider);
          else setCustomProviderId(firstModel.provider);
        } else {
          setProviderId((current) => (rows.some((row) => row.id === current) ? current : rows[0].id));
        }
      })
      .catch(() => {
        if (alive) setProviders(FALLBACK_PROVIDERS);
      });
    return () => { alive = false; };
  }, [firstModel]);

  useEffect(() => {
    if (!editingGroup?.models.length) return;
    let alive = true;
    setKeyLoading(true);
    api.modelApiKey(editingGroup.models[0].id)
      .then((result) => {
        if (!alive) return;
        setApiKey(result.apiKey || '');
        setApiKeyDirty(false);
      })
      .catch((err) => {
        if (alive) toast('err', `读取已保存密钥失败：${(err as Error).message}`);
      })
      .finally(() => { if (alive) setKeyLoading(false); });
    return () => { alive = false; };
  }, [editingGroup]);

  const provider = providers.find((item) => item.id === providerId);
  const groupName = editingGroup?.name || (mode === 'custom'
    ? displayName.trim() || customProviderId.trim() || '自定义模型 API'
    : provider?.label || providerId);
  const activeProvider = mode === 'custom' ? customProviderId.trim() || 'custom_api' : providerId;
  const activeBaseUrl = mode === 'custom' ? baseUrl : baseUrlTouched ? baseUrl : provider?.baseUrl || '';
  const keyEnv = mode === 'builtin' ? provider?.keyEnv || '' : '';
  const protocolLabel = ({ openai: 'OpenAI Chat Completions', anthropic: 'Anthropic Messages', gemini: 'Gemini Generate Content' } as const)[protocol];

  const switchMode = (next: 'builtin' | 'custom') => {
    setMode(next);
    setBaseUrl('');
    setBaseUrlTouched(false);
    setDiscovered([]);
    setSelected([]);
    setDiscoverError('');
    setError('');
  };

  const switchProvider = (id: string) => {
    setProviderId(id);
    setBaseUrl('');
    setBaseUrlTouched(false);
    setDiscovered([]);
    setSelected([]);
    setDiscoverError('');
    setError('');
  };

  const discover = async () => {
    if (!activeBaseUrl) return setError('请先填写 API 地址。');
    setDiscovering(true);
    setDiscoverError('');
    setError('');
    try {
      const result = await api.discoverModels({
        provider: activeProvider,
        baseUrl: activeBaseUrl,
        apiKey: apiKeyDirty ? apiKey.trim() || undefined : undefined,
      });
      const rows = Array.isArray(result.models) ? result.models : [];
      setDiscovered(rows);
      setSelected(rows);
      setDiscoverError(result.error || (rows.length ? '' : '目录为空，请手动添加模型 ID。'));
    } catch (err) {
      setDiscovered([]);
      setSelected([]);
      setDiscoverError((err as Error).message);
    } finally {
      setDiscovering(false);
    }
  };

  const addManual = () => {
    const value = manualInput.trim();
    if (!value) return;
    setManualModels((rows) => (rows.includes(value) ? rows : [...rows, value]));
    setSelected((rows) => (rows.includes(value) ? rows : [...rows, value]));
    setManualInput('');
  };

  const save = async (event?: React.FormEvent) => {
    event?.preventDefault();
    const modelIds = Array.from(new Set(selected)).filter(Boolean);
    const savedKey = apiKeyDirty ? apiKey.trim() || undefined : undefined;
    if (!modelIds.length) return setError('请至少选择一个模型，或手动添加模型 ID。');
    if (!activeBaseUrl) return setError('请填写 API 地址。');
    if (mode === 'custom') {
      if (!/^[a-z][a-z0-9_-]{1,48}$/.test(customProviderId.trim())) {
        return setError('Provider ID 需以小写字母开头，至少 2 位，仅含小写字母、数字、- 或 _。');
      }
      if (!apiKey.trim()) return setError('请填写 API 密钥。');
    }
    if (mode === 'builtin' && !apiKey.trim() && provider && !provider.keyDetected) {
      return setError(`未检测到环境变量 ${keyEnv}，请填写 API 密钥。`);
    }
    setSaving(true);
    setError('');
    try {
      if (editingGroup) {
        const existing = editingGroup.models;
        const existingIds = new Set(existing.map((row) => row.model));
        for (const row of existing) {
          if (!modelIds.includes(row.model)) {
            await api.deleteModel(row.id);
            continue;
          }
          await api.updateModel(row.id, {
            name: `${groupName} · ${row.model}`.slice(0, 64),
            provider: activeProvider,
            model: row.model,
            baseUrl: activeBaseUrl,
            apiKey: savedKey,
            timeoutSeconds: row.timeoutSeconds || 90,
            maxRetries: retry === 'always' ? 5 : retry === 'none' ? 0 : 2,
            note: row.note || `由${groupName}添加`,
            groupName,
            enabled: row.enabled ?? true,
            assignAll: true,
            priceInputPerMtok: row.priceInputPerMtok || 0,
            priceOutputPerMtok: row.priceOutputPerMtok || 0,
          });
        }
        for (const modelId of modelIds) {
          if (existingIds.has(modelId)) continue;
          const name = `${groupName} · ${modelId}`;
          await api.createModel({
            name: name.length > 64 ? modelId.slice(0, 64) : name,
            provider: activeProvider,
            model: modelId,
            baseUrl: activeBaseUrl,
            apiKey: savedKey,
            timeoutSeconds: 90,
            maxRetries: retry === 'always' ? 5 : retry === 'none' ? 0 : 2,
            note: mode === 'custom' ? `协议：${protocolLabel}；由${groupName}添加` : `由${groupName}添加`,
            groupName,
            enabled: true,
            assignAll: true,
            priceInputPerMtok: 0,
            priceOutputPerMtok: 0,
          });
        }
      } else {
        for (const modelId of modelIds) {
          const name = `${groupName} · ${modelId}`;
          await api.createModel({
            name: name.length > 64 ? modelId.slice(0, 64) : name,
            provider: activeProvider,
            model: modelId,
            baseUrl: activeBaseUrl,
            apiKey: apiKey.trim() || undefined,
            timeoutSeconds: 90,
            maxRetries: retry === 'always' ? 5 : retry === 'none' ? 0 : 2,
            note: mode === 'custom' ? `协议：${protocolLabel}；由${groupName}添加` : `由${groupName}添加`,
            groupName,
            enabled: true,
            assignAll: true,
            priceInputPerMtok: 0,
            priceOutputPerMtok: 0,
          });
        }
      }
      await onSaved();
      toast('ok', editingGroup
        ? `模型供应商「${groupName}」已更新`
        : `已添加供应商「${groupName}」及 ${modelIds.length} 个模型`);
      onClose();
    } catch (err) {
      setError(`保存失败：${(err as Error).message}`);
    } finally {
      setSaving(false);
    }
  };

  const catalogRows = Array.from(new Set([...discovered, ...manualModels]));

  return (
    <ArcoModal
      visible
      title={editingGroup ? '编辑模型供应商' : '添加模型供应商'}
      onCancel={onClose}
      className="provider-arco-modal"
      style={{ width: 'min(920px, calc(100vw - 32px))', maxHeight: 'calc(100vh - 32px)' }}
      footer={
        <Space>
          <ArcoButton onClick={onClose}>取消</ArcoButton>
          <ArcoButton type="primary" loading={saving || keyLoading} onClick={() => void save()}>
            {editingGroup ? '保存修改' : '添加供应商'}
          </ArcoButton>
        </Space>
      }
    >
      <p className="provider-modal-desc">
        {editingGroup
          ? '已自动填入保存的密钥（加密存储于数据库），修改后保存即可更新。'
          : '选择供应商并填写密钥，密钥会加密存储，平台会把可用模型加入对应模型供应商。'}
      </p>
      <form className="form provider-form" autoComplete="off" onSubmit={save}>
        <div className="provider-tabs" role="tablist" aria-label="供应商类型">
          <button type="button" role="tab" aria-selected={mode === 'builtin'} className={cls('provider-tab', mode === 'builtin' && 'on')} onClick={() => switchMode('builtin')}>第三方模型提供商</button>
          <button type="button" role="tab" aria-selected={mode === 'custom'} className={cls('provider-tab', mode === 'custom' && 'on')} onClick={() => switchMode('custom')}>自定义模型 API</button>
        </div>
        <p className="provider-hint">
          {mode === 'builtin'
            ? '从内置目录中选择 OpenAI、Anthropic、Kimi 等供应商，填入其 API 密钥即可使用。'
            : '连接中转站、自部署服务或其他兼容 OpenAI / Anthropic / Gemini 协议的接口，需填写 API 地址、协议和模型。'}
        </p>

        {mode === 'builtin' ? (
          <>
            <Field label="供应商 / PROVIDER" htmlFor="providerId">
              <div className="select">
                <select id="providerId" value={providerId} onChange={(event) => switchProvider(event.target.value)}>
                  <optgroup label="主流供应商">
                    {providers.filter((item) => item.category !== 'token-plan').map((item) => <option value={item.id} key={item.id}>{item.label}（{item.id}）</option>)}
                  </optgroup>
                  <optgroup label="TokenPlan 编程计划">
                    {providers.filter((item) => item.category === 'token-plan').map((item) => <option value={item.id} key={item.id}>{item.label}（{item.id}）</option>)}
                  </optgroup>
                </select>
                <svg viewBox="0 0 12 12" className="chev" aria-hidden="true"><path d="m2.5 4.5 3.5 3.5 3.5-3.5" /></svg>
              </div>
            </Field>
            <Field label="API 密钥 / API KEY" htmlFor="providerApiKey">
              <input
                id="providerApiKey"
                className="inp mono"
                type={editingGroup ? 'text' : 'password'}
                value={apiKey}
                placeholder={keyEnv ? `留空使用环境变量（${keyEnv}）` : '填写 API 密钥'}
                onChange={(event) => { setApiKey(event.target.value); setApiKeyDirty(true); }}
              />
            </Field>
            {!apiKey.trim() && provider ? (
              <p className={cls('form-msg', provider.keyDetected ? 'ok' : 'err')}>
                {provider.keyDetected
                  ? `已检测到环境变量 ${keyEnv}，可留空直接使用。`
                  : `未检测到环境变量。请填写 API 密钥，或设置环境变量 ${keyEnv}。`}
              </p>
            ) : null}
            <details className="provider-advanced">
              <summary>自定义设置</summary>
              <div className="provider-advanced-body">
                <Field label="API 地址 / BASE URL" htmlFor="providerBaseUrl">
                  <input
                    id="providerBaseUrl"
                    className="inp mono"
                    value={activeBaseUrl}
                    placeholder="由提供方配置地址"
                    onChange={(event) => { setBaseUrl(event.target.value); setBaseUrlTouched(true); }}
                  />
                </Field>
                {provider?.extraEnv?.length ? <p className="hint">提供方地址配置：{provider.extraEnv.join('、')}</p> : null}
                <Field label="重试策略 / RETRY" htmlFor="providerRetry">
                  <div className="select">
                    <select id="providerRetry" value={retry} onChange={(event) => setRetry(event.target.value as 'default' | 'always' | 'none')}>
                      <option value="default">默认（仅临时错误）</option>
                      <option value="always">总是重试</option>
                      <option value="none">不重试</option>
                    </select>
                    <svg viewBox="0 0 12 12" className="chev" aria-hidden="true"><path d="m2.5 4.5 3.5 3.5 3.5-3.5" /></svg>
                  </div>
                </Field>
              </div>
            </details>
          </>
        ) : (
          <>
            <Field
              label="Provider ID"
              htmlFor="customProviderId"
              hint="以小写字母开头的标识，在请求中唯一标识该供应商，并用于派生凭据名。"
            >
              <input id="customProviderId" className="inp mono" value={customProviderId} maxLength={49} placeholder="acme-gateway" onChange={(event) => setCustomProviderId(event.target.value)} />
            </Field>
            <Field label="显示名称" htmlFor="customDisplayName">
              <input id="customDisplayName" className="inp" value={displayName} maxLength={64} placeholder="显示名称" onChange={(event) => setDisplayName(event.target.value)} />
            </Field>
            <Field label="API 地址" htmlFor="customBaseUrl">
              <input id="customBaseUrl" className="inp mono" value={baseUrl} placeholder="https://gateway.example/v1" onChange={(event) => setBaseUrl(event.target.value)} />
            </Field>
            <Field label="API 协议" htmlFor="customProtocol">
              <div className="select">
                <select id="customProtocol" value={protocol} onChange={(event) => setProtocol(event.target.value as 'openai' | 'anthropic' | 'gemini')}>
                  <option value="openai">OpenAI Chat Completions</option>
                  <option value="anthropic">Anthropic Messages</option>
                  <option value="gemini">Gemini Generate Content</option>
                </select>
                <svg viewBox="0 0 12 12" className="chev" aria-hidden="true"><path d="m2.5 4.5 3.5 3.5 3.5-3.5" /></svg>
              </div>
            </Field>
            <Field label="API 密钥" htmlFor="customApiKey">
              <input id="customApiKey" className="inp mono" type={editingGroup ? 'text' : 'password'} value={apiKey} placeholder="输入 API 密钥" onChange={(event) => { setApiKey(event.target.value); setApiKeyDirty(true); }} />
            </Field>
          </>
        )}

        <div className="provider-catalog-head">
          <div>
            <b>模型目录</b>
            <span>{catalogRows.length ? `已选择 ${selected.length} 个模型` : '正在使用适配器默认模型'}</span>
          </div>
          <button type="button" className="btn ghost sm" disabled={discovering} onClick={() => void discover()}>
            {discovering ? '获取中…' : '获取可用模型'}
          </button>
        </div>
        {discoverError ? <p className="form-msg err" role="alert">{discoverError}</p> : null}
        <div className="provider-catalog">
          {catalogRows.length ? catalogRows.map((modelId) => (
            <label className={cls('provider-model-row', selected.includes(modelId) && 'on')} key={modelId}>
              <input
                type="checkbox"
                checked={selected.includes(modelId)}
                onChange={(event) => setSelected((rows) => (event.target.checked ? [...rows, modelId] : rows.filter((id) => id !== modelId)))}
              />
              <span className="mono">{modelId}</span>
            </label>
          )) : (
            <div className="market-empty">模型选择器中将不显示任何模型；目录外 ID 仍可直接发送。</div>
          )}
        </div>
        <div className="provider-add-row">
          <input className="inp mono" value={manualInput} placeholder="输入模型 ID，例如 gpt-4o-mini" onChange={(event) => setManualInput(event.target.value)} onKeyDown={(event) => { if (event.key === 'Enter') { event.preventDefault(); addManual(); } }} />
          <button type="button" className="btn neutral sm" onClick={addManual}>+ 添加模型</button>
        </div>
        {error ? <p className="form-msg err" role="alert">{error}</p> : null}
      </form>
    </ArcoModal>
  );
}

export default function AccessPanel() {
  const { org, isPlatformAdmin, toast } = useApp();
  const orgId = org?.orgId || '';
  const [current, setCurrent] = useState<CurrentModel | null>(null);
  const [registry, setRegistry] = useState<ModelRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [registryError, setRegistryError] = useState('');
  const [retryKey, setRetryKey] = useState(0);
  const [providerEdit, setProviderEdit] = useState<{ name: string; models: ModelRow[] } | undefined>(undefined);
  const [providerOpen, setProviderOpen] = useState(false);
  const [allModelsGroup, setAllModelsGroup] = useState<GroupView | null>(null);
  const seq = useRef(0);

  const load = useCallback(async (id: string) => {
    const ticket = ++seq.current;
    setLoading(true);
    setError('');
    setRegistryError('');
    try {
      const info = (await api.currentModel(id)) as unknown as CurrentModel;
      if (isPlatformAdmin) {
        try {
          const rows = await api.models();
          setRegistry(Array.isArray(rows) ? rows : []);
        } catch (err) {
          setRegistryError((err as Error).message);
          setRegistry([]);
        }
      } else {
        setRegistry([]);
      }
      if (ticket !== seq.current) return;
      setCurrent(info);
    } catch (err) {
      if (ticket !== seq.current) return;
      setCurrent(null);
      setError((err as Error).message);
    } finally {
      if (ticket === seq.current) setLoading(false);
    }
  }, [isPlatformAdmin]);

  useEffect(() => {
    if (!orgId) {
      setCurrent(null);
      setRegistry([]);
      setLoading(false);
      return;
    }
    void load(orgId);
    return () => {
      seq.current += 1;
    };
  }, [orgId, retryKey, load]);

  const groups = useMemo(
    () => groupModels(isPlatformAdmin ? registry : ((current?.available || []) as GroupModel[])),
    [isPlatformAdmin, registry, current],
  );

  const toggleGroup = async (name: string, rows: GroupModel[], enabled: boolean) => {
    if (!isPlatformAdmin) return;
    try {
      for (const row of rows as ModelRow[]) {
        await api.updateModel(row.id, {
          name: row.name,
          provider: row.provider,
          model: row.model,
          baseUrl: row.baseUrl,
          timeoutSeconds: row.timeoutSeconds,
          maxRetries: row.maxRetries,
          note: row.note || '',
          groupName: row.groupName || '',
          enabled,
          priceInputPerMtok: Number(row.priceInputPerMtok) || 0,
          priceOutputPerMtok: Number(row.priceOutputPerMtok) || 0,
        });
      }
      await load(orgId);
      toast('ok', `已${enabled ? '启用' : '停用'}模型供应商「${name}」`);
    } catch (err) {
      toast('err', `切换模型供应商失败：${(err as Error).message}`);
    }
  };

  const setDefaultProvider = async (group: GroupView) => {
    const target = group.models.find((item) => item.enabled) || group.models[0];
    if (!target?.id) return;
    try {
      await api.setDefaultModel(target.id);
      toast('ok', `已将「${group.name}」设为默认供应商`);
      await load(orgId);
    } catch (err) {
      toast('err', `设置默认供应商失败：${(err as Error).message}`);
    }
  };

  const defaultGroupName = groups.find((group) => group.models.some((model) => model.isDefault))?.name || '';

  return (
    <>
      <div className="pane-sec">
        <div className="sec-head">
          <h2 className="sec-t">模型供应商</h2>
          <button className="btn neutral sm" type="button" disabled={!isPlatformAdmin} onClick={() => { setProviderEdit(undefined); setProviderOpen(true); }}>
            + 添加模型供应商
          </button>
        </div>
        {error ? (
          <ErrorBox>
            当前模型状态载入失败：{error}
            <div>
              <button className="btn ghost sm" type="button" onClick={() => setRetryKey((value) => value + 1)}>重试</button>
            </div>
          </ErrorBox>
        ) : null}
        {registryError ? <ErrorBox>模型供应商载入失败：{registryError}</ErrorBox> : null}
        {loading && !groups.length ? <Loading text="载入模型供应商…" /> : null}
        {!loading && !groups.length ? <div className="market-empty">暂无模型供应商，添加一个模型供应商来接入大模型。</div> : null}
        <div className="model-group-grid">
          {groups.map((group) => {
            const enabledCount = group.models.filter((item) => item.enabled).length;
            const visibleModels = group.models.slice(0, 5);
            const isDefault = defaultGroupName === group.name;
            return (
              <article
                className={cls('model-group-card', !enabledCount && 'is-off', isDefault && 'is-current')}
                key={group.name}
              >
                <header className="mgc-head">
                  <div className="mgc-title">
                    <div className="mgc-title-row">
                      <b>{group.name}</b>
                      {isDefault ? <span className="badge ok">默认供应商</span> : null}
                    </div>
                    <span>{group.models.length} 个模型 · {enabledCount} 个启用</span>
                  </div>
                  <div className="mgc-tools">
                    {isPlatformAdmin && !isDefault ? (
                      <button className="btn ghost xs" type="button" onClick={() => void setDefaultProvider(group)}>
                        设为默认
                      </button>
                    ) : null}
                    {isPlatformAdmin ? (
                      <Switch label={`切换模型供应商 ${group.name}`} hideLabel checked={enabledCount > 0} onChange={(next) => void toggleGroup(group.name, group.models, next)} />
                    ) : null}
                    {isPlatformAdmin ? (
                      <button
                        className="btn ghost xs"
                        type="button"
                        onClick={() => {
                          setProviderEdit({
                            name: group.name,
                            models: registry.filter((row) => group.models.some((item) => item.id === row.id)),
                          });
                          setProviderOpen(true);
                        }}
                      >
                        编辑
                      </button>
                    ) : null}
                  </div>
                </header>
                <div className="mgc-billing mono">计费 IN {priceRange(group.models, 'priceInputPerMtok')} · OUT {priceRange(group.models, 'priceOutputPerMtok')} / 百万 token</div>
                <div className="mgc-models">
                  {visibleModels.map((item) => (
                    <div className="mg-model" key={item.id}>
                      <b>{item.model || item.name}</b>
                      <span className={cls('badge', item.enabled ? 'ok' : 'gray')}>{item.enabled ? '启用' : '停用'}</span>
                    </div>
                  ))}
                </div>
                {group.models.length > visibleModels.length ? (
                  <button className="mgc-view-all" type="button" onClick={() => setAllModelsGroup(group)}>
                    查看全部 {group.models.length} 个模型
                  </button>
                ) : null}
              </article>
            );
          })}
        </div>
      </div>

      {providerOpen && isPlatformAdmin ? (
        <ProviderDialog
          editingGroup={providerEdit}
          onClose={() => setProviderOpen(false)}
          onSaved={() => load(orgId)}
        />
      ) : null}
      {allModelsGroup ? (
        <ArcoModal
          visible
          title={`${allModelsGroup.name} · 全部模型`}
          onCancel={() => setAllModelsGroup(null)}
          className="provider-arco-modal"
          style={{ width: 'min(920px, calc(100vw - 32px))', maxHeight: 'calc(100vh - 32px)' }}
          footer={<Space><ArcoButton onClick={() => setAllModelsGroup(null)}>关闭</ArcoButton></Space>}
        >
          <div className="mg-all-models">
            {allModelsGroup.models.map((item) => (
              <div className="mg-model" key={item.id}>
                <b>{item.model || item.name}</b>
                <span className={cls('badge', item.enabled ? 'ok' : 'gray')}>{item.enabled ? '启用' : '停用'}</span>
              </div>
            ))}
          </div>
        </ArcoModal>
      ) : null}
    </>
  );
}
