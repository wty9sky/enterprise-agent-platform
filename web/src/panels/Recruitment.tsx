// 招聘设置：岗位字段、对外显示、默认模板与自定义字段。
import React, { useEffect, useState } from 'react';
import { api } from '../api';
import { DEFAULT_JOB_SETTINGS, normalizeJobSettings, type JobSettings } from '../jobFields';
import { useApp } from '../state';
import type { JobCustomField } from '../types';
import { ErrorBox, Field, Loading, SectionHead, Switch } from '../ui';

export default function RecruitmentPanel() {
  const { org, isAdmin, toast } = useApp();
  const orgId = org?.orgId || '';
  const [config, setConfig] = useState<Record<string, unknown>>({});
  const [settings, setSettings] = useState<JobSettings>(DEFAULT_JOB_SETTINGS);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [msg, setMsg] = useState<{ tone: string; text: string } | null>(null);

  useEffect(() => {
    if (!orgId) {
      setLoading(false);
      return;
    }
    let alive = true;
    setLoading(true);
    api.orgSettings(orgId)
      .then((data) => {
        if (!alive) return;
        setConfig(data.configJson || {});
        setSettings(normalizeJobSettings(data.configJson?.jobSettings));
      })
      .catch((err) => {
        if (alive) setError((err as Error).message);
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => { alive = false; };
  }, [orgId]);

  const patchField = (index: number, patch: Partial<JobSettings['fields'][number]>) => {
    setSettings((current) => ({
      ...current,
      fields: current.fields.map((row, i) => (i === index ? { ...row, ...patch } : row)),
    }));
  };

  const patchTemplate = (key: string, value: string) => {
    setSettings((current) => ({ ...current, template: { ...current.template, [key]: value } }));
  };

  const patchCustom = (id: string, patch: Partial<JobCustomField>) => {
    setSettings((current) => ({
      ...current,
      customFields: current.customFields.map((row) => (row.id === id ? { ...row, ...patch } : row)),
    }));
  };

  const save = async () => {
    if (!orgId || saving) return;
    setSaving(true);
    setMsg(null);
    try {
      await api.saveOrgSettings({
        orgId,
        configJson: { ...config, jobSettings: settings },
      });
      setMsg({ tone: 'ok', text: '招聘设置已保存。' });
      toast('ok', '招聘设置已保存');
    } catch (err) {
      setMsg({ tone: 'err', text: `保存失败：${(err as Error).message}` });
    } finally {
      setSaving(false);
    }
  };

  return (
    <form className="general-form" autoComplete="off" onSubmit={(event) => { event.preventDefault(); void save(); }}>
      <div className="pane-sec">
        <SectionHead title="岗位字段设置" note="控制发布职位时显示的字段，以及是否对参加招聘的人可见" />
        {error ? <ErrorBox>载入失败：{error}</ErrorBox> : null}
        {loading ? <Loading text="载入招聘设置…" /> : null}
        <div className="table-wrap recruitment-fields">
          <table className="adm-tab compact">
            <thead>
              <tr><th>字段</th><th>启用</th><th>对外显示</th><th>必填</th><th>默认值</th></tr>
            </thead>
            <tbody>
              {settings.fields.map((row, index) => (
                <tr key={row.key}>
                  <td>{row.label}<small className="mono">{row.key}</small></td>
                  <td><Switch label="启用" hideLabel checked={row.enabled} disabled={!isAdmin} onChange={(enabled) => patchField(index, { enabled })} /></td>
                  <td><Switch label="对外显示" hideLabel checked={row.external} disabled={!isAdmin} onChange={(external) => patchField(index, { external })} /></td>
                  <td><Switch label="必填" hideLabel checked={row.required} disabled={!isAdmin} onChange={(required) => patchField(index, { required })} /></td>
                  <td><input className="inp" value={row.defaultValue} disabled={!isAdmin} onChange={(event) => patchField(index, { defaultValue: event.target.value })} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="pane-sec">
        <SectionHead title="自定义岗位字段" note="自定义字段会出现在发布职位弹窗中，可标记对外显示" />
        {settings.customFields.map((field) => (
          <div className="job-custom-row" key={field.id}>
            <input className="inp" value={field.label} disabled={!isAdmin} placeholder="字段名称" onChange={(event) => patchCustom(field.id, { label: event.target.value })} />
            <div className="select">
              <select value={field.type} disabled={!isAdmin} onChange={(event) => patchCustom(field.id, { type: event.target.value as JobCustomField['type'] })}>
                <option value="text">文本</option>
                <option value="number">数字</option>
                <option value="select">单选</option>
              </select>
              <svg viewBox="0 0 12 12" className="chev" aria-hidden="true"><path d="m2.5 4.5 3.5 3.5 3.5-3.5" /></svg>
            </div>
            <input
              className="inp"
              value={field.options.join('，')}
              disabled={!isAdmin}
              placeholder={field.type === 'select' ? '选项，用逗号分隔' : '默认值（可选）'}
              onChange={(event) => patchCustom(field.id, { options: event.target.value.split(/[,，]/).map((item) => item.trim()).filter(Boolean), value: event.target.value })}
            />
            <Switch label="必填" hideLabel checked={field.required} disabled={!isAdmin} onChange={(required) => patchCustom(field.id, { required })} />
            <Switch label="对外显示" hideLabel checked={field.visible} disabled={!isAdmin} onChange={(visible) => patchCustom(field.id, { visible })} />
            {isAdmin ? <button type="button" className="btn ghost xs" onClick={() => setSettings((current) => ({ ...current, customFields: current.customFields.filter((row) => row.id !== field.id) }))}>删除</button> : null}
          </div>
        ))}
        {isAdmin ? (
          <button
            type="button"
            className="btn neutral sm"
            onClick={() => setSettings((current) => ({
              ...current,
              customFields: [
                ...current.customFields,
                { id: `cf-${Date.now()}-${current.customFields.length}`, label: '', type: 'text', options: [], required: false, visible: false, value: '' },
              ],
            }))}
          >
            + 添加自定义字段
          </button>
        ) : null}
      </div>

      <div className="pane-sec">
        <SectionHead title="岗位层级设置" note="发布与编辑职位时可选的层级，用逗号分隔" />
        <Field label="层级选项" htmlFor="jobLevels">
          <input
            id="jobLevels"
            className="inp"
            value={settings.levels.join('，')}
            disabled={!isAdmin}
            placeholder="P4，P5，P6，P7，P8"
            onChange={(event) => setSettings((current) => ({
              ...current,
              levels: event.target.value.split(/[,，]/).map((item) => item.trim()).filter(Boolean),
            }))}
          />
        </Field>
      </div>

      <div className="pane-sec">
        <SectionHead title="默认模板设置" note="发布职位时自动填充；AI 生成会覆盖对应内容" />
        <div className="form-grid job-grid">
          {settings.fields.map((row) => (
            <Field key={row.key} label={row.label} htmlFor={`tpl-${row.key}`}>
              <input id={`tpl-${row.key}`} className="inp" value={settings.template[row.key] || ''} disabled={!isAdmin} onChange={(event) => patchTemplate(row.key, event.target.value)} />
            </Field>
          ))}
        </div>
        {msg ? <p className={`form-msg ${msg.tone}`} role="status">{msg.text}</p> : null}
        {isAdmin ? <div className="form-actions"><button className="btn primary" type="submit" disabled={loading || saving}>{saving ? '保存中…' : '保存招聘设置'}</button></div> : null}
      </div>
    </form>
  );
}
