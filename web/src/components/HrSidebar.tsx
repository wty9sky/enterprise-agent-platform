// HR 招聘工作台左侧悬浮导航：可收缩展开，含业务概览、业务模块与会话。
import React from 'react';
import type { SessionRow } from '../types';
import { cls } from '../util';

export type HrSection = 'overview' | 'jobs' | 'resumes' | 'interviews' | 'onboarding' | 'talent' | 'company' | 'knowledge';

interface Props {
  section: HrSection;
  collapsed: boolean;
  onToggle: () => void;
  onSection: (section: HrSection) => void;
  sessions: SessionRow[];
  currentSessionId?: string;
  onCreateSession: () => void;
  onSelectSession: (sessionId: string) => void;
}

const NAV: Array<{ key: HrSection; label: string }> = [
  { key: 'overview', label: '业务概览' },
  { key: 'jobs', label: '在招岗位' },
  { key: 'resumes', label: '简历管理' },
  { key: 'interviews', label: '面试日程' },
  { key: 'onboarding', label: '入职待办' },
  { key: 'talent', label: '人才库' },
  { key: 'company', label: '公司结构管理' },
  { key: 'knowledge', label: '知识库' },
];

export default function HrSidebar({
  section,
  collapsed,
  onToggle,
  onSection,
  sessions,
  currentSessionId,
  onCreateSession,
  onSelectSession,
}: Props) {
  return (
    <aside
      className={cls('hr-sidebar', collapsed && 'collapsed')}
      id="hrSidebar"
      aria-label="HR 招聘与人才管理导航"
    >
      <div className="hr-side-head">
        <button
          className="hr-side-toggle"
          id="hrSidebarToggle"
          type="button"
          aria-label={collapsed ? '展开左侧菜单' : '收起左侧菜单'}
          aria-expanded={!collapsed}
          onClick={onToggle}
        >
          <span />
          <span />
          <span />
        </button>
        <b className="hr-side-title">招聘与人才管理</b>
      </div>

      <nav className="hr-side-nav" aria-label="业务模块">
        {NAV.map((item) => (
          <button
            className={cls('hr-nav-item', section === item.key && 'on')}
            type="button"
            key={item.key}
            data-section={item.key}
            title={item.label}
            aria-current={section === item.key ? 'page' : undefined}
            onClick={() => onSection(item.key)}
          >
            {item.label}
          </button>
        ))}
      </nav>

      <div className="hr-side-sessions" id="hrSideSessions">
        <button className="btn primary xs block" type="button" id="hrNewSessionBtn" onClick={onCreateSession}>
          + 新建会话
        </button>
        {sessions.slice(0, 8).map((row) => (
          <button
            className={cls('hr-session-item', row.sessionId === currentSessionId && 'on')}
            type="button"
            key={row.sessionId}
            data-session-id={row.sessionId}
            title={row.title || '未命名会话'}
            onClick={() => onSelectSession(row.sessionId)}
          >
            {row.title || '未命名会话'}
          </button>
        ))}
      </div>
    </aside>
  );
}
