// 知识库设置：索引状态、索引事件与维护；文档内容管理在行业工作台的知识库菜单中。
import React, { useCallback, useEffect, useState } from 'react';
import { api } from '../api';
import { useApp } from '../state';
import { ErrorBox, Loading, SectionHead } from '../ui';

export default function KnowledgePanel() {
  const { org, isAdmin } = useApp();
  const orgId = org?.orgId || '';
  const [stats, setStats] = useState<Record<string, unknown> | null>(null);
  const [events, setEvents] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [msg, setMsg] = useState<{ tone: string; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (!orgId) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError('');
    try {
      const [statsResult, eventsResult] = await Promise.all([
        api.knowledgeStats(orgId),
        api.knowledgeEvents(orgId, 20),
      ]);
      setStats(statsResult);
      setEvents(Array.isArray(eventsResult) ? eventsResult : []);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }, [orgId]);

  useEffect(() => {
    void load();
  }, [load]);

  const reindex = async () => {
    setBusy(true);
    setMsg(null);
    try {
      const result = await api.reindexKnowledge(orgId);
      setMsg({ tone: 'ok', text: `索引已重建：${JSON.stringify(result)}` });
      await load();
    } catch (err) {
      setMsg({ tone: 'err', text: `重建失败：${(err as Error).message}` });
    } finally {
      setBusy(false);
    }
  };

  const maintain = async () => {
    setBusy(true);
    setMsg(null);
    try {
      const result = await api.knowledgeMaintenance(orgId);
      setMsg({ tone: 'ok', text: `维护完成：${JSON.stringify(result)}` });
      await load();
    } catch (err) {
      setMsg({ tone: 'err', text: `维护失败：${(err as Error).message}` });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="general-form">
      <div className="pane-sec">
        <SectionHead title="知识库索引" note="索引状态与维护；文档内容请在当前行业工作台的「知识库」中管理" />
        {error ? <ErrorBox>索引状态载入失败：{error}</ErrorBox> : null}
        {loading ? <Loading text="载入索引状态…" /> : null}
        {stats ? (
          <div className="kb-settings-summary">
            <div><span>向量后端</span><strong>{String(stats.backend || '-')}</strong></div>
            <div><span>索引版本</span><strong>{String(stats.indexVersion ?? '-')}</strong></div>
            <div><span>有效分块</span><strong>{String(stats.chunks ?? 0)}</strong></div>
            <div><span>父块</span><strong>{String(stats.parentChunks ?? 0)}</strong></div>
            <div><span>文档</span><strong>{String(stats.documents ?? 0)}</strong></div>
          </div>
        ) : null}

        <h4>最近索引事件</h4>
        <div className="kb-version-list">
          {events.map((event) => (
            <div className="kb-version-row" key={String(event.id)}>
              <span>{String(event.event_type)}</span>
              <span>{String(event.status)}</span>
              <span>{String(event.doc_id || '-')}</span>
              <span>{String(event.created_at || '')}</span>
            </div>
          ))}
          {!events.length && !loading ? <div className="market-empty">暂无索引事件</div> : null}
        </div>

        {msg ? <p className={`form-msg ${msg.tone}`} role="status">{msg.text}</p> : null}
        {isAdmin ? (
          <div className="form-actions">
            <button className="btn neutral" type="button" disabled={busy} onClick={() => void reindex()}>
              {busy ? '处理中…' : '重建索引'}
            </button>
            <button className="btn neutral" type="button" disabled={busy} onClick={() => void maintain()}>
              清理与对账
            </button>
          </div>
        ) : null}
      </div>
    </div>
  );
}
