// 权限面板：模式分段控件 + 规则表 + 新增规则（仅组织管理员）
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../api';
import { useApp } from '../state';
import type { PermissionInfo } from '../types';
import { Empty, ErrorBox, Field, Loading, SectionHead } from '../ui';
import { cls, ruleText } from '../util';
import '../styles/panels-b.css';

const BEHAVIORS = ['allow', 'deny', 'ask'] as const;
type Behavior = (typeof BEHAVIORS)[number];

const DEC_CLS: Record<string, string> = { allow: 'dec-allow', deny: 'dec-deny', ask: 'dec-ask' };
const TOOL_NAME_RE = /^[A-Za-z_][A-Za-z0-9_.-]*$/;

function IconChev() {
  return (
    <svg viewBox="0 0 12 12" className="chev" aria-hidden="true">
      <path d="m2.5 4.5 3.5 3.5 3.5-3.5" />
    </svg>
  );
}

function IconTrash() {
  return (
    <svg viewBox="0 0 16 16" className="ic" aria-hidden="true">
      <path d="M3 5h10M6.5 5V3.5h3V5M4.5 5l.6 7h5.8l.6-7" />
    </svg>
  );
}

export default function PermissionsPanel() {
  const { org, isAdmin, toast } = useApp();
  const orgId = org?.orgId || '';

  const [perm, setPerm] = useState<PermissionInfo | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [modeBusy, setModeBusy] = useState(false);

  // 新增规则表单
  const [tool, setTool] = useState('');
  const [customTool, setCustomTool] = useState('');
  const [ruleContent, setRuleContent] = useState('');
  const [behavior, setBehavior] = useState<Behavior>('allow');
  const [note, setNote] = useState('');
  const [formErr, setFormErr] = useState('');
  const [submitting, setSubmitting] = useState(false);

  // 删除按钮的两段式确认（首次点击armed，再点一次才删）
  const [armedId, setArmedId] = useState('');
  const armTimer = useRef<number>(0);
  const seq = useRef(0);

  const load = useCallback(async (id: string) => {
    const ticket = ++seq.current;
    setLoading(true);
    setError('');
    try {
      const data = await api.permissions(id);
      if (ticket !== seq.current) return;
      setPerm(data);
      setTool((current) => (current && data.toolNames.includes(current) ? current : data.toolNames[0] || '__custom'));
    } catch (err) {
      if (ticket !== seq.current) return;
      setPerm(null);
      setError((err as Error).message);
    } finally {
      if (ticket === seq.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!orgId) {
      setPerm(null);
      setLoading(false);
      return;
    }
    void load(orgId);
    return () => {
      // 切租户时让在途请求作废
      seq.current += 1;
    };
  }, [orgId, load]);

  const switchMode = async (mode: string) => {
    if (!orgId || !perm || modeBusy || mode === perm.mode) return;
    if (!isAdmin) return;
    setModeBusy(true);
    try {
      const next = await api.setMode(orgId, mode);
      // PUT /api/permissions 只回 mode/modes/rules，tools 清单要保留旧值，否则下拉会空
      setPerm((prev) =>
        prev
          ? {
              ...prev,
              ...next,
              toolNames: Array.isArray(next.toolNames) && next.toolNames.length ? next.toolNames : prev.toolNames,
            }
          : next,
      );
      toast('ok', `权限模式已切换到 ${next.mode}`);
    } catch (err) {
      toast('err', `切换权限模式失败：${(err as Error).message}`);
    } finally {
      setModeBusy(false);
    }
  };

  const disarm = () => {
    window.clearTimeout(armTimer.current);
    setArmedId('');
  };

  const removeRule = async (ruleId: string, toolName: string) => {
    if (!orgId) return;
    disarm();
    try {
      await api.deleteRule(orgId, ruleId);
      setPerm((prev) => (prev ? { ...prev, rules: prev.rules.filter((item) => item.id !== ruleId) } : prev));
      toast('ok', `已删除 ${toolName} 的规则`);
    } catch (err) {
      toast('err', `删除规则失败：${(err as Error).message}`);
    }
  };

  const submitRule = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!isAdmin || !orgId) return;
    setFormErr('');
    const custom = tool === '__custom';
    const toolName = (custom ? customTool : tool).trim();
    if (!toolName) {
      setFormErr('工具名不能为空。');
      return;
    }
    if (!TOOL_NAME_RE.test(toolName)) {
      setFormErr('工具名只能包含字母、数字、下划线、点与连字符。');
      return;
    }
    setSubmitting(true);
    try {
      await api.addRule({
        orgId,
        toolName,
        ruleContent: ruleContent.trim() || null,
        behavior,
        ...(note.trim() ? { note: note.trim() } : {}),
      });
      const fresh = await api.permissions(orgId);
      setPerm(fresh);
      setRuleContent('');
      setNote('');
      setCustomTool('');
      toast('ok', `已添加 ${toolName} 的 ${behavior} 规则`);
    } catch (err) {
      setFormErr(`添加失败：${(err as Error).message}`);
    } finally {
      setSubmitting(false);
    }
  };

  const rules = perm?.rules || [];

  return (
    <>
      <div className="pane-sec">
        <SectionHead title="权限模式" note={perm ? perm.mode : '--'} />
        {loading && !perm ? (
          <Loading text="载入权限策略…" />
        ) : error ? (
          <ErrorBox>
            权限策略载入失败：{error}
            <div>
              <button className="btn neutral sm" type="button" onClick={() => void load(orgId)}>
                重试
              </button>
            </div>
          </ErrorBox>
        ) : (
          <>
            <div
              className="seg"
              id="modeSeg"
              role="radiogroup"
              aria-label="权限模式"
              aria-busy={modeBusy}
              data-readonly={isAdmin ? undefined : 'true'}
            >
              {(perm?.modes || []).map((mode) => (
                <button
                  key={mode.id}
                  className={cls('seg-btn', perm?.mode === mode.id && 'on')}
                  type="button"
                  role="radio"
                  aria-checked={perm?.mode === mode.id}
                  disabled={!isAdmin || modeBusy}
                  title={
                    isAdmin
                      ? mode.description || mode.label
                      : '只读：只有组织管理员可以切换权限模式'
                  }
                  onClick={() => void switchMode(mode.id)}
                >
                  {mode.label || mode.id}
                </button>
              ))}
            </div>
          </>
        )}
      </div>

      <div className="pane-sec">
        <SectionHead title="许可规则" note={`${rules.length} 条`} />
        {loading && !perm ? (
          <Loading text="载入规则…" />
        ) : !rules.length ? (
          <Empty>{error ? '规则不可用' : '没有自定义规则'}</Empty>
        ) : (
          <table className="rtab">
            <thead>
              <tr>
                <th>工具</th>
                <th>规则</th>
                <th>行为</th>
                <th>来源</th>
                <th aria-label="操作" />
              </tr>
            </thead>
            <tbody>
              {rules.map((rule) => (
                <tr key={rule.id}>
                  <td className="c-tool" title={rule.toolName}>
                    {rule.toolName}
                  </td>
                  <td className={cls('c-rule', !rule.ruleContent && 'none')} title={ruleText(rule)}>
                    {ruleText(rule)}
                  </td>
                  <td>
                    <span className={cls('dec', DEC_CLS[rule.behavior] || 'dec-none')} title={rule.behavior}>
                      {rule.behavior}
                    </span>
                  </td>
                  <td className="c-src" title={`${rule.source || '--'} · ${rule.note || ''}`}>
                    {rule.source || '--'}
                  </td>
                  <td className="c-act">
                    {isAdmin ? (
                      <button
                        className={cls('sdel', armedId === rule.id && 'armed')}
                        type="button"
                        aria-label={`删除规则 ${rule.toolName}`}
                        title={armedId === rule.id ? '再点一次确认删除' : '删除规则'}
                        onClick={() => {
                          if (armedId === rule.id) {
                            void removeRule(rule.id, rule.toolName);
                            return;
                          }
                          setArmedId(rule.id);
                          window.clearTimeout(armTimer.current);
                          armTimer.current = window.setTimeout(() => setArmedId(''), 3200);
                        }}
                      >
                        {armedId === rule.id ? '确认' : <IconTrash />}
                      </button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {isAdmin ? (
        <form className="pane-sec form" autoComplete="off" onSubmit={submitRule}>
          <SectionHead title="新增规则" />
          <Field label="工具 / TOOL" htmlFor="ruleTool">
            <div className="select">
              <select id="ruleTool" value={tool} onChange={(event) => setTool(event.target.value)}>
                {(perm?.toolNames || []).map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
                <option value="__custom">自定义工具…</option>
              </select>
              <IconChev />
            </div>
          </Field>
          {tool === '__custom' ? (
            <Field label="自定义工具名" htmlFor="ruleToolCustom">
              <input
                className="inp mono"
                id="ruleToolCustom"
                value={customTool}
                spellCheck={false}
                placeholder="例如 Deploy"
                title="字母、数字、下划线、点与连字符，例如 Deploy"
                onChange={(event) => setCustomTool(event.target.value)}
              />
            </Field>
          ) : null}
          <Field label="匹配内容 / CONTENT（可空）" htmlFor="ruleContent">
            <input
              className="inp mono"
              id="ruleContent"
              value={ruleContent}
              spellCheck={false}
              placeholder="留空 = 整个工具"
              title="留空表示整条工具级规则"
              onChange={(event) => setRuleContent(event.target.value)}
            />
          </Field>
          <div className="field">
            <span className="lab">行为 / BEHAVIOR</span>
            <div className="seg seg-sm" role="radiogroup" aria-label="规则行为">
              {BEHAVIORS.map((value) => (
                <button
                  key={value}
                  className={cls('seg-btn', behavior === value && 'on')}
                  type="button"
                  role="radio"
                  aria-checked={behavior === value}
                  onClick={() => setBehavior(value)}
                >
                  {value}
                </button>
              ))}
            </div>
          </div>
          <Field label="备注 / NOTE" htmlFor="ruleNote">
            <input
              className="inp"
              id="ruleNote"
              value={note}
              placeholder="为什么加这条规则"
              onChange={(event) => setNote(event.target.value)}
            />
          </Field>
          {formErr ? (
            <p className="form-err" role="alert">
              {formErr}
            </p>
          ) : null}
          <button className="btn neutral block" type="submit" disabled={submitting}>
            {submitting ? '添加中…' : '添加规则'}
          </button>
        </form>
      ) : null}
    </>
  );
}