// 技能市场：卡片列表展示可安装技能，保留新增与删除。
import React, { useCallback, useEffect, useState } from 'react';
import { api } from '../api';
import { useApp } from '../state';
import { ErrorBox, Field, Loading, SectionHead } from '../ui';
import { cls } from '../util';
import '../styles/panels-a.css';

interface SkillRow {
  name: string;
  description: string;
  content: string;
  version?: number;
  createdBy?: string;
  updatedAt?: string;
  backend?: string;
}

interface SkillForm {
  name: string;
  description: string;
  content: string;
}

const EMPTY_FORM: SkillForm = { name: '', description: '', content: '' };
const SYSTEM_CREATORS = new Set(['system', 'seed']);

export default function SkillsPanel() {
  const { org, isAdmin, toast } = useApp();
  const orgId = org?.orgId || '';
  const [rows, setRows] = useState<SkillRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [formOpen, setFormOpen] = useState(false);
  const [form, setForm] = useState<SkillForm>(EMPTY_FORM);
  const [busy, setBusy] = useState(false);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});

  const load = useCallback(async () => {
    if (!orgId) {
      setRows([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError('');
    try {
      const data = (await api.skills(orgId)) as unknown as SkillRow[];
      setRows(Array.isArray(data) ? data : []);
    } catch (err) {
      setError((err as Error).message);
      setRows([]);
    } finally {
      setLoading(false);
    }
  }, [orgId]);

  useEffect(() => {
    void load();
  }, [load]);

  const add = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!orgId || busy) return;
    setBusy(true);
    try {
      await api.createSkill({ orgId, ...form });
      toast('ok', `技能「${form.name}」已添加`);
      setForm(EMPTY_FORM);
      setFormOpen(false);
      await load();
    } catch (err) {
      toast('err', (err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const remove = async (name: string) => {
    if (!orgId) return;
    try {
      await api.deleteSkill(orgId, name);
      toast('ok', `技能「${name}」已删除`);
      await load();
    } catch (err) {
      toast('err', (err as Error).message);
    }
  };

  return (
    <>
      <div className="pane-sec market-head">
        <SectionHead title="技能市场" note={`${rows.length} 个技能 · Agent 按描述自动匹配使用`} />
        {isAdmin ? (
          <button className="btn neutral" type="button" onClick={() => setFormOpen((value) => !value)}>
            {formOpen ? '收起新增表单' : '+ 新增技能'}
          </button>
        ) : null}
      </div>

      {formOpen && isAdmin ? (
        <form className="pane-sec form skill-form" autoComplete="off" onSubmit={add}>
          <SectionHead title="新增技能" note="写入租户技能目录，Agent 会话实时可见" />
          <div className="form-grid">
            <Field label="技能名称 / NAME" htmlFor="skillName">
              <input id="skillName" className="inp" value={form.name} required onChange={(event) => setForm({ ...form, name: event.target.value })} placeholder="例如：contract-review" />
            </Field>
            <Field label="技能描述 / DESCRIPTION" htmlFor="skillDesc">
              <input id="skillDesc" className="inp" value={form.description} required onChange={(event) => setForm({ ...form, description: event.target.value })} placeholder="一句话说明技能用途" />
            </Field>
          </div>
          <Field label="技能内容 / SKILL.MD" htmlFor="skillContent">
            <textarea id="skillContent" className="ta" rows={8} value={form.content} required onChange={(event) => setForm({ ...form, content: event.target.value })} placeholder={'# 工作流\n1. 收集输入\n2. 分析风险\n3. 输出建议'} />
          </Field>
          <div className="form-actions"><button className="btn primary" type="submit" disabled={busy}>{busy ? '保存中…' : '保存技能'}</button></div>
        </form>
      ) : null}

      <div className="pane-sec">
        {error ? <ErrorBox>技能列表载入失败：{error}</ErrorBox> : null}
        {loading && !rows.length ? <Loading text="载入技能列表…" /> : null}
        {!loading && !error && rows.length === 0 ? <div className="market-empty">暂无技能，新增一个让 Agent 获得更多能力。</div> : null}
        <div className="market-grid">
          {rows.map((row) => {
            const open = !!expanded[row.name];
            const builtin = SYSTEM_CREATORS.has(row.createdBy || '');
            return (
              <article className="market-card skill-card" key={row.name}>
                <div className="mc-head">
                  <span className="mc-icon skill">{row.name.slice(0, 1).toUpperCase()}</span>
                  <div className="mc-title">
                    <b>{row.name}</b>
                    <span className="mono">{row.backend || 'tenant'}</span>
                  </div>
                  <span className={cls('badge', builtin ? 'blue' : 'gray')}>{builtin ? '系统内置' : `v${row.version || 1}`}</span>
                </div>
                <p className="mc-desc">{row.description || '暂无描述'}</p>
                <div className="mc-meta">
                  <span>创建 <b>{row.createdBy || '--'}</b></span>
                  <span>更新 <b>{row.updatedAt ? row.updatedAt.slice(0, 10) : '--'}</b></span>
                </div>
                <div className="mc-actions">
                  <button className="btn ghost sm" type="button" onClick={() => setExpanded((current) => ({ ...current, [row.name]: !open }))}>
                    {open ? '收起内容' : '查看内容'}
                  </button>
                  {isAdmin && !builtin ? (
                    <button className="btn ghost sm danger" type="button" onClick={() => void remove(row.name)}>删除</button>
                  ) : null}
                </div>
                {open ? <pre className="mc-content">{row.content}</pre> : null}
              </article>
            );
          })}
        </div>
      </div>
    </>
  );
}
