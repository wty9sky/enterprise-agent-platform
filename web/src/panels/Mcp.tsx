// MCP 市场：独立的 MCP 服务列表，以卡片市场形式展示与管理。
import React, { useCallback, useEffect, useState } from 'react';
import { api } from '../api';
import { useApp } from '../state';
import type { McpServer } from '../types';
import { ErrorBox, Field, Loading, SectionHead } from '../ui';
import { cls } from '../util';
import '../styles/panels-a.css';

interface FormState {
  name: string;
  url: string;
  transport: string;
  authHeader: string;
}

const EMPTY_FORM: FormState = { name: '', url: '', transport: 'http_mcp', authHeader: '' };

function statusLabel(status: McpServer['status']): string {
  return ({ connected: '已连接', error: '异常', unknown: '未检测' } as Record<string, string>)[status] || status;
}

export default function McpPanel() {
  const { org, isAdmin, toast } = useApp();
  const orgId = org?.orgId || '';
  const [servers, setServers] = useState<McpServer[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [formOpen, setFormOpen] = useState(false);
  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [busy, setBusy] = useState(false);
  const [busyId, setBusyId] = useState('');
  const [testResults, setTestResults] = useState<Record<string, string>>({});

  const load = useCallback(async () => {
    if (!orgId) {
      setServers([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError('');
    try {
      setServers(await api.mcp(orgId));
    } catch (err) {
      setError((err as Error).message);
      setServers([]);
    } finally {
      setLoading(false);
    }
  }, [orgId]);

  useEffect(() => {
    void load();
  }, [load]);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!orgId || busy) return;
    setBusy(true);
    try {
      await api.addMcp({ ...form, orgId });
      setForm(EMPTY_FORM);
      setFormOpen(false);
      toast('ok', 'MCP 服务已登记');
      await load();
    } catch (err) {
      toast('err', (err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const test = async (server: McpServer) => {
    if (!orgId || busyId) return;
    setBusyId(server.id);
    setTestResults((current) => ({ ...current, [server.id]: '正在连接…' }));
    try {
      const result = await api.testMcp(orgId, server.id);
      const tools = Array.isArray(result?.tools) ? result.tools.length : server.tools.length;
      const text = result?.status === 'error' ? `连接失败：${result?.error || result?.message || '未知错误'}` : `连接正常 · ${tools} 个工具`;
      setTestResults((current) => ({ ...current, [server.id]: text }));
      toast(result?.status === 'error' ? 'err' : 'ok', text);
      await load();
    } catch (err) {
      const text = `连接失败：${(err as Error).message}`;
      setTestResults((current) => ({ ...current, [server.id]: text }));
      toast('err', text);
    } finally {
      setBusyId('');
    }
  };

  const remove = async (server: McpServer) => {
    if (!orgId || server.builtin || !isAdmin || busyId) return;
    setBusyId(server.id);
    try {
      await api.deleteMcp(orgId, server.id);
      toast('ok', `已移除 ${server.name}`);
      await load();
    } catch (err) {
      toast('err', (err as Error).message);
    } finally {
      setBusyId('');
    }
  };

  const connected = servers.filter((server) => server.status === 'connected').length;
  const toolCount = servers.reduce((sum, server) => sum + server.tools.length, 0);

  return (
    <>
      <div className="pane-sec market-head">
        <SectionHead title="MCP 服务市场" note={`${servers.length} 个服务 · ${connected} 个已连接 · ${toolCount} 个工具`} />
        {isAdmin ? (
          <button className="btn neutral" type="button" onClick={() => setFormOpen((value) => !value)}>
            {formOpen ? '收起登记表单' : '+ 登记 MCP 服务'}
          </button>
        ) : null}
      </div>

      {formOpen && isAdmin ? (
        <form className="pane-sec form skill-form" autoComplete="off" onSubmit={submit}>
          <SectionHead title="登记 MCP 服务" note="添加后可在本租户的 Agent 会话中调用" />
          <div className="form-grid">
            <Field label="名称 / NAME" htmlFor="mcpName"><input id="mcpName" className="inp" value={form.name} required onChange={(event) => setForm({ ...form, name: event.target.value })} placeholder="例如：企业知识库" /></Field>
            <Field label="传输方式 / TRANSPORT" htmlFor="mcpTransport">
              <div className="select">
                <select id="mcpTransport" value={form.transport} onChange={(event) => setForm({ ...form, transport: event.target.value })}>
                  <option value="http_mcp">HTTP MCP</option>
                  <option value="stdio">STDIO</option>
                </select>
                <svg viewBox="0 0 12 12" className="chev" aria-hidden="true"><path d="m2.5 4.5 3.5 3.5 3.5-3.5" /></svg>
              </div>
            </Field>
          </div>
          <Field label="服务地址 / URL" htmlFor="mcpUrl"><input id="mcpUrl" className="inp" value={form.url} required onChange={(event) => setForm({ ...form, url: event.target.value })} placeholder="https://example.com/mcp" /></Field>
          <Field label="鉴权头 / AUTH HEADER" htmlFor="mcpAuth"><input id="mcpAuth" className="inp mono" value={form.authHeader} onChange={(event) => setForm({ ...form, authHeader: event.target.value })} placeholder="Bearer ...（可选）" /></Field>
          <div className="form-actions"><button className="btn primary" type="submit" disabled={busy}>{busy ? '登记中…' : '登记服务'}</button></div>
        </form>
      ) : null}

      <div className="pane-sec">
        {error ? <ErrorBox>MCP 列表载入失败：{error}</ErrorBox> : null}
        {loading && !servers.length ? <Loading text="载入 MCP 服务…" /> : null}
        {!loading && !error && servers.length === 0 ? (
          <div className="market-empty">暂无 MCP 服务，登记一个开始接入外部工具。</div>
        ) : null}
        <div className="market-grid">
          {servers.map((server) => {
            const result = testResults[server.id];
            return (
              <article className={cls('market-card', server.status === 'error' && 'warn')} key={server.id}>
                <div className="mc-head">
                  <span className="mc-icon">{server.name.slice(0, 1).toUpperCase()}</span>
                  <div className="mc-title">
                    <b>{server.name}</b>
                    <span className="mono">{server.transport}</span>
                  </div>
                  <span className={cls('badge', server.status === 'connected' ? 'ok' : server.status === 'error' ? 'err' : 'gray')}>
                    {statusLabel(server.status)}
                  </span>
                </div>
                <p className="mc-url mono">{server.url}</p>
                <div className="mc-meta">
                  <span>工具 <b>{server.tools.length}</b></span>
                  <span>只读 <b>{server.tools.filter((tool) => tool.readOnly).length}</b></span>
                  <span>鉴权 <b>{server.hasAuthHeader ? '已配置' : '无'}</b></span>
                </div>
                {server.lastError ? <p className="mc-error">{server.lastError}</p> : null}
                {result ? <p className={cls('mc-result', result.startsWith('连接失败') && 'err')}>{result}</p> : null}
                <div className="mc-actions">
                  <button className="btn ghost sm" type="button" disabled={busyId === server.id} onClick={() => void test(server)}>测试连接</button>
                  {isAdmin && !server.builtin ? (
                    <button className="btn ghost sm danger" type="button" disabled={busyId === server.id} onClick={() => void remove(server)}>移除</button>
                  ) : null}
                  {server.builtin ? <span className="mc-builtin">系统内置</span> : null}
                </div>
              </article>
            );
          })}
        </div>
      </div>
    </>
  );
}
