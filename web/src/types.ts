// 与后端共享的类型定义（只放接口实际返回的字段，避免想当然）
export type Role = 'platform_admin' | 'org_admin' | 'member';

export interface Account {
  orgId: string;
  userId: string;
  name: string;
  role: Role;
  email: string;
  status: 'active' | 'disabled';
  mustChangePassword: boolean;
  lastLoginAt: string | null;
  createdAt: string;
  tokenId?: string;
  expiresAt?: string;
  isPlatformAdmin?: boolean;
}

export interface Tenant {
  orgId: string;
  name: string;
  slug?: string;
  status?: string;
  plan?: string;
  mode: string;
  users: Array<{ userId: string; name: string; role: string; email?: string; status?: string }>;
}

export interface SessionRow {
  orgId: string;
  userId: string;
  sessionId: string;
  agentId: string;
  title: string;
  status: 'idle' | 'awaiting_approval' | 'error';
  preview: string;
  planMode: boolean;
  planId: string | null;
  createdAt: string;
  updatedAt: string;
}

export interface ToolCall {
  id: string;
  name: string;
  input: string;
  state?: string;
}

export interface ToolResult {
  id: string;
  name: string;
  state: string;
  output: string;
}

export interface ApprovalRecord {
  id: string;
  status: 'pending' | 'decided';
  decision: string | null;
  remember: boolean;
  decidedAt: string | null;
  expiresAt: string;
  mode: string | null;
  toolCalls: Array<{ id: string; name: string; input?: string; target?: string; suggestedRules?: unknown[] }>;
}

export interface MessageRow {
  replyId: string;
  role: 'user' | 'assistant' | 'system';
  name: string;
  createdAt: string;
  text: string;
  toolCalls: ToolCall[];
  toolResults: ToolResult[];
  approvals?: ApprovalRecord[];
}

export interface PlanStep {
  text: string;
  done: boolean;
}

export interface Plan {
  id: string;
  title: string;
  status: string;
  content: string;
  steps: PlanStep[];
  updatedAt: string;
}

export interface SubagentRun {
  id: string;
  name: string;
  task: string;
  status: 'running' | 'done' | 'error';
  result: string;
  error: string;
  createdAt: string;
  finishedAt: string | null;
}

export interface TeamStep {
  index: number;
  role: string;
  status: string;
  elapsedMs: number;
  output?: string;
}

export interface TeamRun {
  id: string;
  team: string;
  task: string;
  status: string;
  steps: TeamStep[];
  result: string;
  error: string;
  createdAt: string;
  finishedAt: string | null;
}

export interface PermissionInfo {
  orgId: string;
  mode: string;
  modes: Array<{ id: string; label: string; description: string }>;
  toolNames: string[];
  rules: Array<{
    id: string;
    toolName: string;
    ruleContent: string | null;
    behavior: 'allow' | 'deny' | 'ask';
    source: string;
    note: string;
    createdBy: string;
    createdAt: string;
  }>;
}

export interface ModelProvider {
  id: string;
  label: string;
  baseUrl: string;
  keyEnv: string;
  extraEnv: string[];
  category?: string;
  keyDetected: boolean;
  usageApi?: string;
}

export interface ModelRow {
  id: string;
  name: string;
  provider: string;
  model: string;
  baseUrl: string;
  timeoutSeconds: number;
  maxRetries: number;
  enabled: boolean;
  isDefault: boolean;
  note: string;
  groupName: string;
  hasApiKey: boolean;
  apiKeyMasked: string;
  priceInputPerMtok: number;
  priceOutputPerMtok: number;
  assignedOrgs?: string[];
  assignedAll?: boolean;
  assignedCount?: number;
  createdAt: string;
  updatedAt: string;
}

export interface McpServer {
  id: string;
  name: string;
  url: string;
  transport: string;
  authHeader: string;
  hasAuthHeader?: boolean;
  enabled: boolean;
  builtin: boolean;
  status: 'unknown' | 'connected' | 'error';
  tools: Array<{ name: string; description: string; parameters: string[]; readOnly: boolean }>;
  lastError: string;
  lastChecked: string | null;
  createdAt: string;
}

export interface Health {
  status: string;
  version: string;
  agentscopeVersion: string;
  backends: Record<string, string>;
  checks: Record<string, boolean>;
  model: { configured: boolean; provider: string | null; name: string | null; model: string | null; total: number; offline: boolean };
  limits: Record<string, number>;
  permissionMode: string;
}

export interface UsageSummary {
  orgId: string;
  month: {
    month: string;
    requests: number;
    inputTokens: number;
    outputTokens: number;
    cost: number;
    byModel: Array<{ modelId: string; modelName: string; provider?: string; requests: number; inputTokens: number; outputTokens: number; cost: number }>;
    byProvider?: Array<{ provider: string; requests: number; inputTokens: number; outputTokens: number; cost: number }>;
  };
  daily: Array<{ day: string; requests: number; inputTokens: number; outputTokens: number; cost: number }>;
  recent: Array<{ id: string; ts: string; userId: string; sessionId: string; modelName: string; inputTokens: number; outputTokens: number; cost: number }>;
  quota: {
    monthlyTokenQuota: number;
    monthlyCostQuota: number;
    usedTokens: number;
    usedCost: number;
    tokenRemaining: number | null;
    costRemaining: number | null;
    exceeded: null | 'token' | 'cost';
  };
}

export interface CompanySetting {
  id: string;
  name: string;
  regions: string[];
  departments: string[];
}

export interface OrgNode {
  id: string;
  name: string;
  type: 'company' | 'department' | 'employee';
  children?: OrgNode[];
  regions?: string[];
  title?: string;
  email?: string;
}

export interface JobCustomField {
  id: string;
  label: string;
  type: 'text' | 'number' | 'select';
  options: string[];
  required: boolean;
  visible: boolean;
  value?: string;
}

export interface HrJob {
  job_id: string;
  title: string;
  department: string;
  level: string;
  headcount: number;
  owner: string;
  location: string;
  requirements: string;
  responsibilities: string;
  status: string;
  created_at: string;
  company?: string;
  region?: string;
  description?: string;
  explanation?: string;
  tags?: string[];
  educationMin?: string;
  educationMax?: string;
  ageMin?: number;
  ageMax?: number;
  salaryMin?: number;
  salaryMax?: number;
  experienceMin?: number;
  experienceMax?: number;
  gender?: string;
  majors?: string;
  customFields?: JobCustomField[];
  aiGenerated?: boolean;
  jdMarkdown?: string;
  archiveReason?: string;
}

export interface OrgSettings {
  orgId: string;
  planModeDefault: boolean;
  subagentEnabled: boolean;
  skillBackend: string;
  modelId: string | null;
  monthlyTokenQuota: number;
  monthlyCostQuota: number;
  notifyWebhook: string;
  configJson?: { companies?: CompanySetting[]; orgTree?: OrgNode[]; jobSettings?: import('./jobFields').JobSettings; knowledgeFiles?: KnowledgeFile[]; [key: string]: unknown };
}

// SSE 事件：后端会带上 type 与若干字段，这里保持宽松
export interface StreamEvent {
  type: string;
  [key: string]: unknown;
}

export interface HrMetric {
  label: string;
  value: string;
  hint: string;
}

export interface HrCandidate {
  resumeId: string;
  jobId: string;
  jobTitle?: string;
  name: string;
  years: number;
  education: string;
  currentCompany: string;
  skills: string;
  source: string;
  summary: string;
  status: string;
  submittedAt: string;
  matchScore: number;
  matchBasis: string;
  matchRisk: string;
  matched?: string[];
  missing?: string[];
  feedback?: Array<Record<string, unknown>>;
}

export interface KnowledgeFile {
  id: string;
  name: string;
  type: 'folder' | 'file';
  parentId: string | null;
  path: string;
  docId?: string;
  kind?: string;
  size?: number;
  createdAt: string;
}

export interface HrDocumentAsset {
  kind: string;
  ref: string;
  caption?: string;
  ocrText?: string;
}

export interface HrDocument {
  documentId: string;
  title: string;
  kind: string;
  contentHash?: string;
  chunkCount: number;
  imageCount: number;
  updatedAt: string;
  preview?: string;
  text?: string;
  images?: string[];
  assets?: HrDocumentAsset[];
}

export interface HrDocumentResult {
  documentId: string;
  title: string;
  status: string;
  reason?: string;
  chunks: number;
  images: number;
  assetChunks?: number;
  fullTextChars?: number;
  vectorStore?: string;
  ocr?: string;
  visionEmbedding?: string;
}

export interface HrOverview {
  metrics: HrMetric[];
  jobs: HrJob[];
  candidates: HrCandidate[];
  feedback: Array<Record<string, unknown>>;
  onboarding: Array<Record<string, unknown>>;
  interviews: Array<Record<string, unknown>>;
  backgrounds: Array<Record<string, unknown>>;
  talent: HrCandidate[];
}