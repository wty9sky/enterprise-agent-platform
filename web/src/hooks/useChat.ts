// 对话状态机：加载回放、发送消息、接收 SSE、处理审批续流
import { useCallback, useEffect, useRef, useState } from 'react';
import { api, streamSSE } from '../api';
import type { MessageRow, Plan, StreamEvent, SubagentRun, TeamRun, ToolCall } from '../types';

export interface LiveTool {
  id: string;
  name: string;
  input: string;
  target: string;
  state: string;
  output: string;
  elapsedMs: number | null;
}

export type LiveBlock =
  | { kind: 'text'; id: string; text: string }
  | { kind: 'tool'; tool: LiveTool }
  | { kind: 'approval'; approvalId: string; replyId: string; toolCalls: Array<{ id: string; name: string; input: string; target: string; suggestedRules?: unknown[] }>; resolved?: { decision: string; remember: boolean; learnedRules?: unknown[] } };

export interface LiveRun {
  id: string;
  blocks: LiveBlock[];
  status: 'running' | 'awaiting' | 'done' | 'error';
  usage: { inputTokens: number; outputTokens: number };
  durationMs: number | null;
  context: { messages: number; approxTokens: number; maxTokens: number; compacted: boolean } | null;
  error: string | null;
}

export function useChat(orgId: string | undefined, userId: string | undefined, sessionId: string | undefined, onFinished?: () => void) {
  const [messages, setMessages] = useState<MessageRow[]>([]);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [planMode, setPlanModeFlag] = useState(false);
  const [subagents, setSubagents] = useState<SubagentRun[]>([]);
  const [teams, setTeams] = useState<TeamRun[]>([]);
  const [run, setRun] = useState<LiveRun | null>(null);
  const [loading, setLoading] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  const loadExtras = useCallback(async () => {
    if (!orgId || !userId || !sessionId) return;
    const [planState, subs, teamRuns] = await Promise.all([
      api.planState(orgId, userId, sessionId).catch(() => ({ planMode: false, plan: null })),
      api.subagents(orgId, userId, sessionId).catch(() => []),
      api.teams(orgId, userId, sessionId).catch(() => []),
    ]);
    setPlan(planState.plan || null);
    setPlanModeFlag(!!planState.planMode);
    setSubagents(subs);
    setTeams(teamRuns);
  }, [orgId, userId, sessionId]);

  const reload = useCallback(async () => {
    if (!orgId || !userId || !sessionId) {
      setMessages([]);
      setPlan(null);
      setPlanModeFlag(false);
      setSubagents([]);
      setTeams([]);
      return;
    }
    setLoading(true);
    try {
      const rows = await api.messages(orgId, userId, sessionId);
      setMessages(rows);
      await loadExtras();
    } finally {
      setLoading(false);
    }
  }, [orgId, userId, sessionId, loadExtras]);

  useEffect(() => {
    reload();
    setRun(null);
  }, [reload]);

  const applyEvent = useCallback((event: StreamEvent) => {
    setRun((prev) => {
      const base: LiveRun = prev || {
        id: Math.random().toString(36).slice(2),
        blocks: [],
        status: 'running',
        usage: { inputTokens: 0, outputTokens: 0 },
        durationMs: null,
        context: null,
        error: null,
      };
      const next: LiveRun = { ...base, blocks: [...base.blocks] };
      const type = event.type;
      if (type === 'turn.start') {
        next.status = 'running';
      } else if (type === 'text.delta') {
        const id = String(event.blockId || 'text');
        const index = next.blocks.findIndex((block) => block.kind === 'text' && block.id === id);
        if (index >= 0) {
          const block = next.blocks[index] as { kind: 'text'; id: string; text: string };
          next.blocks[index] = { ...block, text: block.text + String(event.delta || '') };
        } else {
          next.blocks.push({ kind: 'text', id, text: String(event.delta || '') });
        }
      } else if (type === 'text.end') {
        const id = String(event.blockId || 'text');
        const index = next.blocks.findIndex((block) => block.kind === 'text' && block.id === id);
        if (index >= 0 && typeof event.text === 'string' && event.text) {
          next.blocks[index] = { kind: 'text', id, text: event.text };
        }
      } else if (type === 'tool.call.start') {
        next.blocks.push({
          kind: 'tool',
          tool: { id: String(event.toolCallId), name: String(event.name || ''), input: '', target: '', state: 'pending', output: '', elapsedMs: null },
        });
      } else if (type === 'tool.call.end' || type === 'tool.result.start') {
        const id = String(event.toolCallId);
        next.blocks = next.blocks.map((block) =>
          block.kind === 'tool' && block.tool.id === id
            ? {
                kind: 'tool',
                tool: {
                  ...block.tool,
                  name: String(event.name || block.tool.name),
                  input: String(event.input ?? block.tool.input),
                  target: String(event.target ?? block.tool.target),
                  state: type === 'tool.result.start' ? 'running' : block.tool.state,
                },
              }
            : block,
        );
      } else if (type === 'tool.result.delta') {
        const id = String(event.toolCallId);
        next.blocks = next.blocks.map((block) =>
          block.kind === 'tool' && block.tool.id === id
            ? { kind: 'tool', tool: { ...block.tool, output: block.tool.output + String(event.delta || '') } }
            : block,
        );
      } else if (type === 'tool.result.end') {
        const id = String(event.toolCallId);
        next.blocks = next.blocks.map((block) =>
          block.kind === 'tool' && block.tool.id === id
            ? {
                kind: 'tool',
                tool: {
                  ...block.tool,
                  name: String(event.name || block.tool.name),
                  state: String(event.state || 'success'),
                  output: String(event.output ?? block.tool.output),
                  elapsedMs: Number(event.elapsedMs ?? 0),
                },
              }
            : block,
        );
      } else if (type === 'model.usage') {
        next.usage = {
          inputTokens: next.usage.inputTokens + Number(event.inputTokens || 0),
          outputTokens: next.usage.outputTokens + Number(event.outputTokens || 0),
        };
      } else if (type === 'approval.required') {
        next.status = 'awaiting';
        next.blocks.push({
          kind: 'approval',
          approvalId: String(event.approvalId),
          replyId: String(event.replyId),
          toolCalls: ((event.toolCalls as Array<Record<string, unknown>>) || []).map((call) => ({
            id: String(call.id || ''),
            name: String(call.name || ''),
            input: String(call.input || ''),
            target: String(call.target || ''),
            suggestedRules: call.suggestedRules as unknown[] | undefined,
          })),
        });
      } else if (type === 'approval.resolved') {
        const id = String(event.approvalId);
        next.blocks = next.blocks.map((block) =>
          block.kind === 'approval' && block.approvalId === id
            ? {
                ...block,
                resolved: {
                  decision: String(event.decision),
                  remember: !!event.remember,
                  learnedRules: event.learnedRules as unknown[],
                },
              }
            : block,
        );
        next.status = 'running';
      } else if (type === 'turn.end') {
        next.status = String(event.status) === 'awaiting_approval' ? 'awaiting' : String(event.status) === 'error' ? 'error' : 'done';
        next.durationMs = Number(event.durationMs || 0);
        next.context = (event.context as LiveRun['context']) || null;
        next.usage = (event.usage as LiveRun['usage']) || next.usage;
      } else if (type === 'error') {
        next.status = 'error';
        next.error = String(event.message || '未知错误');
      }
      return next;
    });
  }, []);

  const send = useCallback(
    async (message: string) => {
      if (!orgId || !userId || !sessionId || !message.trim()) return;
      setRun({
        id: Math.random().toString(36).slice(2),
        blocks: [],
        status: 'running',
        usage: { inputTokens: 0, outputTokens: 0 },
        durationMs: null,
        context: null,
        error: null,
      });
      const controller = new AbortController();
      abortRef.current = controller;
      try {
        await streamSSE(
          '/api/agent/chat',
          { orgId, userId, sessionId, agentId: 'default', message },
          applyEvent,
          controller.signal,
        );
      } catch (error) {
        setRun((prev) => (prev ? { ...prev, status: 'error', error: (error as Error).message } : prev));
      } finally {
        abortRef.current = null;
        await reload();
        onFinished?.();
      }
    },
    [orgId, userId, sessionId, applyEvent, reload, onFinished],
  );

  const approve = useCallback(
    async (approvalId: string, decision: 'allow' | 'deny', remember: boolean) => {
      if (!orgId || !userId || !sessionId) return;
      const controller = new AbortController();
      abortRef.current = controller;
      try {
        await streamSSE(
          '/api/agent/approve',
          { orgId, userId, sessionId, approvalId, decision, remember },
          applyEvent,
          controller.signal,
        );
      } catch (error) {
        setRun((prev) => (prev ? { ...prev, status: 'error', error: (error as Error).message } : prev));
      } finally {
        abortRef.current = null;
        await reload();
        onFinished?.();
      }
    },
    [orgId, userId, sessionId, applyEvent, reload, onFinished],
  );

  const stop = useCallback(() => {
    abortRef.current?.abort();
    setRun((prev) => (prev ? { ...prev, status: 'done' } : prev));
  }, []);

  return {
    messages,
    plan,
    planMode,
    subagents,
    teams,
    run,
    loading,
    send,
    approve,
    stop,
    reload,
  };
}

export function findToolCall(message: MessageRow, id: string): ToolCall | undefined {
  return message.toolCalls.find((call) => call.id === id);
}