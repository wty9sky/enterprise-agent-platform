// 对话时间线：复用上一版 DOM（.msg / .tool / .appr / .plan-card / .subagents），保证视觉一致
import React, { useMemo, useState } from 'react';
import type { MessageRow, Plan, SubagentRun, TeamRun } from '../types';
import { cls, fmtMs, prettyJSON, relTime, renderMarkdown, truncate } from '../util';
import type { LiveRun, LiveTool } from '../hooks/useChat';

const TOOL_LABEL: Record<string, string> = {
  success: '成功',
  error: '失败',
  denied: '已拒绝',
  running: '执行中',
  pending: '待执行',
  interrupted: '已中断',
};

function ToolCard({ tool }: { tool: LiveTool }) {
  const [open, setOpen] = useState(tool.state === 'denied' || tool.state === 'error');
  const state = tool.state || 'pending';
  return (
    <article className={cls('tool', open && 'open')} data-state={state} data-tool-id={tool.id}>
      <div className="tool-head">
        <button
          className="tool-toggle"
          type="button"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          <span className="tool-chev" aria-hidden="true">{open ? '−' : '+'}</span>
          <span className="tool-name">{tool.name || 'tool'}</span>
          <span className={cls('tool-badge', state)}>{TOOL_LABEL[state] || state}</span>
        </button>
        <span className="tool-dur mono">{tool.elapsedMs ? fmtMs(tool.elapsedMs) : '--'}</span>
      </div>
      {tool.target ? <div className="tool-target" title={tool.target}>{tool.target}</div> : null}
      <div className="tool-body">
        <div className="tool-body-in">
          <div className="tool-ev">
            <div className="kv">
              <span className="kv-k">入参</span>
              <pre className="kv-v in">{tool.input ? prettyJSON(tool.input) : '—'}</pre>
            </div>
            <div className="kv">
              <span className="kv-k">输出</span>
              <div className="kv-v-wrap">
                <pre className="kv-v out">{tool.output ? truncate(tool.output, 6000) : '—'}</pre>
              </div>
            </div>
            <div className="tool-foot">
              <span className="foot-id mono">{tool.id.slice(0, 16)}</span>
              <span className="foot-st mono">{TOOL_LABEL[state] || state}</span>
            </div>
          </div>
        </div>
      </div>
    </article>
  );
}

export function ApprovalCard({
  approvalId,
  toolCalls,
  resolved,
  onDecide,
  mode,
  record,
}: {
  approvalId: string;
  toolCalls: Array<{ id: string; name: string; input?: string; target?: string; suggestedRules?: unknown[] }>;
  resolved?: { decision: string; remember: boolean };
  onDecide?: (decision: 'allow' | 'deny', remember: boolean) => void;
  mode?: string | null;
  record?: boolean;
}) {
  const [remember, setRemember] = useState(true);
  const [busy, setBusy] = useState(false);
  return (
    <section className="appr" data-approval-id={approvalId}>
      <div className="appr-hatch" aria-hidden="true" />
      <div className="appr-head">
        <span className="appr-kicker">{record ? '审批记录 · 待处理' : 'HUMAN DECISION REQUIRED'}</span>
        <span className="appr-time" />
      </div>
      <div className="appr-body">
        <p className="appr-lead">
          Agent 请求执行 <b>{toolCalls.length}</b> 个工具调用
        </p>
        {record ? (
          <div className="al-row">
            <span><span className="k">状态</span>pending</span>
            <span><span className="k">模式</span>{mode || '--'}</span>
            <span><span className="k">决定</span>--</span>
          </div>
        ) : null}
        <div className="appr-tools">
          {toolCalls.map((call, index) => (
            <div className="atool" key={call.id}>
              <div className="atool-head">
                <span className="atool-idx">{String(index + 1).padStart(2, '0')}</span>
                <span className="atool-name">{call.name}</span>
              </div>
              {call.target ? <div className="atool-target">{call.target}</div> : null}
              <pre className="atool-input">{call.input ? prettyJSON(call.input) : '（无参数）'}</pre>
              {Array.isArray(call.suggestedRules) && call.suggestedRules.length ? (
                <div className="suggest">
                  <span>建议规则</span>
                  {call.suggestedRules.map((rule, ruleIndex) => {
                    const item = rule as Record<string, string>;
                    return (
                      <span className="rule-chip" key={ruleIndex}>
                        <b>{item.toolName || call.name}</b>
                        {item.ruleContent ? ` · ${item.ruleContent}` : ' · 全部'} · {item.behavior || 'allow'}
                      </span>
                    );
                  })}
                </div>
              ) : null}
            </div>
          ))}
        </div>
        <div className="appr-meta">
          <span><span className="k">审批号</span> {approvalId}</span>
        </div>
        {resolved ? (
          <div className={cls('resolved', resolved.decision === 'allow' ? 'allow' : 'reject')}>
            <span className="verdict">{resolved.decision === 'allow' ? 'ALLOWED' : 'REJECTED'}</span>
            <span>{resolved.decision === 'allow' ? '已允许执行这一批工具调用' : '已拒绝，本轮不会执行这些工具调用'}</span>
          </div>
        ) : (
          <div className="appr-actions" role="group" aria-label="审批操作">
            <button
              className="btn allow"
              type="button"
              data-decision="allow"
              disabled={busy}
              onClick={() => {
                setBusy(true);
                onDecide?.('allow', remember);
              }}
            >
              允许执行
            </button>
            <button
              className="btn reject"
              type="button"
              data-decision="deny"
              disabled={busy}
              onClick={() => {
                setBusy(true);
                onDecide?.('deny', remember);
              }}
            >
              拒绝
            </button>
            <label className="remember">
              <input
                type="checkbox"
                className="remember-box"
                checked={remember}
                onChange={(event) => setRemember(event.target.checked)}
              />
              记住这条规则（下次自动放行）
            </label>
          </div>
        )}
      </div>
    </section>
  );
}

export function PlanCard({ plan }: { plan: Plan }) {
  return (
    <div className="plan-card" data-plan={plan.id}>
      <div className="plan-head">
        <div>
          <span className="plan-kicker">PLAN</span>
          <div className="plan-title">{plan.title || '未命名计划'}</div>
        </div>
        <div className="plan-head-side">
          <span className="plan-status" data-status={plan.status}>
            {plan.status === 'done' ? '已完成' : plan.status === 'active' ? '进行中' : '草稿'}
          </span>
        </div>
      </div>
      {plan.content ? (
        <div className="plan-content md" dangerouslySetInnerHTML={{ __html: renderMarkdown(plan.content) }} />
      ) : (
        <div className="plan-empty">计划还没有正文</div>
      )}
      {plan.steps?.length ? (
        <div className="plan-steps">
          {plan.steps.map((step, index) => (
            <div className={cls('plan-step', step.done && 'done')} key={index}>
              <span aria-hidden="true">{step.done ? '✓' : '○'}</span>
              <span>{step.text}</span>
            </div>
          ))}
        </div>
      ) : null}
      <div className="plan-foot">
        <span className="mono">{plan.id}</span>
        <span className="mono">更新 {relTime(plan.updatedAt)}</span>
      </div>
    </div>
  );
}

export function SubagentList({ runs }: { runs: SubagentRun[] }) {
  return (
    <div className="sa-list">
      {runs.length === 0 ? (
        <div className="sa-empty">暂无子 Agent 运行记录</div>
      ) : (
        runs.map((run) => (
          <div className="sa-item" key={run.id}>
            <div className="sa-item-head">
              <span className="sa-name">{run.name}</span>
              <span className={cls('sa-status', run.status)}>{run.status}</span>
              <span className="sa-time mono">{relTime(run.createdAt)}</span>
            </div>
            <div className="sa-task">{truncate(run.task, 140)}</div>
            {run.result ? <div className="sa-result">{truncate(run.result, 900)}</div> : null}
            {run.error ? <div className="sa-result err">{run.error}</div> : null}
          </div>
        ))
      )}
    </div>
  );
}

export function TeamList({ runs }: { runs: TeamRun[] }) {
  return (
    <div className="sa-list">
      {runs.length === 0 ? (
        <div className="sa-empty">暂无团队运行记录</div>
      ) : (
        runs.map((run) => (
          <div className="sa-item" key={run.id}>
            <div className="sa-item-head">
              <span className="sa-name">{run.team}</span>
              <span className={cls('sa-status', run.status)}>{run.status}</span>
              <span className="sa-time mono">{relTime(run.createdAt)}</span>
            </div>
            <div className="sa-task">{truncate(run.task, 140)}</div>
            <table className="tm-steps">
              <thead>
                <tr>
                  <th>#</th>
                  <th>角色</th>
                  <th>状态</th>
                  <th>耗时</th>
                </tr>
              </thead>
              <tbody>
                {run.steps.map((step) => (
                  <tr key={step.index}>
                    <td className="mono">{step.index}</td>
                    <td>{step.role}</td>
                    <td>{step.status}</td>
                    <td className="mono">{fmtMs(step.elapsedMs)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))
      )}
    </div>
  );
}

function MessageView({
  message,
  onDecide,
}: {
  message: MessageRow;
  onDecide: (approvalId: string, decision: 'allow' | 'deny', remember: boolean) => void;
}) {
  const results = useMemo(() => new Map(message.toolResults.map((result) => [result.id, result])), [message.toolResults]);
  if (message.role === 'user') {
    return (
      <article className="msg msg-user">
        <span className="msg-node" aria-hidden="true" />
        <header className="msg-head">
          <span className="role">USER</span>
          <span className="who">{message.name}</span>
          <time className="msg-time">{message.createdAt?.slice(11, 16)}</time>
        </header>
        <div className="msg-body">
          <div className="user-text">{message.text}</div>
        </div>
      </article>
    );
  }
  return (
    <article className="msg msg-agent">
      <span className="msg-node" aria-hidden="true" />
      <header className="msg-head">
        <span className="role">AGENT</span>
        <span className="who">{message.name}</span>
        <time className="msg-time">{message.createdAt?.slice(11, 16)}</time>
      </header>
      <div className="msg-body">
        <div className="run-flow">
          {message.text ? <div className="md" dangerouslySetInnerHTML={{ __html: renderMarkdown(message.text) }} /> : null}
          {message.toolCalls.map((call) => {
            const result = results.get(call.id);
            return (
              <ToolCard
                key={call.id}
                tool={{
                  id: call.id,
                  name: call.name,
                  input: call.input,
                  target: '',
                  state: result?.state || 'pending',
                  output: result?.output || '',
                  elapsedMs: null,
                }}
              />
            );
          })}
          {(message.approvals || []).map((approval) => (
            <ApprovalCard
              key={approval.id}
              approvalId={approval.id}
              toolCalls={approval.toolCalls}
              mode={approval.mode}
              record={approval.status === 'pending'}
              resolved={
                approval.status === 'decided' && approval.decision
                  ? { decision: approval.decision, remember: approval.remember }
                  : undefined
              }
              onDecide={
                approval.status === 'pending'
                  ? (decision, remember) => onDecide(approval.id, decision, remember)
                  : undefined
              }
            />
          ))}
        </div>
      </div>
    </article>
  );
}

export default function Timeline({
  messages,
  run,
  plan,
  planMode,
  onDecide,
  emptyHint,
}: {
  messages: MessageRow[];
  run: LiveRun | null;
  plan: Plan | null;
  planMode: boolean;
  onDecide: (approvalId: string, decision: 'allow' | 'deny', remember: boolean) => void;
  emptyHint?: string;
}) {
  return (
    <>
      <div className="plan-slot">{planMode && plan ? <PlanCard plan={plan} /> : null}</div>
      <div className="stream-inner" id="streamInner">
        {messages.length === 0 && !run ? <div className="tl-empty">{emptyHint || '还没有消息'}</div> : null}
        {messages.map((message, index) => (
          <MessageView key={`${message.replyId}-${index}`} message={message} onDecide={onDecide} />
        ))}
        {run ? (
          <article className="msg msg-agent live">
            <span className="msg-node" aria-hidden="true" />
            <header className="msg-head">
              <span className="role">AGENT</span>
              <span className="who">harness</span>
              <time className="msg-time">
                {run.status === 'running' ? '运行中' : run.status === 'awaiting' ? '等待审批' : run.status === 'error' ? '失败' : '完成'}
              </time>
            </header>
            <div className="msg-body">
              <div className="run-flow">
                {run.blocks.map((block, index) => {
                  if (block.kind === 'text') {
                    return (
                      <div
                        key={`${block.id}-${index}`}
                        className="md"
                        dangerouslySetInnerHTML={{ __html: renderMarkdown(block.text) }}
                      />
                    );
                  }
                  if (block.kind === 'tool') {
                    return <ToolCard key={block.tool.id} tool={block.tool} />;
                  }
                  return (
                    <ApprovalCard
                      key={block.approvalId}
                      approvalId={block.approvalId}
                      toolCalls={block.toolCalls}
                      resolved={block.resolved}
                      onDecide={
                        block.resolved ? undefined : (decision, remember) => onDecide(block.approvalId, decision, remember)
                      }
                    />
                  );
                })}
                {run.status === 'error' && run.error ? <div className="pane-err">{run.error}</div> : null}
              </div>
            </div>
          </article>
        ) : null}
      </div>
    </>
  );
}