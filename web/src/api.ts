// 统一的接口客户端：Cookie 会话 + CSRF + 401 处理 + JSON 解析
import type { StreamEvent } from './types';

export class ApiError extends Error {
  status: number;
  code?: string;
  constructor(message: string, status: number, code?: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

let csrfToken = '';
let unauthorizedHandler: (() => void) | null = null;

export function setCsrfToken(token: string) {
  csrfToken = token || '';
}

export function onUnauthorized(handler: () => void) {
  unauthorizedHandler = handler;
}

function readCookie(name: string): string {
  const match = document.cookie.match(new RegExp('(?:^|; )' + name + '=([^;]*)'));
  return match ? decodeURIComponent(match[1]) : '';
}

export function currentCsrf(): string {
  return csrfToken || readCookie('ap_csrf');
}

async function parseError(response: Response): Promise<ApiError> {
  let detail = `HTTP ${response.status}`;
  let code: string | undefined;
  try {
    const body = await response.json();
    detail = body.detail || body.message || detail;
    code = body.kind;
  } catch {
    /* 非 JSON 响应保持默认文案 */
  }
  return new ApiError(detail, response.status, code);
}

export async function request<T>(path: string, init: RequestInit & { raw?: boolean } = {}): Promise<T> {
  const method = (init.method || 'GET').toUpperCase();
  const headers = new Headers(init.headers || {});
  if (!headers.has('content-type') && init.body && !(init.body instanceof FormData)) {
    headers.set('content-type', 'application/json');
  }
  if (method !== 'GET' && method !== 'HEAD') {
    headers.set('X-CSRF-Token', currentCsrf());
  }
  const response = await fetch(path, { ...init, method, headers, credentials: 'same-origin' });
  if (response.status === 401) {
    unauthorizedHandler?.();
  }
  if (!response.ok) throw await parseError(response);
  if (init.raw) return response as unknown as T;
  if (response.status === 204) return undefined as T;
  const text = await response.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

export function get<T>(path: string, params?: Record<string, string | number | undefined | null>): Promise<T> {
  const url = new URL(path, window.location.origin);
  Object.entries(params || {}).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') url.searchParams.set(key, String(value));
  });
  return request<T>(url.pathname + url.search);
}

export function post<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) });
}

export function put<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, { method: 'PUT', body: body === undefined ? undefined : JSON.stringify(body) });
}

export function patch<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, { method: 'PATCH', body: body === undefined ? undefined : JSON.stringify(body) });
}

export function del<T>(path: string, params?: Record<string, string | number | undefined | null>): Promise<T> {
  const url = new URL(path, window.location.origin);
  Object.entries(params || {}).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') url.searchParams.set(key, String(value));
  });
  return request<T>(url.pathname + url.search, { method: 'DELETE' });
}

/**
 * SSE 流式读取：后端每条 `data: {...}`，心跳是注释行。
 * 返回的 Promise 在流结束后 resolve，异常会抛出（中止除外）。
 */
export async function streamSSE(
  path: string,
  body: unknown,
  onEvent: (event: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(path, {
    method: 'POST',
    headers: { 'content-type': 'application/json', accept: 'text/event-stream', 'X-CSRF-Token': currentCsrf() },
    body: JSON.stringify(body),
    signal,
    credentials: 'same-origin',
  });
  if (response.status === 401) unauthorizedHandler?.();
  if (!response.ok) throw await parseError(response);
  const reader = response.body?.getReader();
  if (!reader) throw new ApiError('当前浏览器不支持流式响应', 0);
  const decoder = new TextDecoder();
  let buffer = '';
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let index = buffer.indexOf('\n\n');
      while (index >= 0) {
        const chunk = buffer.slice(0, index);
        buffer = buffer.slice(index + 2);
        const line = chunk.split('\n').find((item) => item.startsWith('data: '));
        if (line) {
          try {
            onEvent(JSON.parse(line.slice(6)) as StreamEvent);
          } catch {
            /* 单条事件解析失败不影响后续 */
          }
        }
        index = buffer.indexOf('\n\n');
      }
    }
  } finally {
    reader.releaseLock();
  }
}

// ---- 业务接口（按模块分组，页面只依赖这里） ----
export const api = {
  health: () => get<import('./types').Health>('/api/health'),
  session: () =>
    get<{ authenticated: boolean; csrfToken: string; account?: import('./types').Account }>('/api/auth/session'),
  login: (email: string, password: string) =>
    post<{ authenticated: boolean; csrfToken: string; account: import('./types').Account }>('/api/auth/login', { email, password }),
  register: (payload: { orgName: string; slug: string; email: string; password: string; displayName: string }) =>
    post<{ authenticated: boolean; csrfToken: string; account: import('./types').Account }>('/api/auth/register', payload),
  join: (payload: { code: string; email: string; password: string; displayName: string }) =>
    post<{ authenticated: boolean; csrfToken: string; account: import('./types').Account }>('/api/auth/join', payload),
  logout: () => post<{ ok: boolean }>('/api/auth/logout'),
  changePassword: (oldPassword: string, newPassword: string) =>
    post<{ ok: boolean }>('/api/auth/password', { oldPassword, newPassword }),
  accounts: (orgId?: string) => get<Array<Record<string, unknown>>>('/api/auth/accounts', { orgId }),
  createAccount: (payload: Record<string, unknown>) => post<Record<string, unknown>>('/api/auth/accounts', payload),
  updateAccount: (userId: string, payload: Record<string, unknown>, orgId?: string) =>
    patch<Record<string, unknown>>(`/api/auth/accounts/${encodeURIComponent(userId)}?orgId=${orgId || ''}`, payload),
  invites: (orgId?: string) => get<Array<Record<string, unknown>>>('/api/auth/invites', { orgId }),
  createInvite: (payload: Record<string, unknown>) => post<Record<string, unknown>>('/api/auth/invites', payload),

  tenants: () => get<import('./types').Tenant[]>('/api/tenants'),
  sessions: (orgId: string, userId: string) => get<import('./types').SessionRow[]>('/api/sessions', { orgId, userId }),
  createSession: (payload: Record<string, unknown>) => post<import('./types').SessionRow>('/api/sessions', payload),
  deleteSession: (orgId: string, userId: string, sessionId: string) =>
    del<{ deleted: boolean }>('/api/sessions', { orgId, userId, sessionId }),
  messages: (orgId: string, userId: string, sessionId: string) =>
    get<import('./types').MessageRow[]>('/api/sessions/messages', { orgId, userId, sessionId }),
  planState: (orgId: string, userId: string, sessionId: string) =>
    get<{ planMode: boolean; plan: import('./types').Plan | null }>('/api/sessions/plan', { orgId, userId, sessionId }),
  setPlanMode: (payload: Record<string, unknown>) => post<Record<string, unknown>>('/api/sessions/plan-mode', payload),
  subagents: (orgId: string, userId: string, sessionId: string) =>
    get<import('./types').SubagentRun[]>('/api/sessions/subagents', { orgId, userId, sessionId }),
  teams: (orgId: string, userId: string, sessionId: string) =>
    get<import('./types').TeamRun[]>('/api/sessions/teams', { orgId, userId, sessionId }),
  teamSpecs: (orgId: string, userId: string) =>
    get<Array<{ name: string; description: string; roles: string[] }>>('/api/teams', { orgId, userId }),
  chat: (payload: Record<string, unknown>) => post<unknown>('/api/agent/chat', payload),
  approvals: (orgId: string, userId?: string) => get<Array<Record<string, unknown>>>('/api/approvals', { orgId, userId }),

  permissions: (orgId: string) => get<import('./types').PermissionInfo>('/api/permissions', { orgId }),
  setMode: (orgId: string, mode: string) => put<import('./types').PermissionInfo>('/api/permissions', { orgId, mode }),
  addRule: (payload: Record<string, unknown>) => post<Record<string, unknown>>('/api/permissions/rules', payload),
  deleteRule: (orgId: string, ruleId: string) => del<{ deleted: boolean }>('/api/permissions/rules', { orgId, ruleId }),

  skills: (orgId: string) => get<Array<Record<string, unknown>>>('/api/skills', { orgId }),
  createSkill: (payload: Record<string, unknown>) => post<Record<string, unknown>>('/api/skills', payload),
  deleteSkill: (orgId: string, name: string) => del<{ deleted: boolean }>('/api/skills', { orgId, name }),
  uploadAttachment: (payload: {
    orgId: string;
    userId: string;
    sessionId: string;
    name: string;
    kind: 'image' | 'doc';
    dataUrl: string;
  }) => post<{ path: string; name: string; size: number; kind: 'image' | 'doc'; mime: string }>('/api/attachments', payload),

  audit: (orgId: string, limit = 100, offset = 0) =>
    get<Array<Record<string, unknown>>>('/api/audit', { orgId, limit, offset }),
  metrics: (orgId: string) => get<Record<string, unknown>>('/api/metrics', { orgId }),
  usage: (orgId: string, days = 30) => get<import('./types').UsageSummary>('/api/admin/usage', { orgId, days }),

  mcp: (orgId: string) => get<import('./types').McpServer[]>('/api/mcp', { orgId }),
  addMcp: (payload: Record<string, unknown>) => post<Record<string, unknown>>('/api/mcp', payload),
  testMcp: (orgId: string, id: string) => post<Record<string, unknown>>(`/api/mcp/${encodeURIComponent(id)}/test?orgId=${orgId}`),
  deleteMcp: (orgId: string, id: string) => del<{ deleted: boolean }>('/api/mcp', { orgId, id }),

  models: () => get<import('./types').ModelRow[]>('/api/admin/models'),
  modelApiKey: (modelId: string) =>
    get<{ apiKey: string }>(`/api/admin/models/${encodeURIComponent(modelId)}/api-key`),
  createModel: (payload: Record<string, unknown>) => post<import('./types').ModelRow>('/api/admin/models', payload),
  updateModel: (id: string, payload: Record<string, unknown>) =>
    put<import('./types').ModelRow>(`/api/admin/models/${encodeURIComponent(id)}`, payload),
  deleteModel: (id: string) => del<{ deleted: boolean }>(`/api/admin/models/${id}`),
  testModel: (id: string) => post<Record<string, unknown>>(`/api/admin/models/${encodeURIComponent(id)}/test`),
  setDefaultModel: (id: string) => post<import('./types').ModelRow>(`/api/admin/models/${encodeURIComponent(id)}/default`),
  assignModel: (id: string, payload: Record<string, unknown>) =>
    put<Record<string, unknown>>(`/api/admin/models/${encodeURIComponent(id)}/assignments`, payload),
  modelCatalog: (orgId: string) => get<Array<{ id: string; name: string }>>('/api/models/catalog', { orgId }),
  currentModel: (orgId: string) => get<Record<string, unknown>>('/api/models/current', { orgId }),
  modelProviders: () => get<import('./types').ModelProvider[]>('/api/admin/model-providers'),
  providerUsage: (payload: { provider: string; usageApi?: string; apiKey?: string }) =>
    post<{ provider: string; data: unknown; error?: string }>('/api/admin/usage/provider', payload),
  discoverModels: (payload: { provider: string; baseUrl: string; apiKey?: string }) =>
    post<{ models: string[]; error?: string }>('/api/admin/models/discover', payload),

  overview: () => get<Record<string, unknown>>('/api/admin/overview'),
  orgs: () => get<Array<Record<string, unknown>>>('/api/admin/orgs'),
  createOrg: (payload: Record<string, unknown>) => post<Record<string, unknown>>('/api/admin/orgs', payload),
  updateOrg: (orgId: string, payload: Record<string, unknown>) =>
    patch<Record<string, unknown>>(`/api/admin/orgs/${encodeURIComponent(orgId)}`, payload),
  orgSettings: (orgId: string) => get<import('./types').OrgSettings>('/api/admin/org-settings', { orgId }),
  saveOrgSettings: (payload: Record<string, unknown>) => put<import('./types').OrgSettings>('/api/admin/org-settings', payload),

  embeddings: () => get<Array<Record<string, unknown>>>('/api/admin/embeddings'),
  createEmbedding: (payload: Record<string, unknown>) => post<Record<string, unknown>>('/api/admin/embeddings', payload),
  deleteEmbedding: (id: string) => del<{ deleted: boolean }>(`/api/admin/embeddings/${id}`),
  setDefaultEmbedding: (id: string) => post<Record<string, unknown>>(`/api/admin/embeddings/${id}/default`),
  knowledgeStats: (orgId: string) => get<Record<string, unknown>>('/api/admin/knowledge/stats', { orgId }),
  reindexKnowledge: (orgId: string) => post<Record<string, unknown>>(`/api/admin/knowledge/reindex?orgId=${orgId}`),
  searchKnowledge: (orgId: string, q: string, limit = 5) =>
    get<Record<string, unknown>>('/api/admin/knowledge/search', { orgId, q, limit }),
  knowledgeVersions: (orgId: string, docId: string) =>
    get<Record<string, unknown>>('/api/admin/knowledge/versions', { orgId, docId }),
  knowledgeSnapshot: (orgId: string, docId: string, asOf: string) =>
    get<Record<string, unknown>>('/api/admin/knowledge/snapshot', { orgId, docId, asOf }),
  knowledgeRollback: (orgId: string, docId: string, targetVersion: number, reason = '') =>
    post<Record<string, unknown>>(
      `/api/admin/knowledge/rollback?orgId=${orgId}&docId=${encodeURIComponent(docId)}`,
      { targetVersion, reason },
    ),
  knowledgeEvents: (orgId: string, limit = 20) =>
    get<Array<Record<string, unknown>>>('/api/admin/knowledge/events', { orgId, limit }),
  knowledgeMaintenance: (orgId: string, retentionDays = 30) =>
    post<Record<string, unknown>>(
      `/api/admin/knowledge/maintenance?orgId=${orgId}&retentionDays=${retentionDays}`,
    ),

  workspaceTree: (orgId: string, userId: string, maxDepth = 2) =>
    get<{ root: string; entries: Array<{ path: string; type: string; size: number; modifiedAt: number }> }>(
      '/api/workspace/tree',
      { orgId, userId, maxDepth },
    ),
  workspaceFile: (orgId: string, userId: string, path: string) =>
    get<{ path: string; content: string; size: number }>('/api/workspace/file', { orgId, userId, path }),
  agentMemory: (orgId: string, userId: string, agentId = 'default') =>
    get<{ agentId: string; content: string; size: number; updatedAt: number | null; limit: number }>(
      '/api/agents/memory',
      { orgId, userId, agentId },
    ),
  saveAgentMemory: (payload: Record<string, unknown>) => put<Record<string, unknown>>('/api/agents/memory', payload),

  hrOverview: (orgId: string) => get<import('./types').HrOverview>('/api/hr/overview', { orgId }),
  hrJobs: (orgId: string) => get<import('./types').HrJob[]>('/api/hr/jobs', { orgId }),
  createJob: (payload: Record<string, unknown>) => post<import('./types').HrJob>('/api/hr/jobs', payload),
  updateJob: (jobId: string, payload: Record<string, unknown>) =>
    put<import('./types').HrJob>(`/api/hr/jobs/${encodeURIComponent(jobId)}`, payload),
  deleteJob: (orgId: string, jobId: string) =>
    del<{ deleted: boolean }>(`/api/hr/jobs/${encodeURIComponent(jobId)}`, { orgId }),
  generateJobDraft: (payload: {
    orgId: string;
    title: string;
    requirement?: string;
    company?: string;
    department?: string;
    useHistory?: boolean;
  }) => post<Record<string, unknown>>('/api/hr/jobs/generate', payload),
  updateCandidateStatus: (orgId: string, resumeId: string, status: string) =>
    put<Record<string, unknown>>(
      `/api/hr/candidates/${encodeURIComponent(resumeId)}/status?orgId=${encodeURIComponent(orgId)}`,
      { status },
    ),
  rescoreCandidate: (orgId: string, resumeId: string) =>
    post<import('./types').HrCandidate>(
      `/api/hr/candidates/${encodeURIComponent(resumeId)}/rescore?orgId=${encodeURIComponent(orgId)}`,
    ),
  hrCandidate: (orgId: string, candidateId: string) =>
    get<import('./types').HrCandidate>('/api/hr/candidate', { orgId, candidateId }),
  hrInviteDraft: (payload: Record<string, unknown>) =>
    post<{ markdown: string }>('/api/hr/invite-draft', payload),
  hrAction: (payload: Record<string, unknown>) => post<Record<string, unknown>>('/api/hr/actions', payload),
  hrDocuments: (orgId: string) => get<import('./types').HrDocument[]>('/api/hr/documents', { orgId }),
  hrDocumentDetail: (orgId: string, documentId: string) =>
    get<import('./types').HrDocument>('/api/hr/documents/' + encodeURIComponent(documentId), { orgId }),
  hrDocumentImport: (payload: Record<string, unknown>) =>
    post<import('./types').HrDocumentResult>('/api/hr/documents', payload),
  hrDocumentSearch: (payload: Record<string, unknown>) =>
    post<{ hits: Array<{ documentId: string; chunkNo: number; content: string; score: number }>; mode: string }>(
      '/api/hr/documents/search',
      payload,
    ),
  hrDocumentVersions: (orgId: string, documentId: string) =>
    get<Record<string, unknown>>(
      `/api/hr/documents/${encodeURIComponent(documentId)}/versions`, { orgId },
    ),
  hrDocumentSnapshot: (orgId: string, documentId: string, asOf: string) =>
    get<Record<string, unknown>>(
      `/api/hr/documents/${encodeURIComponent(documentId)}/snapshot`, { orgId, asOf },
    ),
  hrDocumentRollback: (orgId: string, documentId: string, targetVersion: number, reason = '') =>
    post<Record<string, unknown>>(
      `/api/hr/documents/${encodeURIComponent(documentId)}/rollback?orgId=${orgId}`,
      { targetVersion, reason },
    ),
  hrDocumentDelete: (orgId: string, documentId: string) =>
    del<{ deleted: boolean }>(
      `/api/hr/documents/${encodeURIComponent(documentId)}`, { orgId },
    ),
  hrDocumentRename: (orgId: string, documentId: string, title: string) =>
    post<import('./types').HrDocumentResult>(
      `/api/hr/documents/${encodeURIComponent(documentId)}/rename?orgId=${orgId}`,
      { title },
    ),
};

export function exportUrl(orgId: string, userId: string, sessionId: string, format: 'md' | 'json'): string {
  const params = new URLSearchParams({ orgId, userId, sessionId, format });
  return `/api/sessions/export?${params.toString()}`;
}