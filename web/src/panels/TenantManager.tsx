// 租户管理：租户卡片、新增/编辑弹窗，以及每个租户的大模型使用权限。
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { api } from '../api';
import { useApp } from '../state';
import { Modal } from '../components/Overlay';
import type { ModelRow } from '../types';
import { INDUSTRY_PROFILES, resolveIndustryProfile } from '../industry';
import { ErrorBox, Field, Loading, SectionHead } from '../ui';
import { cls } from '../util';
import '../styles/panels-a.css';

interface TenantRow {
  orgId: string;
  name: string;
  slug: string;
  status: string;
  plan: string;
  mode: string;
  createdBy: string;
  createdAt: string;
}

interface TenantEditor {
  orgId: string;
  name: string;
  mode: string;
  status: string;
  adminEmail: string;
  adminName: string;
  editing: boolean;
}

const MODES = ['EXPLORE', 'ASK', 'DONT_ASK', 'ACCEPT_EDITS'];
const MODE_LABEL: Record<string, string> = {
  EXPLORE: '只读探索',
  ASK: '每次询问',
  DONT_ASK: '自动执行',
  ACCEPT_EDITS: '修改免确认',
};
const ORG_ID_RE = /^[a-z][a-z0-9-]{1,31}$/;
const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
const str = (value: unknown): string => (value === null || value === undefined ? '' : String(value));

function toTenant(raw: Record<string, unknown>): TenantRow {
  return {
    orgId: str(raw.orgId),
    name: str(raw.name),
    slug: str(raw.slug),
    status: str(raw.status) || 'active',
    plan: str(raw.plan) || '--',
    mode: str(raw.mode) || 'EXPLORE',
    createdBy: str(raw.createdBy) || '--',
    createdAt: str(raw.createdAt),
  };
}

function modelAllowed(model: ModelRow, orgId: string): boolean {
  return !!model.assignedAll || (Array.isArray(model.assignedOrgs) && model.assignedOrgs.includes(orgId));
}

export default function TenantManager() {
  const { isPlatformAdmin, toast, org, selectOrg } = useApp();
  const industry = resolveIndustryProfile(org);
  const [orgs, setOrgs] = useState<TenantRow[]>([]);
  const [models, setModels] = useState<ModelRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [editor, setEditor] = useState<TenantEditor | null>(null);
  const [editorErr, setEditorErr] = useState('');
  const [busy, setBusy] = useState(false);
  const [permissionOrg, setPermissionOrg] = useState<TenantRow | null>(null);
  const [permissionSelected, setPermissionSelected] = useState<Set<string>>(new Set());
  const [permissionBusy, setPermissionBusy] = useState(false);

  const load = useCallback(async () => {
    if (!isPlatformAdmin) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError('');
    const [orgRes, modelRes] = await Promise.allSettled([api.orgs(), api.models()]);
    if (orgRes.status === 'fulfilled') setOrgs((orgRes.value || []).map((row) => toTenant(row as Record<string, unknown>)));
    else {
      setOrgs([]);
      setError(`租户列表载入失败：${(orgRes.reason as Error).message}`);
    }
    if (modelRes.status === 'fulfilled') setModels(Array.isArray(modelRes.value) ? modelRes.value : []);
    setLoading(false);
  }, [isPlatformAdmin]);

  useEffect(() => {
    void load();
  }, [load]);

  const visibleOrgs = useMemo(
    () => orgs.filter((row) => row.orgId === industry.orgId || row.orgId.startsWith(`${industry.orgId}-`)),
    [orgs, industry.orgId],
  );

  const openCreate = () => {
    setEditor({ orgId: '', name: '', mode: 'EXPLORE', status: 'active', adminEmail: '', adminName: '', editing: false });
    setEditorErr('');
  };

  const openEdit = (row: TenantRow) => {
    setEditor({
      orgId: row.orgId,
      name: row.name,
      mode: row.mode,
      status: row.status,
      adminEmail: '',
      adminName: '',
      editing: true,
    });
    setEditorErr('');
  };

  const saveTenant = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!editor || busy) return;
    const orgId = editor.orgId.trim().toLowerCase();
    const name = editor.name.trim();
    if (!ORG_ID_RE.test(orgId)) return setEditorErr('租户 ID 需为 2–32 位小写字母、数字或连字符，且以字母开头。');
    if (name.length < 2) return setEditorErr('租户名称至少 2 个字符。');
    if (!editor.editing && editor.adminEmail.trim() && !EMAIL_RE.test(editor.adminEmail.trim())) {
      return setEditorErr('管理员邮箱格式不正确。');
    }
    setBusy(true);
    setEditorErr('');
    try {
      if (editor.editing) {
        await api.updateOrg(orgId, { name, mode: editor.mode, status: editor.status });
      } else {
        await api.createOrg({
          orgId,
          name,
          mode: editor.mode,
          ...(editor.adminEmail.trim() ? { adminEmail: editor.adminEmail.trim(), adminName: editor.adminName.trim() } : {}),
        });
      }
      toast('ok', editor.editing ? `租户「${name}」已更新` : `租户「${name}」已创建`);
      setEditor(null);
      await load();
    } catch (err) {
      setEditorErr(`保存失败：${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  };

  const openPermissions = (row: TenantRow) => {
    setPermissionOrg(row);
    setPermissionSelected(new Set(models.filter((model) => modelAllowed(model, row.orgId)).map((model) => model.id)));
  };

  const savePermissions = async () => {
    if (!permissionOrg || permissionBusy) return;
    const target = permissionOrg.orgId;
    setPermissionBusy(true);
    try {
      for (const model of models) {
        const desired = permissionSelected.has(model.id);
        const current = modelAllowed(model, target);
        if (desired === current) continue;
        let assignAll = !!model.assignedAll;
        let orgIds = (model.assignedOrgs || []).filter((id) => id !== '*');
        if (desired && !current) {
          if (assignAll) continue;
          orgIds = [...new Set([...orgIds, target])];
        } else if (!desired && current) {
          if (assignAll) {
            assignAll = false;
            orgIds = orgs.filter((org) => org.orgId !== target && org.orgId !== 'platform').map((org) => org.orgId);
          } else {
            orgIds = orgIds.filter((id) => id !== target);
          }
        }
        await api.assignModel(model.id, { assignAll, orgIds });
      }
      toast('ok', `已更新「${permissionOrg.name}」的大模型权限`);
      setPermissionOrg(null);
      await load();
    } catch (err) {
      toast('err', `保存权限失败：${(err as Error).message}`);
    } finally {
      setPermissionBusy(false);
    }
  };

  const allowedCount = useMemo(
    () => (orgId: string) => models.filter((model) => modelAllowed(model, orgId)).length,
    [models],
  );

  if (!isPlatformAdmin) return null;

  return (
    <>
      <div className="pane-sec">
        <div className="sec-head">
          <h2 className="sec-t">租户列表</h2>
          <div className="tenant-industry-switch">
            <span className="mono">{industry.name}</span>
            <div className="select">
              <select
                aria-label="切换行业"
                value={industry.orgId}
                onChange={(event) => {
                  const target = INDUSTRY_PROFILES.find((item) => item.orgId === event.target.value);
                  if (target) selectOrg(target.orgId);
                }}
              >
                {INDUSTRY_PROFILES.map((item) => <option value={item.orgId} key={item.id}>{item.name}</option>)}
              </select>
              <svg viewBox="0 0 12 12" className="chev" aria-hidden="true"><path d="m2.5 4.5 3.5 3.5 3.5-3.5" /></svg>
            </div>
            <button className="btn neutral sm" type="button" onClick={openCreate}>+ 新增租户</button>
          </div>
        </div>
        {error ? <ErrorBox>{error}</ErrorBox> : null}
        {loading && !visibleOrgs.length ? <Loading text="载入租户…" /> : null}
        {!loading && !visibleOrgs.length ? <div className="market-empty">当前行业暂无租户，新增一个租户开始配置权限。</div> : null}
        <div className="tenant-grid">
          {visibleOrgs.map((row) => (
            <article className={cls('tenant-card', row.status === 'disabled' && 'is-off')} key={row.orgId}>
              <div className="tc-head">
                <span className="tc-icon">{row.name.slice(0, 1).toUpperCase()}</span>
                <div className="tc-title">
                  <b>{row.name}</b>
                  <span className="mono">{row.orgId}</span>
                </div>
                <span className={cls('badge', row.status === 'active' ? 'ok' : 'gray')}>
                  {row.status === 'active' ? '启用' : '停用'}
                </span>
              </div>
              <div className="tc-meta">
                <span>权限模式 <b>{MODE_LABEL[row.mode] || row.mode}</b></span>
                <span>套餐 <b>{row.plan}</b></span>
                <span>模型 <b>{allowedCount(row.orgId)} 个</b></span>
              </div>
              <div className="tc-actions">
                <button className="btn ghost sm" type="button" onClick={() => openPermissions(row)}>模型权限</button>
                <button className="btn neutral sm" type="button" onClick={() => openEdit(row)}>编辑</button>
              </div>
            </article>
          ))}
        </div>
      </div>

      {editor ? (
        <Modal open onClose={() => setEditor(null)} title={editor.editing ? '编辑租户' : '新增租户'} description="维护租户基础信息、运行模式与管理员账号。">
          <form className="form" autoComplete="off" onSubmit={saveTenant}>
            <Field label="租户 ID / ORG ID" htmlFor="tenantOrgId">
              <input id="tenantOrgId" className="inp mono" value={editor.orgId} disabled={editor.editing} placeholder="hr-shared-service" onChange={(event) => setEditor({ ...editor, orgId: event.target.value })} />
            </Field>
            <Field label="租户名称 / NAME" htmlFor="tenantName">
              <input id="tenantName" className="inp" value={editor.name} placeholder="招聘与 HR 共享服务" onChange={(event) => setEditor({ ...editor, name: event.target.value })} />
            </Field>
            <div className="form-grid">
              <Field label="运行模式 / MODE" htmlFor="tenantMode">
                <div className="select">
                  <select id="tenantMode" value={editor.mode} onChange={(event) => setEditor({ ...editor, mode: event.target.value })}>
                    {MODES.map((mode) => <option value={mode} key={mode}>{MODE_LABEL[mode]}</option>)}
                  </select>
                  <svg viewBox="0 0 12 12" className="chev" aria-hidden="true"><path d="m2.5 4.5 3.5 3.5 3.5-3.5" /></svg>
                </div>
              </Field>
              {editor.editing ? (
                <Field label="状态 / STATUS" htmlFor="tenantStatus">
                  <div className="select">
                    <select id="tenantStatus" value={editor.status} onChange={(event) => setEditor({ ...editor, status: event.target.value })}>
                      <option value="active">启用</option>
                      <option value="disabled">停用</option>
                    </select>
                    <svg viewBox="0 0 12 12" className="chev" aria-hidden="true"><path d="m2.5 4.5 3.5 3.5 3.5-3.5" /></svg>
                  </div>
                </Field>
              ) : null}
            </div>
            {!editor.editing ? (
              <div className="form-grid">
                <Field label="管理员邮箱 / EMAIL（可选）" htmlFor="tenantAdminEmail">
                  <input id="tenantAdminEmail" className="inp mono" value={editor.adminEmail} placeholder="admin@example.com" onChange={(event) => setEditor({ ...editor, adminEmail: event.target.value })} />
                </Field>
                <Field label="管理员姓名 / NAME" htmlFor="tenantAdminName">
                  <input id="tenantAdminName" className="inp" value={editor.adminName} placeholder="管理员" onChange={(event) => setEditor({ ...editor, adminName: event.target.value })} />
                </Field>
              </div>
            ) : null}
            {editorErr ? <p className="form-msg err" role="alert">{editorErr}</p> : null}
            <div className="form-actions">
              <button className="btn neutral" type="button" onClick={() => setEditor(null)}>取消</button>
              <button className="btn primary" type="submit" disabled={busy}>{busy ? '保存中…' : '保存租户'}</button>
            </div>
          </form>
        </Modal>
      ) : null}

      {permissionOrg ? (
        <Modal open wide onClose={() => setPermissionOrg(null)} title={`大模型权限 · ${permissionOrg.name}`} description="勾选该租户可以使用的大模型。">
          <div className="tenant-model-picker">
            {models.length === 0 ? <p className="muted">暂无大模型。</p> : null}
            {models.map((model) => {
              const checked = permissionSelected.has(model.id);
              return (
                <label className={cls('tenant-model-row', checked && 'on')} key={model.id}>
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={(event) => {
                      const next = new Set(permissionSelected);
                      if (event.target.checked) next.add(model.id);
                      else next.delete(model.id);
                      setPermissionSelected(next);
                    }}
                  />
                  <span className="tm-info">
                    <b>{model.name}</b>
                    <small>{model.groupName ? `${model.groupName} · ` : ''}{model.provider} · {model.model}</small>
                  </span>
                  <span className="tm-price mono">¥{model.priceInputPerMtok || 0} / ¥{model.priceOutputPerMtok || 0}</span>
                </label>
              );
            })}
          </div>
          <div className="form-actions">
            <button className="btn neutral" type="button" onClick={() => setPermissionOrg(null)}>取消</button>
            <button className="btn primary" type="button" disabled={permissionBusy} onClick={() => void savePermissions()}>
              {permissionBusy ? '保存中…' : '保存权限'}
            </button>
          </div>
        </Modal>
      ) : null}
    </>
  );
}
