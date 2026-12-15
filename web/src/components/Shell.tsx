// 控制台骨架：侧边导航 + 对话工作台 / 完整页面，两种模式共用同一套面板语义
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  Check,
  ChevronLeft,
  ChevronRight,
  Download,
  FileText,
  Image as ImageIcon,
  PanelRightClose,
  Sparkles,
  X,
} from 'lucide-react';
import { api, exportUrl } from '../api';
import { useApp } from '../state';
import {
  ALL_NAV_ITEMS,
  HR_WORKBENCH_SECTIONS,
  INDUSTRY_WORKBENCH_SECTIONS,
  NAV_GROUPS,
  TabKey,
  WORKBENCH_TAB_BY_SECTION,
  isWorkbenchTab,
  useNav,
  workbenchSectionOf,
  type WorkbenchSection,
  type WorkbenchTabKey,
} from '../navigation';
import { useChat } from '../hooks/useChat';
import Timeline, { SubagentList, TeamList } from './Timeline';
import { ConfirmDialog, Modal, Popover } from './Overlay';
import { Field, ToastHost } from '../ui';
import { cls, fmtNum, initials } from '../util';
import { INDUSTRY_PROFILES, resolveIndustryProfile } from '../industry';
import type { HrSection } from './HrSidebar';
import TalentOSHome from './TalentOSHome';
import IndustryHome, { type IndustrySection } from './IndustryHome';
import SettingsView, { SettingsSidebar } from './SettingsView';
import StatusDock from './StatusDock';
import * as RadixPopover from '@radix-ui/react-popover';
import * as RadixSelect from '@radix-ui/react-select';
import * as RadixSwitch from '@radix-ui/react-switch';

import AccessPanel from '../panels/Access';
import McpPanel from '../panels/Mcp';
import GeneralPanel from '../panels/General';
import KnowledgePanel from '../panels/Knowledge';
import RecruitmentPanel from '../panels/Recruitment';
import PermissionsPanel from '../panels/Permissions';
import SkillsPanel from '../panels/Skills';
import AuditPanel from '../panels/Audit';
import StatusPanel from '../panels/Status';
import AdminPanel from '../panels/Admin';
import PlatformPanel from '../panels/Platform';

type ConfigKey = Exclude<TabKey, 'home' | WorkbenchTabKey>;

const AGENT_STATUS_LABEL: Record<string, string> = {
  idle: '待命',
  pending: '待执行',
  running: '执行中',
  waiting: '待审批',
  done: '完成',
  error: '失败',
  skipped: '跳过',
};

interface ChatCommand {
  id: string;
  label: string;
  hint: string;
  prompt: string;
}

// 招聘场景的斜杠命令：只负责把需求整理成结构化指令，具体执行仍由 Agent 判断。
const RECRUIT_COMMANDS: ChatCommand[] = [
  {
    id: 'jd',
    label: '生成岗位 JD',
    hint: '按岗位输出职责、要求与发布风险',
    prompt: '请为以下岗位生成结构化 JD，包含岗位职责、任职要求、能力项、薪酬区间参考与发布前风险提示。岗位信息：',
  },
  {
    id: 'screen',
    label: '简历筛选评分',
    hint: '按岗位关键能力打分并排序',
    prompt: '请按岗位关键能力对以下简历评分排序，输出命中项、缺失项与风险；不要直接拒绝候选人。岗位与简历：',
  },
  {
    id: 'match',
    label: '候选人岗位匹配',
    hint: '对比在招岗位给出匹配度',
    prompt: '请把以下候选人与在招岗位做匹配，给出匹配度、判断依据与能力差距。',
  },
  {
    id: 'interview',
    label: '生成面试问题',
    hint: '按专业、协作、匹配三维出题',
    prompt: '请为以下候选人生成结构化面试问题：专业能力、协作能力、岗位匹配各 2 个，问题要可验证。',
  },
  {
    id: 'invite',
    label: '撰写面试邀约',
    hint: '生成邀约邮件草稿待人工确认',
    prompt: '请为以下候选人生成面试邀约邮件草稿，包含时间、地点或会议链接、面试轮次、联系人与需携带材料。',
  },
  {
    id: 'compare',
    label: '候选人对比',
    hint: '多人评分对比与录用建议',
    prompt: '请对比以下候选人的评分、优势与风险，给出录用建议排序及理由。',
  },
  {
    id: 'pipeline',
    label: '招聘漏斗分析',
    hint: '各阶段人数、转化率与阻塞',
    prompt: '请汇总当前招聘漏斗：在招岗位、各阶段人数、转化率、阻塞点与改进建议。',
  },
  {
    id: 'talent-pool',
    label: '人才库检索',
    hint: '按条件检索并排序候选人',
    prompt: '请在人才库中检索符合以下条件的候选人，按匹配度排序并说明依据。条件：',
  },
  {
    id: 'offer',
    label: 'Offer 建议',
    hint: '结合评分与薪酬区间给出方案',
    prompt: '请基于候选人评分与岗位薪酬区间生成 Offer 建议，标注需审批的风险点。候选人：',
  },
  {
    id: 'onboarding',
    label: '入职清单',
    hint: '按材料、权限、首周安排分组',
    prompt: '请为以下入职候选人生成入职待办清单，按材料、系统权限、首周安排分组，注意保护个人信息。',
  },
  {
    id: 'report',
    label: '招聘周报',
    hint: '进展、数据、风险与下周计划',
    prompt: '请生成本周招聘周报：在招岗位进展、漏斗数据、风险问题与下周计划。',
  },
  {
    id: 'compliance',
    label: '招聘合规检查',
    hint: '检查流程与文案的合规风险',
    prompt: '请按招聘合规要求检查以下流程或文案，指出风险点并给出整改建议。内容：',
  },
];

interface ChatSkill {
  name: string;
  description: string;
}

interface ChatAttachment {
  id: string;
  kind: 'image' | 'doc';
  name: string;
  size: number;
  path: string;
  mime: string;
  preview?: string;
}

function formatBytes(size: number): string {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / 1024 / 1024).toFixed(1)} MB`;
}

interface ChatCatalogModel {
  id: string;
  name: string;
  provider: string;
  model: string;
  isDefault?: boolean;
}

interface ChatModelInfo {
  configured: boolean;
  model: ChatCatalogModel | null;
  boundModelId?: string | null;
  available: ChatCatalogModel[];
}

interface ChatProviderGroup {
  slug: string;
  label: string;
  models: ChatCatalogModel[];
}

// 模型名称里渠道商与模型常以「渠道商 · 模型」拼接，这里统一拆成两段。
function splitModelName(row?: { name?: string | null; model?: string | null; provider?: string | null } | null) {
  if (!row) return { providerLabel: '', modelLabel: '' };
  const name = row.name || row.model || '默认模型';
  const parts = name.split(' · ');
  if (parts.length > 1) {
    return { providerLabel: parts[0].trim(), modelLabel: parts.slice(1).join(' · ').trim() };
  }
  return { providerLabel: (row.provider || '').trim(), modelLabel: (row.model || name).trim() };
}

// 展示顺序：模型（渠道商），超长时由 CSS 省略。
function modelDisplayLabel(row?: { name?: string | null; model?: string | null; provider?: string | null } | null): string {
  if (!row) return '';
  const { providerLabel, modelLabel } = splitModelName(row);
  // 渠道商名自带括号时，避免出现「模型（渠道（品牌））」的双层括号。
  const providerText = providerLabel.replace(/[（）]/g, ' ').replace(/\s+/g, ' ').trim();
  if (!providerText || providerText === modelLabel) return modelLabel;
  return `${modelLabel}（${providerText}）`;
}

const PANEL_MAP: Record<ConfigKey, React.ComponentType> = {
  access: AccessPanel,
  mcp: McpPanel,
  general: GeneralPanel,
  knowledge: KnowledgePanel,
  recruitment: RecruitmentPanel,
  permissions: PermissionsPanel,
  skills: SkillsPanel,
  audit: AuditPanel,
  usage: StatusPanel,
  admin: AdminPanel,
  platform: PlatformPanel,
};

export default function Shell() {
  const {
    account,
    health,
    tenants,
    org,
    user,
    sessions,
    session,
    isAdmin,
    isPlatformAdmin,
    planMode,
    logout,
    changePassword,
    selectOrg,
    selectUser,
    selectSession,
    createSession,
    deleteSession,
    setPlanMode,
    refreshHealth,
    refreshSessions,
    refreshTenants,
    toast,
  } = useApp();

  const { tab, navigate } = useNav();
  const [accountMenuOpen, setAccountMenuOpen] = useState(false);
  const [pwdOpen, setPwdOpen] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const [convSessionsOpen, setConvSessionsOpen] = useState(() => window.innerWidth > 720);
  const [systemStatusOpen, setSystemStatusOpen] = useState(false);
  const [draftOrgId, setDraftOrgId] = useState('');
  const [draftUserId, setDraftUserId] = useState('');
  const [switchModalOpen, setSwitchModalOpen] = useState(false);
  const [industryModalOpen, setIndustryModalOpen] = useState(false);
  const [draftIndustryOrgId, setDraftIndustryOrgId] = useState('');
  const [confirmSession, setConfirmSession] = useState('');
  const [draft, setDraft] = useState('');
  const [sending, setSending] = useState(false);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);
  const imageInputRef = useRef<HTMLInputElement | null>(null);
  const docInputRef = useRef<HTMLInputElement | null>(null);
  const streamRef = useRef<HTMLDivElement | null>(null);
  const convBodyRef = useRef<HTMLDivElement | null>(null);
  const accountRef = useRef<HTMLButtonElement | null>(null);
  const exportRef = useRef<HTMLButtonElement | null>(null);
  const systemStatusRef = useRef<HTMLButtonElement | null>(null);
  const searchRef = useRef<HTMLDivElement | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [searchOpen, setSearchOpen] = useState(false);
  const [hrSidebarCollapsed, setHrSidebarCollapsed] = useState(false);
  const [homeChatOpen, setHomeChatOpen] = useState(false);
  const [talentStatusOpen, setTalentStatusOpen] = useState(false);
  const [agentsCollab, setAgentsCollab] = useState(false);
  const [chatSettingsOpen, setChatSettingsOpen] = useState(false);
  const [reasoningLevel, setReasoningLevel] = useState('Default');
  const [chatModelInfo, setChatModelInfo] = useState<ChatModelInfo | null>(null);
  const [chatModelBusy, setChatModelBusy] = useState(false);
  const [modelPickerOpen, setModelPickerOpen] = useState(false);
  const [pickerProvider, setPickerProvider] = useState('');
  const [skillOptions, setSkillOptions] = useState<ChatSkill[]>([]);
  const [selectedSkill, setSelectedSkill] = useState<ChatSkill | null>(null);
  const [addMenuOpen, setAddMenuOpen] = useState(false);
  const [addMenuView, setAddMenuView] = useState<'root' | 'skills'>('root');
  const [attachments, setAttachments] = useState<ChatAttachment[]>([]);
  const [attachBusy, setAttachBusy] = useState(false);
  const [runsOpen, setRunsOpen] = useState(false);
  const [runsTab, setRunsTab] = useState<'subagents' | 'teams'>('subagents');
  const [paletteIndex, setPaletteIndex] = useState(0);
  const [paletteDismissed, setPaletteDismissed] = useState(false);
  const [paletteTab, setPaletteTab] = useState<'all' | 'commands' | 'skills'>('all');

  const orgId = org?.orgId;
  const userId = user?.userId;
  const sessionId = session?.sessionId;
  const industry = useMemo(() => resolveIndustryProfile(org), [org]);
  const wbAllowed = useMemo<WorkbenchSection[]>(
    () => (industry.id === 'hr-shared-service' ? HR_WORKBENCH_SECTIONS : INDUSTRY_WORKBENCH_SECTIONS),
    [industry.id],
  );
  const wbSection = workbenchSectionOf(tab);
  const activeWbSection: WorkbenchSection =
    wbSection && wbAllowed.includes(wbSection) ? wbSection : 'overview';
  const isSettingsTab = tab !== 'home' && !isWorkbenchTab(tab);
  const chat = useChat(orgId, userId, sessionId, refreshSessions);
  const latestTeamSteps = useMemo(() => chat.teams[0]?.steps || [], [chat.teams]);
  const loadChatModelInfo = useCallback(async () => {
    if (!orgId) {
      setChatModelInfo(null);
      return;
    }
    try {
      setChatModelInfo((await api.currentModel(orgId)) as unknown as ChatModelInfo);
    } catch {
      setChatModelInfo(null);
    }
  }, [orgId]);

  useEffect(() => {
    void loadChatModelInfo();
  }, [loadChatModelInfo]);

  const chatModels = useMemo(() => chatModelInfo?.available || [], [chatModelInfo]);
  const providerGroups = useMemo<ChatProviderGroup[]>(() => {
    const groups = new Map<string, ChatProviderGroup>();
    for (const item of chatModels) {
      const { providerLabel } = splitModelName(item);
      const slug = item.provider || providerLabel || 'default';
      const existing = groups.get(slug);
      if (existing) {
        existing.models.push(item);
      } else {
        groups.set(slug, { slug, label: providerLabel || item.provider || '默认渠道', models: [item] });
      }
    }
    return [...groups.values()];
  }, [chatModels]);
  const activeChatModelId = chatModelInfo?.model?.id || '';
  const pickerGroup = providerGroups.find((group) => group.slug === pickerProvider) || null;
  const modelReady = chatModelInfo ? !!chatModelInfo.configured : !!health?.model.configured;
  const awaiting = chat.run?.status === 'awaiting';
  const modelLabel = chatModelInfo
    ? chatModelInfo.model
      ? modelDisplayLabel(chatModelInfo.model)
      : chatModelInfo.configured
        ? '默认模型'
        : '未配置模型'
    : modelDisplayLabel(health?.model) || '未配置模型';

  useEffect(() => {
    if (!chatSettingsOpen) return;
    setModelPickerOpen(false);
    setPickerProvider('');
  }, [chatSettingsOpen]);

  useEffect(() => {
    if (!orgId) {
      setSkillOptions([]);
      return;
    }
    let cancelled = false;
    api.skills(orgId)
      .then((rows) => {
        if (cancelled) return;
        const next = (rows as unknown as Array<Record<string, unknown>>)
          .map((row) => ({ name: String(row.name || ''), description: String(row.description || '') }))
          .filter((row) => !!row.name);
        setSkillOptions(next);
      })
      .catch(() => {
        if (!cancelled) setSkillOptions([]);
      });
    return () => {
      cancelled = true;
    };
  }, [orgId]);

  useEffect(() => {
    setSelectedSkill(null);
    setPaletteDismissed(false);
    setPaletteIndex(0);
    setAttachments([]);
    setAddMenuOpen(false);
  }, [orgId, sessionId]);

  const paletteOpen = draft.startsWith('/') && !draft.includes('\n') && !paletteDismissed;
  const paletteQuery = draft.startsWith('/') ? (draft.slice(1).split(/\s+/)[0] || '').trim().toLowerCase() : '';
  const commandMatches = useMemo(() => {
    if (!paletteQuery) return RECRUIT_COMMANDS;
    return RECRUIT_COMMANDS.filter((cmd) =>
      [cmd.id, cmd.label, cmd.hint].some((text) => text.toLowerCase().includes(paletteQuery)),
    );
  }, [paletteQuery]);
  const skillMatches = useMemo(() => {
    if (!paletteQuery) return skillOptions;
    return skillOptions.filter((skill) =>
      [skill.name, skill.description].some((text) => text.toLowerCase().includes(paletteQuery)),
    );
  }, [paletteQuery, skillOptions]);
  const visibleCommands = paletteTab === 'skills' ? [] : commandMatches;
  const visibleSkills = paletteTab === 'commands' ? [] : skillMatches;
  const paletteTotal = visibleCommands.length + visibleSkills.length;

  useEffect(() => {
    setPaletteIndex(0);
  }, [paletteQuery, paletteOpen, paletteTab]);

  useEffect(() => {
    if (!paletteOpen) setPaletteTab('all');
  }, [paletteOpen]);

  const commandRest = () => (draft.startsWith('/') ? draft.slice(1).split(/\s+/).slice(1).join(' ').trim() : '');

  const applyCommand = (cmd: ChatCommand) => {
    const rest = commandRest();
    setDraft(rest ? `${cmd.prompt}${cmd.prompt.endsWith('：') ? '' : ' '}${rest}` : cmd.prompt);
    setPaletteDismissed(false);
    requestAnimationFrame(() => {
      const el = composerRef.current;
      if (!el) return;
      el.focus();
      el.selectionStart = el.selectionEnd = el.value.length;
    });
  };

  const applySkill = (skill: ChatSkill) => {
    setSelectedSkill(skill);
    setDraft(commandRest());
    setPaletteDismissed(false);
    requestAnimationFrame(() => composerRef.current?.focus());
  };

  const pickPaletteItem = (index: number) => {
    if (index < visibleCommands.length) {
      applyCommand(visibleCommands[index]);
      return;
    }
    const skill = visibleSkills[index - visibleCommands.length];
    if (skill) applySkill(skill);
  };

  useEffect(() => {
    if (!addMenuOpen) setAddMenuView('root');
  }, [addMenuOpen]);

  const readAsDataUrl = (file: File) =>
    new Promise<string>((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ''));
      reader.onerror = () => reject(new Error('读取文件失败'));
      reader.readAsDataURL(file);
    });

  const attachFiles = async (files: FileList | null, kind: 'image' | 'doc') => {
    if (!files?.length || !orgId || !userId || !sessionId || attachBusy) return;
    const picked = Array.from(files);
    let remaining = 6 - attachments.length;
    setAttachBusy(true);
    setAddMenuOpen(false);
    try {
      for (const file of picked) {
        if (remaining <= 0) {
          toast('err', '最多添加 6 个附件');
          break;
        }
        if (file.size > 10 * 1024 * 1024) {
          toast('err', `${file.name} 超过 10MB，已跳过`);
          continue;
        }
        try {
          const dataUrl = await readAsDataUrl(file);
          const result = await api.uploadAttachment({ orgId, userId, sessionId, name: file.name, kind, dataUrl });
          setAttachments((prev) => [
            ...prev,
            {
              id: result.path,
              kind: result.kind || kind,
              name: file.name,
              size: result.size,
              path: result.path,
              mime: result.mime,
              preview: kind === 'image' ? dataUrl : undefined,
            },
          ]);
          remaining -= 1;
        } catch (err) {
          toast('err', `${file.name} 上传失败：${(err as Error).message}`);
        }
      }
    } finally {
      setAttachBusy(false);
    }
  };

  const removeAttachment = (path: string) => setAttachments((prev) => prev.filter((item) => item.path !== path));

  const modeLabel = (
    { EXPLORE: '只读探索', ASK: '每次询问', ACCEPT_EDITS: '修改免确认', DONT_ASK: '自动执行' } as Record<string, string>
  )[org?.mode || ''] || org?.mode || '修改免确认';

  const visibleGroups = useMemo(
    () =>
      NAV_GROUPS.map((group) => ({
        ...group,
        items: group.items.filter((item) => {
          if (item.key === 'recruitment' && industry.id !== 'hr-shared-service') return false;
          if (item.need === 'platform') return isPlatformAdmin;
          if (item.need === 'admin') return isAdmin;
          return true;
        }),
      })).filter((group) => group.items.length > 0),
    [isAdmin, isPlatformAdmin, industry.id],
  );
  const visibleTabs = visibleGroups.flatMap((group) => group.items);
  const searchResults = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    if (!query) return [];
    return visibleTabs
      .filter((item) => [item.label, item.title, item.desc].some((text) => text.toLowerCase().includes(query)))
      .slice(0, 6);
  }, [searchQuery, visibleTabs]);
  const current = ALL_NAV_ITEMS.find((item) => item.key === tab) || ALL_NAV_ITEMS[0];

  useEffect(() => {
    setDraftOrgId(org?.orgId || '');
    setDraftUserId(user?.userId || '');
  }, [org?.orgId, user?.userId]);

  const switchChanged = draftOrgId !== (org?.orgId || '') || draftUserId !== (user?.userId || '');
  const targetOrg = tenants.find((item) => item.orgId === draftOrgId);
  const targetUser = targetOrg?.users.find((item) => item.userId === draftUserId);
  const switchDescription = [
    draftOrgId !== (org?.orgId || '') ? `租户切换为 ${targetOrg?.name || draftOrgId}（${draftOrgId}）` : '',
    draftUserId !== (user?.userId || '') ? `操作人切换为 ${targetUser?.name || draftUserId}（${targetUser?.role || draftUserId}）` : '',
  ].filter(Boolean).join('；');

  const confirmSwitch = () => {
    if (draftOrgId !== (org?.orgId || '')) selectOrg(draftOrgId);
    if (draftUserId !== (user?.userId || '')) selectUser(draftUserId);
    setSwitchModalOpen(false);
    setAccountMenuOpen(false);
    toast('ok', '已切换租户/操作人');
  };

  const industryTarget = tenants.find((tenant) => tenant.orgId === draftIndustryOrgId);
  const industryChanged = !!industryTarget && draftIndustryOrgId !== (org?.orgId || '');

  const openIndustryModal = () => {
    setDraftIndustryOrgId(industry.orgId);
    setIndustryModalOpen(true);
  };

  const confirmIndustrySwitch = () => {
    if (!industryTarget || !industryChanged) return;
    selectOrg(industryTarget.orgId);
    setIndustryModalOpen(false);
    navigate('home');
    toast('ok', `已切换到${resolveIndustryProfile(industryTarget).name}行业模板`);
  };

  useEffect(() => {
    document.documentElement.dataset.industry = industry.id;
    document.title =
      industry.id === 'general'
        ? 'AgentScope 企业级 Agent 平台 · 多租户智能体控制台'
        : `${industry.name} · AgentScope 企业级 Agent 平台`;
    return () => {
      delete document.documentElement.dataset.industry;
    };
  }, [industry.id, industry.name]);

  const applyPrompt = useCallback((text: string) => {
    setDraft(text);
    setHomeChatOpen(true);
    window.setTimeout(() => composerRef.current?.focus(), 0);
  }, []);

  const handleSection = useCallback(
    (section: HrSection | IndustrySection) => {
      navigate(WORKBENCH_TAB_BY_SECTION[section as WorkbenchSection]);
    },
    [navigate],
  );

  useEffect(() => {
    if (isWorkbenchTab(tab)) {
      const section = workbenchSectionOf(tab);
      if (!section || !wbAllowed.includes(section)) navigate('home');
      return;
    }
    if (!visibleTabs.some((item) => item.key === tab)) navigate('home');
  }, [visibleTabs, tab, navigate, wbAllowed]);

  useEffect(() => {
    if (tab !== 'home') setHomeChatOpen(false);
  }, [tab]);

  useEffect(() => {
    const el = composerRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 148)}px`;
  }, [draft]);

  useEffect(() => {
    const el = convBodyRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [chat.messages.length, chat.run]);

  const send = async () => {
    const text = draft.trim() || (attachments.length ? '请查看附件并说明内容。' : '');
    if (!text || sending || awaiting || attachBusy) return;
    setDraft('');
    setSelectedSkill(null);
    setAttachments([]);
    setPaletteDismissed(false);
    setSending(true);
    try {
      const skillDirective = selectedSkill
        ? `请使用技能「${selectedSkill.name}」（${selectedSkill.description}）。`
        : '';
      const attachmentBlock = attachments.length
        ? `【附件】以下文件已随消息上传：\n${attachments
            .map(
              (item) =>
                `- ${item.path}（${item.kind === 'image' ? '图片' : '文档'}，${item.name}，${formatBytes(item.size)}）`,
            )
            .join('\n')}\n请先读取这些文件后再回答。\n`
        : '';
      const task = `${skillDirective}${attachmentBlock}${text}`;
      const finalText = agentsCollab
        ? `请启用多智能体协作：由你根据任务自行判断需要哪些智能体、如何分工，并调度可用智能体协同完成，不需要我指定。任务：${task}`
        : task;
      await chat.send(finalText);
    } finally {
      setSending(false);
    }
  };

  const chooseChatModel = async (modelId: string) => {
    if (!orgId || !isAdmin || chatModelBusy || modelId === activeChatModelId) return;
    setChatModelBusy(true);
    try {
      if (modelId === '__default__') {
        await api.saveOrgSettings({ orgId, clearModel: true });
      } else {
        await api.saveOrgSettings({ orgId, modelId });
      }
      await loadChatModelInfo();
      await refreshHealth();
      toast('ok', modelId === '__default__' ? '已恢复默认供应商模型' : '已切换当前对话模型');
    } catch (err) {
      toast('err', `切换模型失败：${(err as Error).message}`);
    } finally {
      setChatModelBusy(false);
    }
  };

  const decide = async (approvalId: string, decision: 'allow' | 'deny', remember: boolean) => {
    setSending(true);
    try {
      await chat.approve(approvalId, decision, remember);
    } finally {
      setSending(false);
    }
  };

  const Panel = isSettingsTab ? PANEL_MAP[tab as ConfigKey] : null;
  const settingsSidebar = isSettingsTab ? (
    <SettingsSidebar
      active={tab}
      onNavigate={navigate}
      allowed={visibleTabs.map((item) => item.key)}
      accent={industry.accent}
    />
  ) : undefined;
  const settingsView = isSettingsTab ? (
    <SettingsView active={tab}>
      <section id={`panel-${tab}`} className="panel page-panel" role="tabpanel" aria-labelledby={`tab-${tab}`}>
        {Panel ? <Panel /> : null}
      </section>
    </SettingsView>
  ) : undefined;

  return (
    <div className="console" id="consoleView" data-industry={industry.id}>
      <main className="shell" id="shell">
          <div
            className={cls(
              'home-grid',
              industry.id === 'hr-shared-service' ? 'talent-home-grid' : 'industry-home-grid',
            )}
            data-sidebar-collapsed={hrSidebarCollapsed ? 'true' : 'false'}
            data-chat-open={homeChatOpen ? 'true' : 'false'}
          >
        {industry.id === 'hr-shared-service' ? (
          <TalentOSHome
            orgId={orgId}
            section={activeWbSection as HrSection}
            collapsed={hrSidebarCollapsed}
            operatorName={user?.name}
            orgName={org?.name}
            onToggle={() => setHrSidebarCollapsed((value) => !value)}
            onSection={handleSection}
            onPrompt={applyPrompt}
            onOpenChat={() => setHomeChatOpen(true)}
            onOpenSystemStatus={() => setTalentStatusOpen(true)}
            onOpenIndustry={openIndustryModal}
            onOpenTenantPermissions={() => navigate('permissions')}
            onOpenSettings={() => navigate('general')}
            onAccountClick={() => setAccountMenuOpen(true)}
            sidebar={settingsSidebar}
            content={settingsView}
            toast={toast}
          />
        ) : (
          <IndustryHome
            industry={industry}
            mode={org?.mode}
            section={activeWbSection as IndustrySection}
            collapsed={hrSidebarCollapsed}
            operatorName={user?.name}
            orgName={org?.name}
            onToggle={() => setHrSidebarCollapsed((value) => !value)}
            onSection={handleSection}
            onPrompt={applyPrompt}
            onOpenChat={() => setHomeChatOpen(true)}
            onOpenSystemStatus={() => setTalentStatusOpen(true)}
            onOpenIndustry={openIndustryModal}
            onOpenTenantPermissions={() => navigate('permissions')}
            onOpenSettings={() => navigate('general')}
            onAccountClick={() => setAccountMenuOpen(true)}
            sidebar={settingsSidebar}
            content={settingsView}
          />
        )}
        <section className="conv" data-sessions-open={convSessionsOpen ? 'true' : 'false'} aria-label="对话">
          <div className="conv-session-rail" id="convSessionRail">
            <div className="csr-head">
              <span>对话列表</span>
              <div className="export-wrap csr-export-wrap">
                <button
                  ref={exportRef}
                  className={cls('btn ghost xs', exportOpen && 'on')}
                  id="exportBtn"
                  type="button"
                  aria-haspopup="menu"
                  aria-expanded={exportOpen}
                  disabled={!sessionId}
                  title="把当前会话导出为 Markdown 或 JSON"
                  onClick={() => setExportOpen((value) => !value)}
                >
                  <Download />
                  导出
                </button>
                <Popover open={exportOpen && !!org && !!user && !!sessionId} anchor={exportRef} label="导出格式" onClose={() => setExportOpen(false)}>
                  <a className="export-item" href={exportUrl(org?.orgId || '', user?.userId || '', sessionId || '', 'md')} download role="menuitem">
                    Markdown
                  </a>
                  <a className="export-item" href={exportUrl(org?.orgId || '', user?.userId || '', sessionId || '', 'json')} download role="menuitem">
                    JSON
                  </a>
                </Popover>
              </div>
            </div>
            <div className="csr-actions">
              <button className="btn primary xs block" type="button" onClick={() => void createSession()}>+ 新建会话</button>
            </div>
            <div className="csr-list">
              {sessions.map((row) => (
                <div key={row.sessionId} className={cls('csr-item', row.sessionId === sessionId && 'on')}>
                  <button
                    className="csr-main"
                    type="button"
                    onClick={() => selectSession(row.sessionId)}
                  >
                    <b>{row.title || '未命名会话'}</b>
                    <span className="mono">{row.updatedAt?.slice(11, 16)} · {row.sessionId}</span>
                  </button>
                  <button
                    className="csr-del"
                    type="button"
                    aria-label={`删除会话 ${row.title || row.sessionId}`}
                    onClick={() => setConfirmSession(row.sessionId)}
                  >
                    ×
                  </button>
                </div>
              ))}
            </div>
          </div>
          <header className="conv-head">
            <div className="conv-title">
              <h1 id="convTitle">{session?.title || '新会话'}</h1>
              <p className="conv-sub mono" id="convSub">
                {org?.orgId} / {user?.userId} / {sessionId || 'no session'}
              </p>
            </div>
            <div className="conv-badges">
              <button
                className={cls('btn ghost xs conv-sessions-btn', convSessionsOpen && 'on')}
                id="convSessionsBtn"
                type="button"
                aria-expanded={convSessionsOpen}
                aria-label={convSessionsOpen ? '收起对话列表' : '展开对话列表'}
                onClick={() => setConvSessionsOpen((value) => !value)}
              >
                <svg viewBox="0 0 18 18" aria-hidden="true"><rect x="3" y="3" width="12" height="12" rx="2" /><path d="M6 7h6M6 10h4" /></svg>
                会话
              </button>
              <button
                className={cls('btn ghost xs conv-runs-btn', runsOpen && 'on')}
                id="convRunsBtn"
                type="button"
                aria-expanded={runsOpen}
                aria-controls="runDrawer"
                aria-label={runsOpen ? '收起运行记录' : '展开运行记录'}
                title="子 Agent 与团队流水线记录"
                onClick={() => setRunsOpen((value) => !value)}
              >
                <Activity />
                运行记录
                {chat.subagents.length + chat.teams.length ? (
                  <em className="conv-runs-count">{chat.subagents.length + chat.teams.length}</em>
                ) : null}
              </button>
              <label className="plan-switch" id="planSwitch" title="计划模式：先产出计划，确认后再执行">
                <input
                  type="checkbox"
                  id="planToggle"
                  checked={planMode}
                  disabled={!sessionId}
                  onChange={(event) => setPlanMode(event.target.checked)}
                />
                <span className="ps-track" aria-hidden="true">
                  <span className="ps-thumb" />
                </span>
                <span className="ps-label">计划模式</span>
              </label>
              <span className="badge" id="modeBadge" title={`当前权限模式：${modeLabel}`}>{modeLabel}</span>
              <button
                className="btn neutral xs conv-close-btn"
                id="closeChatBtn"
                type="button"
                aria-label="收起对话"
                onClick={() => setHomeChatOpen(false)}
              >
                <PanelRightClose />
                收起对话
              </button>
            </div>
          </header>

          {runsOpen ? (
            <section className="run-drawer" id="runDrawer" aria-label="运行记录">
              <div className="rd-head">
                <span className="rd-title">
                  <Activity aria-hidden="true" />
                  运行记录
                </span>
                <div className="rd-tabs" role="tablist" aria-label="运行记录分类">
                  <button
                    className={cls('rd-tab', runsTab === 'subagents' && 'on')}
                    type="button"
                    role="tab"
                    aria-selected={runsTab === 'subagents'}
                    onClick={() => setRunsTab('subagents')}
                  >
                    子 Agent <em>{chat.subagents.length}</em>
                  </button>
                  <button
                    className={cls('rd-tab', runsTab === 'teams' && 'on')}
                    type="button"
                    role="tab"
                    aria-selected={runsTab === 'teams'}
                    onClick={() => setRunsTab('teams')}
                  >
                    流水线 <em>{chat.teams.length}</em>
                  </button>
                </div>
                <button
                  className="rd-close"
                  type="button"
                  aria-label="收起运行记录"
                  onClick={() => setRunsOpen(false)}
                >
                  <X />
                </button>
              </div>
              <div className="rd-body" role="tabpanel">
                {runsTab === 'subagents' ? (
                  <SubagentList runs={chat.subagents} />
                ) : (
                  <TeamList runs={chat.teams} />
                )}
              </div>
            </section>
          ) : null}

          {agentsCollab ? (
            <div className="agent-status-bar" id="agentStatusBar">
              <span className="asb-label">多智能体协作</span>
              {latestTeamSteps.length ? (
                latestTeamSteps.map((step, index) => {
                  const state = step.status || 'idle';
                  return (
                    <span className="agent-status" data-state={state} key={`${step.role}-${index}`}>
                      <i aria-hidden="true" />
                      {step.role}
                      <b>{AGENT_STATUS_LABEL[state] || state}</b>
                    </span>
                  );
                })
              ) : (
                <span className="asb-hint">
                  {chat.run?.status === 'running' ? 'AI 正在编排智能体…' : '由 AI 根据任务自行选择智能体并分工'}
                </span>
              )}
            </div>
          ) : null}

          <div className="conv-scroll" id="convScroll" ref={convBodyRef}>
          <div className="stream" id="stream" ref={streamRef} tabIndex={-1}>
            <Timeline
              messages={chat.messages}
              run={chat.run}
              plan={chat.plan}
              planMode={chat.planMode || planMode}
              onDecide={decide}
              emptyHint={sessionId ? '这个会话还没有消息，直接说要做的事即可。' : '先新建一个会话。'}
            />
          </div>
          </div>

          <div className="composer">
            {paletteOpen ? (
              <div className="cmd-palette" id="commandPalette" role="dialog" aria-label="命令与技能">
                <div className="cmd-palette-head">
                  <b>命令与技能</b>
                  <span>↑↓ 选择 · Enter 应用 · Esc 关闭</span>
                </div>
                <div className="cmd-tabs" role="tablist" aria-label="命令与技能分类">
                  <button
                    className={cls('cmd-tab', paletteTab === 'all' && 'on')}
                    type="button"
                    role="tab"
                    aria-selected={paletteTab === 'all'}
                    onClick={() => setPaletteTab('all')}
                  >
                    全部 {commandMatches.length + skillMatches.length}
                  </button>
                  <button
                    className={cls('cmd-tab', paletteTab === 'commands' && 'on')}
                    type="button"
                    role="tab"
                    aria-selected={paletteTab === 'commands'}
                    onClick={() => setPaletteTab('commands')}
                  >
                    命令 {commandMatches.length}
                  </button>
                  <button
                    className={cls('cmd-tab', paletteTab === 'skills' && 'on')}
                    type="button"
                    role="tab"
                    aria-selected={paletteTab === 'skills'}
                    onClick={() => setPaletteTab('skills')}
                  >
                    技能 {skillMatches.length}
                  </button>
                </div>
                <div className="cmd-palette-list" role="listbox" aria-label={paletteTab === 'skills' ? '技能' : '命令与技能'}>
                  {visibleCommands.length ? (
                    <div className="cmd-group" role="group" aria-labelledby="cmdGroupLabel">
                      <span className="cmd-group-title" id="cmdGroupLabel">招聘命令</span>
                      {visibleCommands.map((cmd, index) => (
                        <button
                          className={cls('cmd-item', index === paletteIndex && 'on')}
                          type="button"
                          role="option"
                          aria-selected={index === paletteIndex}
                          key={`cmd-${cmd.id}`}
                          onMouseEnter={() => setPaletteIndex(index)}
                          onClick={() => applyCommand(cmd)}
                        >
                          <span className="cmd-code">/{cmd.id}</span>
                          <span className="cmd-text">
                            <b>{cmd.label}</b>
                            <small>{cmd.hint}</small>
                          </span>
                        </button>
                      ))}
                    </div>
                  ) : null}
                  {visibleSkills.length ? (
                    <div className="cmd-group" role="group" aria-labelledby="skillGroupLabel">
                      <span className="cmd-group-title" id="skillGroupLabel">技能</span>
                      {visibleSkills.map((skill, offset) => {
                        const index = visibleCommands.length + offset;
                        return (
                          <button
                            className={cls('cmd-item', index === paletteIndex && 'on')}
                            type="button"
                            role="option"
                            aria-selected={index === paletteIndex}
                            key={`skill-${skill.name}`}
                            title={skill.description}
                            onMouseEnter={() => setPaletteIndex(index)}
                            onClick={() => applySkill(skill)}
                          >
                            <span className="cmd-code cmd-skill" aria-hidden="true"><Sparkles /></span>
                            <span className="cmd-text">
                              <b>{skill.name}</b>
                              <small>{skill.description || '租户技能'}</small>
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  ) : null}
                  {!paletteTotal ? <p className="cmd-empty">没有匹配的命令或技能</p> : null}
                </div>
              </div>
            ) : null}
            <div className="composer-box">
              {selectedSkill ? (
                <div className="composer-skill" id="composerSkill">
                  <Sparkles aria-hidden="true" />
                  <span>技能 · <b>{selectedSkill.name}</b></span>
                  <button
                    type="button"
                    aria-label={`取消技能 ${selectedSkill.name}`}
                    onClick={() => {
                      setSelectedSkill(null);
                      composerRef.current?.focus();
                    }}
                  >
                    <X />
                  </button>
                </div>
              ) : null}
              {attachments.length ? (
                <div className="composer-files" id="composerFiles">
                  {attachments.map((item) => (
                    <span className={cls('composer-file', item.kind === 'image' && 'is-image')} key={item.path}>
                      {item.kind === 'image' && item.preview ? (
                        <img src={item.preview} alt="" />
                      ) : (
                        <FileText aria-hidden="true" />
                      )}
                      <span className="cf-name" title={item.path}>{item.name}</span>
                      <span className="cf-size">{formatBytes(item.size)}</span>
                      <button
                        type="button"
                        aria-label={`移除附件 ${item.name}`}
                        onClick={() => removeAttachment(item.path)}
                      >
                        <X />
                      </button>
                    </span>
                  ))}
                </div>
              ) : null}
              <input
                ref={imageInputRef}
                type="file"
                accept="image/*"
                multiple
                hidden
                onChange={(event) => {
                  void attachFiles(event.currentTarget.files, 'image');
                  event.currentTarget.value = '';
                }}
              />
              <input
                ref={docInputRef}
                type="file"
                accept=".txt,.md,.markdown,.csv,.tsv,.json,.log,.yaml,.yml,.html,.xml"
                multiple
                hidden
                onChange={(event) => {
                  void attachFiles(event.currentTarget.files, 'doc');
                  event.currentTarget.value = '';
                }}
              />
              <label className="sr-only" htmlFor="composerInput">消息内容</label>
              <textarea
                id="composerInput"
                className="composer-input"
                rows={1}
                ref={composerRef}
                value={draft}
                disabled={!sessionId || !modelReady || awaiting || sending}
                placeholder={
                  !modelReady
                    ? '先在「模型供应商」里配置并分配模型'
                    : awaiting
                      ? '有工具调用等待审批，请先在时间线里允许或拒绝'
                      : planMode
                        ? '先产出计划，确认后再执行（Enter 发送）'
                        : '发消息或创建任务，输入 / 调命令，点 + 添加图片、文档与技能'
                }
                spellCheck={false}
                onChange={(event) => {
                  setDraft(event.target.value);
                  setPaletteDismissed(false);
                }}
                onKeyDown={(event) => {
                  if (paletteOpen) {
                    if ((event.key === 'ArrowDown' || event.key === 'ArrowUp') && paletteTotal) {
                      event.preventDefault();
                      setPaletteIndex((index) =>
                        event.key === 'ArrowDown' ? (index + 1) % paletteTotal : (index - 1 + paletteTotal) % paletteTotal,
                      );
                      return;
                    }
                    if (event.key === 'Enter' && paletteTotal) {
                      event.preventDefault();
                      pickPaletteItem(paletteIndex);
                      return;
                    }
                    if (event.key === 'Escape') {
                      event.preventDefault();
                      setPaletteDismissed(true);
                      return;
                    }
                  }
                  if (event.key === 'Enter' && !event.shiftKey) {
                    event.preventDefault();
                    void send();
                  }
                }}
              />
              <div className="composer-toolbar">
                <div className="ct-left">
                  <RadixPopover.Root
                    open={addMenuOpen}
                    onOpenChange={(next) => {
                      setAddMenuOpen(next);
                      if (!next) setAddMenuView('root');
                    }}
                  >
                    <RadixPopover.Trigger asChild>
                      <button
                        className="ct-icon"
                        id="addMenuBtn"
                        type="button"
                        aria-label="添加图片、文档或技能"
                        title="添加图片、文档或技能"
                        disabled={!sessionId || !modelReady}
                      >
                        {attachBusy ? <span className="ct-spin" aria-hidden="true" /> : '+'}
                      </button>
                    </RadixPopover.Trigger>
                    <RadixPopover.Portal>
                      <RadixPopover.Content
                        className="add-menu-popover"
                        side="top"
                        align="start"
                        sideOffset={8}
                        collisionPadding={16}
                      >
                        {addMenuView === 'root' ? (
                          <>
                            <button
                              className="add-menu-item"
                              type="button"
                              onClick={() => {
                                setAddMenuOpen(false);
                                imageInputRef.current?.click();
                              }}
                            >
                              <ImageIcon />
                              <span className="add-menu-text">
                                <b>图片</b>
                                <small>PNG / JPG / WebP，单个不超过 10MB</small>
                              </span>
                            </button>
                            <button
                              className="add-menu-item"
                              type="button"
                              onClick={() => {
                                setAddMenuOpen(false);
                                docInputRef.current?.click();
                              }}
                            >
                              <FileText />
                              <span className="add-menu-text">
                                <b>文档</b>
                                <small>文本类文件：txt / md / csv / json</small>
                              </span>
                            </button>
                            <div className="add-menu-sep" />
                            <button className="add-menu-item" type="button" onClick={() => setAddMenuView('skills')}>
                              <Sparkles />
                              <span className="add-menu-text">
                                <b>技能</b>
                                <small>指定租户技能后再发送</small>
                              </span>
                              <ChevronRight className="add-menu-chev" />
                            </button>
                            <button
                              className="add-menu-item"
                              type="button"
                              onClick={() => {
                                setAddMenuOpen(false);
                                setDraft((value) => (value.trim() ? `${value}/` : '/'));
                                setPaletteDismissed(false);
                                composerRef.current?.focus();
                              }}
                            >
                              <span className="add-menu-glyph" aria-hidden="true">/</span>
                              <span className="add-menu-text">
                                <b>命令</b>
                                <small>招聘命令与技能列表</small>
                              </span>
                              <ChevronRight className="add-menu-chev" />
                            </button>
                          </>
                        ) : (
                          <>
                            <div className="add-menu-head">
                              <button
                                className="add-menu-back"
                                type="button"
                                aria-label="返回添加菜单"
                                onClick={() => setAddMenuView('root')}
                              >
                                <ChevronLeft />
                              </button>
                              <b>选择技能</b>
                              <span>{skillOptions.length} 个</span>
                            </div>
                            <div className="add-menu-skills">
                              {skillOptions.length ? (
                                skillOptions.map((skill) => (
                                  <button
                                    className="add-skill-item"
                                    type="button"
                                    key={skill.name}
                                    title={skill.description}
                                    onClick={() => {
                                      applySkill(skill);
                                      setAddMenuOpen(false);
                                    }}
                                  >
                                    <b>{skill.name}</b>
                                    <small>{skill.description || '租户技能'}</small>
                                  </button>
                                ))
                              ) : (
                                <p className="cmd-empty">当前租户暂无技能</p>
                              )}
                            </div>
                          </>
                        )}
                      </RadixPopover.Content>
                    </RadixPopover.Portal>
                  </RadixPopover.Root>
                  <button className="ct-mode" type="button" onClick={() => navigate('permissions')} title="当前权限模式">
                    {modeLabel}
                    <svg viewBox="0 0 18 18" aria-hidden="true"><path d="m4 7 5 5 5-5" /></svg>
                  </button>
                </div>
                <div className="ct-right">
                  {sending || chat.run?.status === 'running' ? (
                    <button className="btn ghost xs" id="stopBtn" type="button" onClick={chat.stop}>停止</button>
                  ) : null}
                  <RadixPopover.Root open={chatSettingsOpen} onOpenChange={setChatSettingsOpen}>
                    <RadixPopover.Trigger asChild>
                      <button className={cls('ct-model', chatSettingsOpen && 'on')} type="button" id="modelSettingsTrigger">
                        <span>{modelLabel}</span>
                        <em>{reasoningLevel}</em>
                        <svg viewBox="0 0 18 18" aria-hidden="true"><path d="m4 7 5 5 5-5" /></svg>
                      </button>
                    </RadixPopover.Trigger>
                    <RadixPopover.Portal>
                      <RadixPopover.Content
                        className="chat-settings-popover"
                        side="top"
                        align="end"
                        sideOffset={12}
                        collisionPadding={16}
                      >
                        {modelPickerOpen ? (
                          <div className="cs-picker">
                            <div className="cs-picker-head">
                              <button
                                className="cs-picker-back"
                                type="button"
                                aria-label={pickerGroup ? '返回渠道商列表' : '返回模型设置'}
                                onClick={() => (pickerGroup ? setPickerProvider('') : setModelPickerOpen(false))}
                              >
                                <ChevronLeft />
                              </button>
                              <b>{pickerGroup ? pickerGroup.label : '选择渠道商'}</b>
                              <span className="cs-picker-count">
                                {pickerGroup ? `${pickerGroup.models.length} 个模型` : `${providerGroups.length} 个渠道商`}
                              </span>
                            </div>
                            {pickerGroup ? (
                              <div className="cs-picker-list" role="listbox" aria-label="选择模型">
                                {pickerGroup.models.map((item) => {
                                  const active = item.id === activeChatModelId;
                                  return (
                                    <button
                                      className="cs-picker-item"
                                      type="button"
                                      role="option"
                                      aria-selected={active}
                                      data-active={active ? 'true' : undefined}
                                      key={item.id}
                                      title={modelDisplayLabel(item)}
                                      disabled={chatModelBusy}
                                      onClick={() => {
                                        void chooseChatModel(item.id);
                                        setModelPickerOpen(false);
                                      }}
                                    >
                                      <span>{modelDisplayLabel(item)}</span>
                                      {active ? <Check /> : null}
                                    </button>
                                  );
                                })}
                                {!pickerGroup.models.length ? <p className="cs-select-empty">该渠道暂无可用模型</p> : null}
                              </div>
                            ) : (
                              <div className="cs-picker-list" role="listbox" aria-label="选择渠道商">
                                {providerGroups.map((group) => (
                                  <button
                                    className="cs-picker-item"
                                    type="button"
                                    role="option"
                                    aria-selected={false}
                                    key={group.slug}
                                    title={group.label}
                                    onClick={() => setPickerProvider(group.slug)}
                                  >
                                    <span>{group.label}</span>
                                    <em>{group.models.length} 个模型</em>
                                  </button>
                                ))}
                                {!providerGroups.length ? <p className="cs-select-empty">当前租户暂无可用渠道</p> : null}
                              </div>
                            )}
                            {!pickerGroup && isAdmin && chatModelInfo?.boundModelId ? (
                              <div className="cs-picker-foot">
                                <button
                                  className="cs-reset"
                                  type="button"
                                  disabled={chatModelBusy}
                                  onClick={() => {
                                    void chooseChatModel('__default__');
                                    setModelPickerOpen(false);
                                  }}
                                >
                                  恢复默认模型
                                </button>
                              </div>
                            ) : null}
                          </div>
                        ) : (
                          <>
                            <div className="cs-row" title={!isAdmin ? '只有租户管理员可以切换模型' : undefined}>
                              <span>模型</span>
                              <button
                                className="cs-select-trigger cs-model-trigger"
                                id="modelPickerTrigger"
                                type="button"
                                aria-label="选择模型"
                                aria-haspopup="listbox"
                                aria-expanded={modelPickerOpen}
                                disabled={!isAdmin || chatModelBusy || !chatModels.length}
                                title={modelLabel}
                                onClick={() => setModelPickerOpen(true)}
                              >
                                <span>{modelLabel}</span>
                                <svg viewBox="0 0 18 18" aria-hidden="true"><path d="m4 7 5 5 5-5" /></svg>
                              </button>
                            </div>
                            {!isAdmin || !chatModels.length ? (
                              <p className="cs-hint">
                                {!isAdmin
                                  ? '只有租户管理员可以在对话中切换模型。'
                                  : '当前租户暂无可用模型，请先在模型供应商中分配。'}
                              </p>
                            ) : null}
                            <div className="cs-row">
                              <span>推理等级</span>
                              <RadixSelect.Root value={reasoningLevel} onValueChange={setReasoningLevel}>
                                <RadixSelect.Trigger className="cs-select-trigger" aria-label="推理等级">
                                  <RadixSelect.Value />
                                  <RadixSelect.Icon>
                                    <svg viewBox="0 0 18 18" aria-hidden="true"><path d="m4 7 5 5 5-5" /></svg>
                                  </RadixSelect.Icon>
                                </RadixSelect.Trigger>
                                <RadixSelect.Portal>
                                  <RadixSelect.Content className="cs-select-content" position="popper" sideOffset={6}>
                                    <RadixSelect.Viewport>
                                      <RadixSelect.Item className="cs-select-item" value="Default">
                                        <RadixSelect.ItemText>Default</RadixSelect.ItemText>
                                      </RadixSelect.Item>
                                      <RadixSelect.Item className="cs-select-item" value="深度思考">
                                        <RadixSelect.ItemText>深度思考</RadixSelect.ItemText>
                                      </RadixSelect.Item>
                                    </RadixSelect.Viewport>
                                  </RadixSelect.Content>
                                </RadixSelect.Portal>
                              </RadixSelect.Root>
                            </div>
                            <div className="cs-row cs-toggle">
                              <span>多智能体协作<i className="cs-info" title="开启后由大模型自行判断需要哪些智能体、如何分工，并调度它们协同完成任务">i</i></span>
                              <RadixSwitch.Root
                                className="cs-switch"
                                id="agentCollabToggle"
                                checked={agentsCollab}
                                disabled={!sessionId || !modelReady}
                                onCheckedChange={setAgentsCollab}
                                aria-label="启用多智能体协作"
                              >
                                <RadixSwitch.Thumb className="cs-switch-thumb" />
                              </RadixSwitch.Root>
                            </div>
                          </>
                        )}
                      </RadixPopover.Content>
                    </RadixPopover.Portal>
                  </RadixPopover.Root>
                  <button
                    className="ct-send"
                    id="sendBtn"
                    type="button"
                    aria-label="发送"
                    disabled={!sessionId || !modelReady || awaiting || attachBusy || (!draft.trim() && !attachments.length)}
                    onClick={() => void send()}
                  >
                    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 19V5M6 11l6-6 6 6" /></svg>
                  </button>
                </div>
              </div>
            </div>
            <div className="turnbar" id="turnbar">
              <span
                className="run-state"
                id="runState"
                data-state={chat.run?.status || 'idle'}
              >
                <i className="dot" aria-hidden="true" />
                <span id="runStateText">
                  {chat.run ? (chat.run.status === 'running' ? '运行中' : chat.run.status === 'awaiting' ? '等待审批' : chat.run.status === 'error' ? '失败' : '完成') : '待命'}
                </span>
              </span>
              <span className="tb-item">
                <em>耗时</em>
                <b className="mono" id="tbDur">{chat.run?.durationMs ? `${chat.run.durationMs}ms` : '--'}</b>
              </span>
              <span className="tb-item tb-tokens">
                <em>TOKENS</em>
                <b className="mono" id="tbTokens">
                  {chat.run ? `${fmtNum(chat.run.usage.inputTokens)} / ${fmtNum(chat.run.usage.outputTokens)}` : '--'}
                </b>
              </span>
              <span className="tb-item tb-ctx">
                <em>CTX</em>
                <span className="meter" role="img" aria-label="上下文占用">
                  <i
                    style={{
                      width: `${
                        chat.run?.context && chat.run.context.maxTokens
                          ? Math.min(100, (chat.run.context.approxTokens / chat.run.context.maxTokens) * 100)
                          : 0
                      }%`,
                    }}
                  />
                </span>
                <b className="mono" id="tbCtx">
                  {chat.run?.context ? `${fmtNum(chat.run.context.approxTokens)} / ${fmtNum(chat.run.context.maxTokens)}` : '--'}
                </b>
              </span>
              <span className="tb-item" data-on={chat.run?.context?.compacted ? 'true' : 'false'}>
                <em>COMPACT</em>
                <b className="mono">{chat.run?.context?.compacted ? '已压缩' : '未压缩'}</b>
              </span>
            </div>
          </div>
        </section>

          </div>
      </main>

      <Modal
        open={talentStatusOpen}
        onClose={() => setTalentStatusOpen(false)}
        title="系统状态"
        description="平台运行状态的集中视图"
      >
        <StatusDock embedded health={health} mode={org?.mode} />
      </Modal>
      <Modal
        open={accountMenuOpen}
        onClose={() => setAccountMenuOpen(false)}
        title="账号"
        description={account?.email || user?.name || '当前登录账号'}
      >
        <div className="account-menu-modal">
          {account?.mustChangePassword ? <p className="account-warn">初始口令未修改</p> : null}
          <button
            className="account-item"
            type="button"
            onClick={() => {
              setAccountMenuOpen(false);
              setDraftOrgId(org?.orgId || '');
              setDraftUserId(user?.userId || '');
              setSwitchModalOpen(true);
            }}
          >
            切换角色
          </button>
          <button
            className="account-item"
            type="button"
            onClick={() => {
              setAccountMenuOpen(false);
              setPwdOpen(true);
            }}
          >
            修改口令
          </button>
          <button className="account-item danger" type="button" onClick={() => { setAccountMenuOpen(false); logout(); }}>退出登录</button>
        </div>
      </Modal>
      <Modal
        open={switchModalOpen}
        wide
        onClose={() => setSwitchModalOpen(false)}
        title="切换角色"
        description="选择要切换到的租户与操作人，切换后会清空当前会话选择。"
        footer={
          <>
            <button className="btn neutral" type="button" onClick={() => setSwitchModalOpen(false)}>取消</button>
            <button className="btn primary" type="button" disabled={!switchChanged} onClick={confirmSwitch}>确认切换</button>
          </>
        }
      >
        <div className="account-fields modal-fields">
          <label className="lab" htmlFor="orgSelect">租户 / ORG</label>
          <div className="select">
            <select
              id="orgSelect"
              value={draftOrgId}
              onChange={(event) => {
                const nextOrgId = event.target.value;
                const nextOrg = tenants.find((item) => item.orgId === nextOrgId);
                setDraftOrgId(nextOrgId);
                setDraftUserId(nextOrg?.users[0]?.userId || '');
              }}
              aria-label="选择租户"
            >
              {tenants.map((tenant) => (
                <option key={tenant.orgId} value={tenant.orgId}>{tenant.name} · {tenant.orgId}</option>
              ))}
            </select>
          </div>
          <label className="lab" htmlFor="userSelect">操作人 / OPERATOR</label>
          <div className="select">
            <select id="userSelect" value={draftUserId} onChange={(event) => setDraftUserId(event.target.value)} aria-label="选择操作人">
              {(targetOrg?.users || []).map((member) => (
                <option key={member.userId} value={member.userId}>{member.name} · {member.role}</option>
              ))}
            </select>
          </div>
          {switchChanged ? <p className="switch-note mono">{switchDescription}</p> : null}
        </div>
      </Modal>
      <Modal
        open={industryModalOpen}
        wide
        onClose={() => setIndustryModalOpen(false)}
        title="行业模板"
        description="选择要查看的垂直行业 Demo。切换行业会同步切换租户、欢迎语、快捷指令、技能与审批策略。"
        footer={
          <>
            <button className="btn neutral" type="button" onClick={() => setIndustryModalOpen(false)}>取消</button>
            <button className="btn primary" type="button" disabled={!industryChanged} onClick={confirmIndustrySwitch}>确认切换</button>
          </>
        }
      >
        <div className="industry-options" role="group" aria-label="行业模板列表">
          {INDUSTRY_PROFILES.map((profile) => (
            <button
              key={profile.orgId}
              className={cls('industry-option', draftIndustryOrgId === profile.orgId && 'on')}
              type="button"
              aria-pressed={draftIndustryOrgId === profile.orgId}
              data-industry-id={profile.id}
              onClick={() => setDraftIndustryOrgId(profile.orgId)}
            >
              <span className="industry-option-mark" style={{ background: profile.accent }} aria-hidden="true" />
              <b>{profile.name}</b>
              <span className="industry-option-desc">{profile.description}</span>
              <span className="industry-option-meta mono">{profile.orgId}</span>
            </button>
          ))}
        </div>
        <p className="switch-note">行业切换只改变 Demo 租户；“切换角色”仍只切换当前租户下的管理员 / 操作人身份。</p>
      </Modal>
      <ConfirmDialog
        open={!!confirmSession}
        onClose={() => setConfirmSession('')}
        title="删除会话"
        description="该会话的消息与运行记录会一并删除，此操作无法撤销。"
        onConfirm={() => {
          const target = confirmSession;
          setConfirmSession('');
          if (target) void deleteSession(target);
        }}
      />
      {pwdOpen ? <PasswordDialog onClose={() => setPwdOpen(false)} /> : null}
      <ToastHost />
    </div>
  );
}

function PasswordDialog({ onClose }: { onClose: () => void }) {
  const { changePassword, toast } = useApp();
  const [oldPassword, setOld] = useState('');
  const [newPassword, setNew] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError('');
    try {
      await changePassword(oldPassword, newPassword);
      toast('ok', '口令已更新');
      onClose();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal
      open
      onClose={onClose}
      title="修改口令"
      description="新口令至少 10 位，并同时包含大写字母、小写字母与数字。"
      footer={
        <>
          <button className="btn neutral" type="button" onClick={onClose}>取消</button>
          <button className="btn primary" type="submit" form="pwdForm" disabled={busy}>保存</button>
        </>
      }
    >
      <form id="pwdForm" className="form" onSubmit={submit}>
        <Field label="原口令" htmlFor="pwdOld">
          <input className="inp" id="pwdOld" type="password" value={oldPassword} onChange={(event) => setOld(event.target.value)} />
        </Field>
        <Field label="新口令" htmlFor="pwdNew">
          <input
            className="inp"
            id="pwdNew"
            type="password"
            value={newPassword}
            onChange={(event) => setNew(event.target.value)}
            title="至少 10 位，且同时包含大写、小写与数字"
          />
        </Field>
        {error ? <p className="form-err" role="alert">{error}</p> : null}
      </form>
    </Modal>
  );
}