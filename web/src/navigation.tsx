// 控制台导航：URL hash 作为唯一真相；首页是对话，其余配置统一收在「设置」下
import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';

// 工作台模块使用独立的 hash 路由（#/wb-xxx），与设置子页互不覆盖。
export type WorkbenchSection =
  | 'overview'
  | 'jobs'
  | 'resumes'
  | 'interviews'
  | 'onboarding'
  | 'talent'
  | 'company'
  | 'knowledge'
  | 'tools'
  | 'skills'
  | 'approval';

export type WorkbenchTabKey = `wb-${WorkbenchSection}`;

export type TabKey =
  | 'home'
  | 'access'
  | 'permissions'
  | 'skills'
  | 'audit'
  | 'usage'
  | 'admin'
  | 'platform'
  | 'mcp'
  | 'general'
  | 'recruitment'
  | 'knowledge'
  | WorkbenchTabKey;

export interface NavItem {
  key: TabKey;
  label: string;
  title: string;
  desc: string;
  need?: 'admin' | 'platform';
}

export interface NavGroup {
  label: string;
  items: NavItem[];
}

export const NAV_GROUPS: NavGroup[] = [
  {
    label: '',
    items: [{ key: 'home', label: '工作台', title: '工作台', desc: '一个干净的对话空间：左侧是会话，右侧是当前任务。' }],
  },
  {
    label: '设置',
    items: [
      { key: 'general', label: '通用设置', title: '通用设置', desc: '管理租户偏好、运行方式与基础配置。' },
      { key: 'recruitment', label: '招聘设置', title: '招聘设置', desc: '岗位字段、对外显示与默认模板。' },
      { key: 'access', label: '模型管理', title: '模型管理', desc: '查看模型接入状态并管理本租户使用的模型。' },
      { key: 'skills', label: '技能', title: '技能市场', desc: '查看并管理可复用的 Agent 技能。' },
      { key: 'mcp', label: 'MCP', title: 'MCP 市场', desc: '登记、测试与管理可用的 MCP 服务。' },
      { key: 'audit', label: '审计', title: '审计事件', desc: '追踪每一次工具调用与人工审批。', need: 'admin' },
      { key: 'usage', label: '用量', title: '用量', desc: '查看用量、预算、配额与后端指标。', need: 'admin' },
      { key: 'permissions', label: '权限', title: '权限与规则', desc: '查看权限模式与许可规则，控制工具调用边界。' },
      { key: 'knowledge', label: '知识库', title: '知识库设置', desc: '查看索引状态并重建索引；文档内容在行业工作台中管理。' },
      { key: 'admin', label: '租户管理', title: '租户管理', desc: '查看与维护租户、成员和大模型使用权限。', need: 'platform' },
      { key: 'platform', label: '平台', title: '平台总览', desc: '组织、向量模型与平台级配置。', need: 'platform' },
    ],
  },
];

export const ALL_NAV_ITEMS: NavItem[] = NAV_GROUPS.flatMap((group) => group.items);

export const WORKBENCH_TAB_BY_SECTION: Record<WorkbenchSection, WorkbenchTabKey> = {
  overview: 'wb-overview',
  jobs: 'wb-jobs',
  resumes: 'wb-resumes',
  interviews: 'wb-interviews',
  onboarding: 'wb-onboarding',
  talent: 'wb-talent',
  company: 'wb-company',
  knowledge: 'wb-knowledge',
  tools: 'wb-tools',
  skills: 'wb-skills',
  approval: 'wb-approval',
};

export const WORKBENCH_SECTION_BY_TAB: Record<WorkbenchTabKey, WorkbenchSection> = {
  'wb-overview': 'overview',
  'wb-jobs': 'jobs',
  'wb-resumes': 'resumes',
  'wb-interviews': 'interviews',
  'wb-onboarding': 'onboarding',
  'wb-talent': 'talent',
  'wb-company': 'company',
  'wb-knowledge': 'knowledge',
  'wb-tools': 'tools',
  'wb-skills': 'skills',
  'wb-approval': 'approval',
};

export const HR_WORKBENCH_SECTIONS: WorkbenchSection[] = [
  'overview', 'jobs', 'resumes', 'interviews', 'onboarding', 'talent', 'company', 'knowledge',
];
export const INDUSTRY_WORKBENCH_SECTIONS: WorkbenchSection[] = [
  'overview', 'tools', 'skills', 'knowledge', 'approval',
];

export const TAB_KEYS: TabKey[] = [
  ...ALL_NAV_ITEMS.map((item) => item.key),
  ...Object.values(WORKBENCH_TAB_BY_SECTION),
];

export function isWorkbenchTab(key: TabKey): key is WorkbenchTabKey {
  return key.startsWith('wb-');
}

export function workbenchSectionOf(key: TabKey): WorkbenchSection | null {
  return isWorkbenchTab(key) ? WORKBENCH_SECTION_BY_TAB[key] : null;
}

interface NavState {
  tab: TabKey;
  navigate: (key: TabKey) => void;
}

const Context = createContext<NavState | null>(null);

function readHash(): TabKey {
  const key = window.location.hash.replace(/^#\/?/, '');
  return (TAB_KEYS as string[]).includes(key) ? (key as TabKey) : 'home';
}

export function useNav(): NavState {
  const value = useContext(Context);
  if (!value) throw new Error('useNav 必须在 NavigationProvider 内使用');
  return value;
}

export function NavigationProvider({ children }: { children: React.ReactNode }) {
  const [tab, setTab] = useState<TabKey>(readHash);

  useEffect(() => {
    const sync = () => setTab(readHash());
    window.addEventListener('hashchange', sync);
    return () => window.removeEventListener('hashchange', sync);
  }, []);

  const navigate = useCallback((key: TabKey) => {
    setTab(key);
    const next = `#/${key}`;
    if (window.location.hash !== next) window.location.hash = next;
  }, []);

  const value = useMemo(() => ({ tab, navigate }), [tab, navigate]);
  return <Context.Provider value={value}>{children}</Context.Provider>;
}
