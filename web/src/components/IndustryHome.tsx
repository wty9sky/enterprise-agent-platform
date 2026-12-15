// 非 HR 行业工作台：沿用招聘版式的浅灰框架、可收缩侧栏、白色页面卡与蓝白配色。
import React, { useMemo, useState } from 'react';
import {
  Bell,
  BookOpen,
  Building2,
  ChevronRight,
  Download,
  LayoutDashboard,
  MessageSquare,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Search,
  Send,
  Settings,
  ShieldCheck,
  Sparkles,
  Wrench,
} from 'lucide-react';
import type { IndustryProfile } from '../industry';
import { Badge } from './ui/badge';
import { Button } from './ui/button';
import { Card, CardContent, CardHeader, CardTitle } from './ui/card';
import { Input } from './ui/input';
import { cn } from '../lib/cn';
import KnowledgeWorkspace from './KnowledgeWorkspace';

export type IndustrySection = 'overview' | 'tools' | 'skills' | 'knowledge' | 'approval';

interface Props {
  industry: IndustryProfile;
  mode?: string;
  section: IndustrySection;
  collapsed: boolean;
  operatorName?: string;
  orgName?: string;
  onToggle: () => void;
  onSection: (section: IndustrySection) => void;
  onPrompt: (text: string) => void;
  onOpenChat: () => void;
  onOpenSystemStatus: () => void;
  onOpenIndustry: () => void;
  onOpenTenantPermissions: () => void;
  onOpenSettings: () => void;
  onAccountClick?: () => void;
  sidebar?: React.ReactNode;
  content?: React.ReactNode;
}

const NAV: Array<{ key: IndustrySection; label: string; icon: React.ReactNode }> = [
  { key: 'overview', label: '工作台', icon: <LayoutDashboard /> },
  { key: 'tools', label: '业务工具', icon: <Wrench /> },
  { key: 'skills', label: '技能中心', icon: <Sparkles /> },
  { key: 'knowledge', label: '知识库', icon: <BookOpen /> },
  { key: 'approval', label: '审批策略', icon: <ShieldCheck /> },
];

export default function IndustryHome({
  industry,
  mode,
  section,
  collapsed,
  operatorName,
  orgName,
  onToggle,
  onSection,
  onPrompt,
  onOpenChat,
  onOpenSystemStatus,
  onOpenIndustry,
  onOpenTenantPermissions,
  onOpenSettings,
  onAccountClick,
  sidebar,
  content,
}: Props) {
  const [query, setQuery] = useState('');
  const [agentInput, setAgentInput] = useState('');

  const visible = useMemo(
    () => (items: string[]) => items.filter((item) => item.toLowerCase().includes(query.trim().toLowerCase())),
    [query],
  );

  const sendAgent = () => {
    const value = agentInput.trim();
    if (!value) return;
    setAgentInput('');
    onPrompt(value);
  };

  const sectionMeta: Record<Exclude<IndustrySection, 'overview'>, { eyebrow: string; title: string; desc: string }> = {
    tools: { eyebrow: 'BUSINESS TOOLS', title: '业务工具', desc: '登记在平台里的业务工具，交给 Agent 调用并保留调用记录。' },
    skills: { eyebrow: 'SKILL LIBRARY', title: '技能中心', desc: '把可复用的处理流程沉淀成技能，下次直接复用。' },
    knowledge: { eyebrow: 'KNOWLEDGE BASE', title: '知识库', desc: '店铺制度、政策与产品资料，检索结果会作为 Agent 的依据。' },
    approval: { eyebrow: 'APPROVAL POLICY', title: '审批策略', desc: '写操作与高风险动作的确认边界，可在租户权限中调整。' },
  };

  const renderOverview = () => (
    <>
      <section className="talent-kpis">
        {industry.metrics.map((metric, index) => (
          <Card className="talent-kpi" key={metric.label} style={{ animationDelay: `${index * 40}ms` }}>
            <div className="talent-kpi-top">
              <span>{metric.label}</span>
              <span className="talent-kpi-icon">
                {index === 0 ? <ShieldCheck /> : index === 1 ? <Wrench /> : index === 2 ? <Sparkles /> : <BookOpen />}
              </span>
            </div>
            <div className="talent-kpi-value">{metric.value}</div>
            <div className="talent-kpi-foot">{metric.hint}</div>
          </Card>
        ))}
      </section>

      <section className="talent-grid">
        <Card className="talent-span-7">
          <CardHeader>
            <CardTitle>
              <span className="talent-ai-mark"><Sparkles /></span>
              AI 助手
            </CardTitle>
            <span className="talent-live"><i />在线</span>
          </CardHeader>
          <div className="talent-agents">
            {industry.prompts.slice(0, 4).map((prompt) => (
              <button type="button" key={prompt} onClick={() => onPrompt(prompt)}>
                <i className="talent-agent-dot" />
                <span className="talent-agent-copy"><b>{prompt}</b><small>交给 Agent 处理</small></span>
                <Badge variant="soft">发起</Badge>
              </button>
            ))}
          </div>
          <div className="talent-agent-input">
            <Input
              value={agentInput}
              placeholder="向 AI 提问，按 Enter 发送"
              onChange={(event) => setAgentInput(event.target.value)}
              onKeyDown={(event) => event.key === 'Enter' && sendAgent()}
            />
            <Button variant="default" onClick={sendAgent}><Send />发送</Button>
          </div>
        </Card>

        <Card className="talent-span-5">
          <CardHeader>
            <CardTitle>业务能力</CardTitle>
            <Badge variant="blue">{industry.code}</Badge>
          </CardHeader>
          <CardContent className="talent-capability">
            <div>
              <span>工具</span>
              <div className="talent-chips">
                {visible(industry.tools).map((item) => <button type="button" key={item} onClick={() => onPrompt(`调用${item}`)}>{item}</button>)}
              </div>
            </div>
            <div>
              <span>技能</span>
              <div className="talent-chips">
                {visible(industry.skills).map((item) => <button type="button" key={item} onClick={() => onPrompt(`使用${item}处理当前任务`)}>{item}</button>)}
              </div>
            </div>
            <div>
              <span>审批边界</span>
              <p>{industry.approval}</p>
            </div>
          </CardContent>
        </Card>
      </section>

      <section className="talent-grid">
        <Card className="talent-span-8">
          <CardHeader>
            <CardTitle>知识库</CardTitle>
            <Button variant="soft" size="sm" onClick={() => onSection('knowledge')}>全部知识</Button>
          </CardHeader>
          <div className="talent-knowledge">
            {visible(industry.knowledge).map((item) => (
              <button type="button" key={item} onClick={() => onPrompt(`检索${item}`)}>
                <span><BookOpen /><b>{item}</b></span>
                <ChevronRight />
              </button>
            ))}
          </div>
        </Card>

        <Card className="talent-span-4">
          <CardHeader>
            <CardTitle>快捷指令</CardTitle>
            <span className="talent-muted">{industry.prompts.length} 条</span>
          </CardHeader>
          <div className="talent-shortcuts">
            {industry.prompts.map((prompt, index) => (
              <button type="button" key={prompt} onClick={() => onPrompt(prompt)}>
                <span>{String(index + 1).padStart(2, '0')}</span>
                <b>{prompt}</b>
              </button>
            ))}
          </div>
        </Card>
      </section>
    </>
  );

  const renderSection = () => {
    if (section === 'knowledge') return <KnowledgeWorkspace />;
    if (section === 'overview') return renderOverview();

    if (section === 'approval') {
      return (
        <Card>
          <CardContent className="talent-detail-grid">
            <span>当前边界</span><b>{industry.approval}</b>
            <span>企业模式</span><b>{mode || '--'}</b>
            <span>默认动作</span><b>高风险工具调用需人工确认</b>
          </CardContent>
        </Card>
      );
    }

    const config = {
      tools: { title: '业务工具', items: industry.tools, verb: '调用' },
      skills: { title: '技能中心', items: industry.skills, verb: '使用' },
      knowledge: { title: '知识库', items: industry.knowledge, verb: '检索' },
    }[section];

    return (
      <Card>
        <div className="talent-knowledge">
          {visible(config.items).map((item) => (
            <button type="button" key={item} onClick={() => onPrompt(`${config.verb}${item}`)}>
              <span><BookOpen /><b>{item}</b></span>
              <ChevronRight />
            </button>
          ))}
        </div>
      </Card>
    );
  };

  return (
    <div
      className={cn('talent-shell', !content && collapsed && 'collapsed', content && 'settings-mode')}
      style={{ '--talent-blue': industry.accent } as React.CSSProperties}
    >
      {sidebar ?? (
        <aside className="talent-sidebar">
          <div className="talent-brand">
            <span className="talent-brand-mark" style={{ background: `linear-gradient(135deg, ${industry.accent}cc, ${industry.accent})` }}>
              A
            </span>
            <span className="talent-brand-word">
              <b>AgentScope</b>
              <small>企业级 Agent 平台</small>
            </span>
          </div>
          <button
            className="talent-sidebar-toggle"
            type="button"
            aria-label={collapsed ? '展开菜单' : '收起菜单'}
            aria-expanded={!collapsed}
            onClick={onToggle}
          >
            {collapsed ? <PanelLeftOpen /> : <PanelLeftClose />}
          </button>
          <nav>
            {NAV.map((item) => (
              <button
                type="button"
                key={item.key}
                className={cn('talent-nav-item', section === item.key && 'active')}
                title={item.label}
                onClick={() => onSection(item.key)}
              >
                {item.icon}<span>{item.label}</span>
              </button>
            ))}
          </nav>
          <div className="talent-side-actions">
            <button type="button" className="talent-nav-item talent-ai-nav" onClick={onOpenChat} title="AI 对话助手">
              <Sparkles /><span>AI 对话助手</span>
            </button>
          </div>
          <div className="talent-side-user">
            <span className="talent-avatar">{(operatorName || industry.shortName).slice(0, 1)}</span>
            <span><b>{operatorName || '业务负责人'}</b><small>{orgName || industry.name}</small></span>
          </div>
        </aside>
      )}

      <div className="talent-main">
        <header className="talent-topbar">
          <div className="talent-topbar-title">
            <span>AGENTSCOPE · {industry.code}</span>
            <h1>{industry.shortName}</h1>
          </div>
          <div className="talent-search"><Search /><Input value={query} placeholder="搜索工具、技能或知识" onChange={(event) => setQuery(event.target.value)} /></div>
          <Button className="talent-topbar-btn" id="industryTemplateBtn" variant="soft" size="sm" onClick={onOpenIndustry}><Building2 />行业模板</Button>
          <Button className="talent-topbar-btn" variant="soft" size="sm" onClick={onOpenTenantPermissions}><ShieldCheck />租户权限</Button>
          <Button className="talent-topbar-btn" id="homeSettingsBtn" variant="soft" size="sm" onClick={onOpenSettings}><Settings />设置</Button>
          <Button variant="ghost" size="icon" onClick={onOpenSystemStatus} aria-label="系统状态"><Bell /></Button>
          <button className="talent-avatar-btn" type="button" aria-label="账号菜单" onClick={onAccountClick}>
            <span className="talent-avatar">{(operatorName || industry.shortName).slice(0, 1)}</span>
          </button>
        </header>

        <main className="talent-content">
          {content ? (
            content
          ) : (
            <div className="talent-page">
              {section === 'overview' ? (
                <div className="talent-page-head">
                  <div>
                    <span className="talent-page-eyebrow">INDUSTRY WORKSPACE</span>
                    <h2>{industry.welcome}</h2>
                    <small>{industry.description}</small>
                  </div>
                  <div className="talent-actions">
                    <Button onClick={() => onPrompt('生成本周周报')}><Download />生成周报</Button>
                    <Button variant="default" onClick={() => onPrompt('新建一个业务任务')}><Plus />新建任务</Button>
                  </div>
                </div>
              ) : (
                <div className="talent-section-head">
                  <div>
                    <span className="talent-page-eyebrow">{sectionMeta[section].eyebrow}</span>
                    <h2>{sectionMeta[section].title}</h2>
                    <small>{sectionMeta[section].desc}</small>
                  </div>
                  {section === 'tools' || section === 'skills' ? (
                    <span className="talent-section-count">
                      {section === 'tools' ? industry.tools.length : industry.skills.length} 项
                    </span>
                  ) : null}
                </div>
              )}
              {renderSection()}
            </div>
          )}
        </main>
      </div>

      {content ? null : (
        <Button id="openChatBtn" className="talent-chat-fab" variant="default" onClick={onOpenChat}><MessageSquare />AI 对话</Button>
      )}
    </div>
  );
}
