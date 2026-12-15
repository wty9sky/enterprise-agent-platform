// 审计面板：事件过滤 chips + 表格 + 行展开详情 + 加载更多 + 导出 CSV
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../api';
import { useApp } from '../state';
import { Empty, ErrorBox, Loading, SectionHead } from '../ui';
import { cls, fmtMs } from '../util';

const PAGE = 100;

interface AuditRow {
  id: string;
  ts: string;
  userId: string;
  sessionId: string;
  agentId: string;
  event: string;
  toolName: string;
  action: string;
  target: string;
  decision: string;
  stage: string;
  ok: boolean | null;
  elapsedMs: number | null;
  detail: string;
}

const EVENT_FILTERS: Array<{ id: string; label: string; match: (row: AuditRow) => boolean }> = [
  { id: 'all', label: '全部', match: () => true },
  { id: 'tool', label: '工具', match: (row) => row.event === 'tool.result' || row.event === 'tool.sql' },
  { id: 'perm', label: '权限', match: (row) => row.event === 'permission.deny' || row.event === 'permission.ask' },
  { id: 'approval', label: '审批', match: (row) => row.event === 'approval.allow' || row.event === 'approval.deny' },
  { id: 'turn', label: '轮次', match: (row) => row.event === 'turn.end' },
];

const EVENT_LABEL: Record<string, string> = {
  'tool.result': '工具结果',
  'tool.sql': 'SQL 查询',
  'permission.deny': '权限拒绝',
  'permission.ask': '权限询问',
  'approval.allow': '审批放行',
  'approval.deny': '审批拒绝',
  'skill.save': '技能保存',
  'turn.end': '轮次结束',
  'plan.mode': '计划模式',
  'subagent.finish': '子任务完成',
  'subagent.error': '子任务失败',
  'turn.start': '轮次开始',
  'memory.write': '记忆写入',
  'auth.login': '登录',
  'auth.logout': '登出',
  'auth.register': '注册',
  'auth.join': '受邀加入',
  'auth.password': '改口令',
  'admin.create_account': '新增账号',
  'admin.update_account': '账号变更',
  'admin.create_invite': '生成邀请码',
  'admin.save_rule': '新增规则',
  'admin.delete_rule': '删除规则',
  'admin.org_settings': '租户设置',
  'admin.create_org': '新建租户',
};

const DEC_CLS: Record<string, string> = { allow: 'dec-allow', deny: 'dec-deny', ask: 'dec-ask' };

const str = (value: unknown): string => (value === null || value === undefined ? '' : String(value));

function toRow(raw: Record<string, unknown>): AuditRow {
  return {
    id: str(raw.id),
    ts: str(raw.ts),
    userId: str(raw.userId),
    sessionId: str(raw.sessionId),
    agentId: str(raw.agentId),
    event: str(raw.event),
    toolName: str(raw.toolName),
    action: str(raw.action),
    target: str(raw.target),
    decision: str(raw.decision),
    stage: str(raw.stage),
    ok: raw.ok === null || raw.ok === undefined ? null : !!raw.ok,
    elapsedMs: raw.elapsedMs === null || raw.elapsedMs === undefined ? null : Number(raw.elapsedMs),
    detail: str(raw.detail),
  };
}

function clock(iso: string): string {
  if (!iso) return '--';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleTimeString('zh-CN', { hour12: false });
}

function stamp(iso: string): string {
  if (!iso) return '--';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString('zh-CN', { hour12: false });
}

function eventClass(event: string): string {
  if (/deny|error/.test(event)) return 'evt-err';
  if (/allow/.test(event)) return 'evt-ok';
  if (/permission/.test(event)) return 'evt-perm';
  return '';
}

export default function AuditPanel() {
  const { org, toast } = useApp();
  const orgId = org?.orgId || '';

  const [rows, setRows] = useState<AuditRow[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [done, setDone] = useState(false);
  const [filter, setFilter] = useState('all');
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const seq = useRef(0);

  const load = useCallback(
    async (id: string, reset: boolean) => {
      const ticket = reset ? ++seq.current : seq.current;
      setLoading(true);
      setError('');
      try {
        const offset = reset ? 0 : rows.length;
        const page = await api.audit(id, PAGE, offset);
        if (ticket !== seq.current) return;
        const fresh = page.map(toRow);
        setRows((prev) => (reset ? fresh : prev.concat(fresh)));
        setDone(fresh.length < PAGE);
      } catch (err) {
        if (ticket !== seq.current) return;
        if (reset) setRows([]);
        setError((err as Error).message);
        toast('err', `审计载入失败：${(err as Error).message}`);
      } finally {
        if (ticket === seq.current) setLoading(false);
      }
    },
    [rows.length, toast],
  );

  // 换租户时整体重置并从第一页开始
  useEffect(() => {
    seq.current += 1;
    setRows([]);
    setExpanded({});
    setDone(false);
    setFilter('all');
    if (!orgId) return;
    void load(orgId, true);
    // 只对租户变化做出反应，load 的依赖变化由「加载更多」手动触发
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orgId]);

  const active = EVENT_FILTERS.find((item) => item.id === filter) || EVENT_FILTERS[0];
  const visible = rows.filter(active.match);

  return (
    <div className="pane-sec">
      <SectionHead
        title="审计事件"
        note={done ? `${visible.length} 条` : `${visible.length} / 已加载 ${rows.length}`}
      />
      <div className="chips" role="group" aria-label="事件过滤">
        {EVENT_FILTERS.map((item) => (
          <button
            key={item.id}
            className={cls('chip', filter === item.id && 'on')}
            type="button"
            aria-pressed={filter === item.id}
            onClick={() => setFilter(item.id)}
          >
            {item.label}
            <span className="n">{rows.filter(item.match).length}</span>
          </button>
        ))}
        <a
          className="btn ghost sm audit-export"
          href={`/api/audit/export?orgId=${encodeURIComponent(orgId)}`}
          download
          title="导出当前租户全部审计事件为 CSV"
        >
          导出 CSV
        </a>
      </div>

      {error && !rows.length ? (
        <ErrorBox>
          审计载入失败：{error}
          <div>
            <button className="btn neutral sm" type="button" onClick={() => void load(orgId, true)}>
              重试
            </button>
          </div>
        </ErrorBox>
      ) : loading && !rows.length ? (
        <Loading text="载入审计事件…" />
      ) : !visible.length ? (
        <Empty>{rows.length ? '当前过滤条件下没有事件' : '暂无事件'}</Empty>
      ) : (
        <div className="audit-wrap" title="表格较宽，可横向滚动查看耗时与目标">
          <table className="atab atab-8">
            <thead>
              <tr>
                <th>时间</th>
                <th>事件</th>
                <th>用户</th>
                <th>工具</th>
                <th>决策</th>
                <th>阶段</th>
                <th>耗时</th>
                <th>目标</th>
              </tr>
            </thead>
            <tbody>
              {visible.map((row) => {
                const open = !!expanded[row.id];
                return (
                  <React.Fragment key={row.id}>
                    <tr
                      className="row"
                      tabIndex={0}
                      aria-expanded={open}
                      title="点击展开事件详情"
                      onClick={() => setExpanded((prev) => ({ ...prev, [row.id]: !prev[row.id] }))}
                      onKeyDown={(event) => {
                        if (event.key !== 'Enter' && event.key !== ' ') return;
                        event.preventDefault();
                        setExpanded((prev) => ({ ...prev, [row.id]: !prev[row.id] }));
                      }}
                    >
                      <td className="c-time" title={stamp(row.ts)}>
                        {clock(row.ts)}
                      </td>
                      <td className="c-evt">
                        <span className={cls('evt', eventClass(row.event))} title={row.event || ''}>
                          {EVENT_LABEL[row.event] || row.event || '--'}
                        </span>
                      </td>
                      <td className="c-user" title={row.userId || ''}>
                        {row.userId || '--'}
                      </td>
                      <td className="c-tool" title={row.toolName || ''}>
                        {row.toolName || '--'}
                      </td>
                      <td className="c-dec">
                        {row.decision ? (
                          <span className={cls('dec', DEC_CLS[row.decision] || 'dec-none')}>{row.decision}</span>
                        ) : (
                          <span className="dec dec-none">--</span>
                        )}
                      </td>
                      <td className="c-stage" title={row.stage || ''}>
                        {row.stage || '--'}
                      </td>
                      <td className="c-ms">{row.elapsedMs === null ? '--' : fmtMs(row.elapsedMs)}</td>
                      <td className="c-tgt">
                        <span className="trg-btn" title={row.target || '点击展开详情'}>
                          {row.target || '--'}
                        </span>
                      </td>
                    </tr>
                    <tr className={cls('detail', open && 'open')}>
                      <td colSpan={8}>
                        <div className="din">
                          <div className="din-line">
                            <b>event</b> {row.event || '--'} · <b>stage</b> {row.stage || '--'} · <b>ok</b>{' '}
                            {row.ok === null ? '--' : row.ok ? 'true' : 'false'}
                          </div>
                          <div className="din-line">
                            <b>session</b> {row.sessionId || '--'} · <b>user</b> {row.userId || '--'} · <b>agent</b>{' '}
                            {row.agentId || '--'}
                          </div>
                          <div className="din-line">
                            <b>action</b> {row.action || '--'} · <b>target</b> {row.target || '--'}
                          </div>
                          <div className="din-line">
                            <b>detail</b> {row.detail || '--'}
                          </div>
                        </div>
                      </td>
                    </tr>
                  </React.Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <button
        className={cls('btn ghost block', done && 'loadmore')}
        type="button"
        disabled={loading || done || !rows.length}
        title={done ? '已经到末尾' : '再取 100 条'}
        onClick={() => void load(orgId, false)}
      >
        {loading ? '载入中…' : done ? '已到末尾' : '加载更多'}
      </button>
    </div>
  );
}