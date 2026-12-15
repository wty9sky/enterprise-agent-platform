// 设置子路由：左侧菜单直接替换工作台侧栏，主内容仍放在工作台 layout 内。
import React from 'react';
import {
  Activity,
  ArrowLeft,
  BookOpen,
  Cpu,
  LayoutGrid,
  Plug,
  ScrollText,
  Settings,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  UsersRound,
} from 'lucide-react';
import { ALL_NAV_ITEMS, NAV_GROUPS, TabKey } from '../navigation';
import { cls } from '../util';

const SETTINGS_ICONS: Partial<Record<TabKey, React.ReactNode>> = {
  general: <Settings />,
  recruitment: <SlidersHorizontal />,
  knowledge: <BookOpen />,
  access: <Cpu />,
  skills: <Sparkles />,
  mcp: <Plug />,
  audit: <ScrollText />,
  usage: <Activity />,
  permissions: <ShieldCheck />,
  admin: <UsersRound />,
  platform: <LayoutGrid />,
};

interface SidebarProps {
  active: TabKey;
  onNavigate: (key: TabKey) => void;
  allowed?: TabKey[];
  accent?: string;
}

export function SettingsSidebar({ active, onNavigate, allowed, accent }: SidebarProps) {
  const items = NAV_GROUPS.flatMap((group) => group.items).filter(
    (item) => item.key !== 'home' && (!allowed || allowed.includes(item.key)),
  );

  return (
    <aside className="talent-sidebar settings-sidebar" aria-label="设置菜单">
      <div className="talent-brand">
        <span
          className="talent-brand-mark"
          style={accent ? { background: `linear-gradient(135deg, ${accent}cc, ${accent})` } : undefined}
        >
          A
        </span>
        <span className="talent-brand-word">
          <b>AgentScope</b>
          <small>企业级 Agent 平台</small>
        </span>
      </div>
      <nav>
        {items.map((item) => (
          <button
            type="button"
            key={item.key}
            className={cls('talent-nav-item', active === item.key && 'active')}
            onClick={() => onNavigate(item.key)}
            title={item.title}
          >
            {SETTINGS_ICONS[item.key] || <Settings />}
            <span>{item.label}</span>
          </button>
        ))}
      </nav>
      <div className="talent-side-back">
        <button
          type="button"
          className="talent-nav-item"
          onClick={() => onNavigate('home')}
          title="返回工作台"
        >
          <ArrowLeft />
          <span>返回工作台</span>
        </button>
      </div>
    </aside>
  );
}

interface Props {
  active: TabKey;
  children: React.ReactNode;
}

export default function SettingsView({ active, children }: Props) {
  const current = ALL_NAV_ITEMS.find((item) => item.key === active);

  return (
    <div className="settings-view">
      <section className="settings-main">
        <header className="settings-page-head">
          <span className="settings-page-eyebrow">SETTINGS / {String(current?.label || '').toUpperCase()}</span>
          <h1>{current?.title || '设置'}</h1>
          <p>{current?.desc || ''}</p>
        </header>
        <div className="settings-panels">{children}</div>
      </section>
    </div>
  );
}
