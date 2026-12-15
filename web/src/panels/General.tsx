// 通用设置：租户运行偏好与基础配置。
import React, { useEffect, useState } from 'react';
import { api } from '../api';
import { useApp } from '../state';
import type { OrgSettings } from '../types';
import { ErrorBox, Field, Loading, SectionHead } from '../ui';
import '../styles/panels-a.css';

export default function GeneralPanel() {
  const { org, isAdmin, toast } = useApp();
  const orgId = org?.orgId || '';
  const [settings, setSettings] = useState<OrgSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<{ tone: string; text: string } | null>(null);

  useEffect(() => {
    if (!orgId) {
      setSettings(null);
      setLoading(false);
      return;
    }
    let alive = true;
    setLoading(true);
    setError('');
    api.orgSettings(orgId)
      .then((data) => {
        if (alive) setSettings(data);
      })
      .catch((err) => {
        if (alive) setError((err as Error).message);
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [orgId]);

  const update = <K extends keyof OrgSettings>(key: K, value: OrgSettings[K]) => {
    setSettings((current) => (current ? { ...current, [key]: value } : current));
  };


  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!orgId || !settings || saving) return;
    setSaving(true);
    setMsg({ tone: 'busy', text: '正在保存…' });
    try {
      const saved = await api.saveOrgSettings({
        orgId,
        skillBackend: settings.skillBackend,
        notifyWebhook: settings.notifyWebhook,
        monthlyTokenQuota: Number(settings.monthlyTokenQuota) || 0,
        monthlyCostQuota: Number(settings.monthlyCostQuota) || 0,
      });
      setSettings(saved);
      setMsg({ tone: 'ok', text: '通用设置已保存。' });
      toast('ok', '通用设置已保存');
    } catch (err) {
      const text = `保存失败：${(err as Error).message}`;
      setMsg({ tone: 'err', text });
      toast('err', text);
    } finally {
      setSaving(false);
    }
  };

  return (
    <form className="general-form" autoComplete="off" onSubmit={save}>
      <div className="pane-sec">
        <SectionHead title="租户信息" note="当前工作空间" />
        <dl className="model-kv">
          <div className="kv-row"><dt>租户名称</dt><dd>{org?.name || '--'}</dd></div>
          <div className="kv-row"><dt>租户 ID</dt><dd className="mono">{orgId || '--'}</dd></div>
          <div className="kv-row"><dt>运行模式</dt><dd>{org?.mode || '--'}</dd></div>
          <div className="kv-row"><dt>管理员</dt><dd>{isAdmin ? '是' : '否'}</dd></div>
        </dl>
      </div>

      <div className="pane-sec">
        <SectionHead title="技能与通知" note="技能存储与通知渠道" />
        {error ? <ErrorBox>设置载入失败：{error}</ErrorBox> : null}
        {loading && !settings ? <Loading text="载入通用设置…" /> : null}
        {settings ? (
          <>
            <div className="form-grid">
              <Field label="技能后端 / SKILL BACKEND" htmlFor="generalSkillBackend">
                <div className="select">
                  <select id="generalSkillBackend" value={settings.skillBackend} disabled={!isAdmin} onChange={(event) => update('skillBackend', event.target.value)}>
                    <option value="local">本地文件</option>
                    <option value="db">数据库</option>
                  </select>
                  <svg viewBox="0 0 12 12" className="chev" aria-hidden="true"><path d="m2.5 4.5 3.5 3.5 3.5-3.5" /></svg>
                </div>
              </Field>
              <Field label="通知 Webhook / WEBHOOK" htmlFor="generalWebhook">
                <input id="generalWebhook" className="inp" value={settings.notifyWebhook || ''} disabled={!isAdmin} onChange={(event) => update('notifyWebhook', event.target.value)} placeholder="https://example.com/hook（可选）" />
              </Field>
            </div>
            {msg ? <p className={`form-msg ${msg.tone}`} role="status">{msg.text}</p> : null}
            {isAdmin ? <div className="form-actions"><button className="btn primary" type="submit" disabled={!settings || saving}>{saving ? '保存中…' : '保存设置'}</button></div> : null}
          </>
        ) : null}
      </div>
    </form>
  );
}
