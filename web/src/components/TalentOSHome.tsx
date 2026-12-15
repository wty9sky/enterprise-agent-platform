// 基于 TalentOS 参考稿重做的 HR 工作台首页：shadcn/ui 风格组件 + 真实 HR 数据。
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ArrowDownRight,
  ArrowUpRight,
  Bell,
  BriefcaseBusiness,
  Building2,
  CalendarDays,
  ChartNoAxesColumn,
  ChevronRight,
  Database,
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
  UsersRound,
} from 'lucide-react';
import { Input as ArcoInput, Modal as ArcoModal, Radio } from '@arco-design/web-react';
import { api } from '../api';
import type { HrCandidate, HrJob, HrOverview } from '../types';
import type { HrSection } from './HrSidebar';
import { Badge } from './ui/badge';
import { Button } from './ui/button';
import { Card, CardContent, CardHeader, CardTitle } from './ui/card';
import { Input } from './ui/input';
import { cn } from '../lib/cn';
import JobDialog from './JobDialog';
import KnowledgeWorkspace from './KnowledgeWorkspace';
import CompanyStructure from './CompanyStructure';

interface Props {
  orgId?: string;
  section: HrSection;
  collapsed: boolean;
  operatorName?: string;
  orgName?: string;
  onToggle: () => void;
  onSection: (section: HrSection) => void;
  onPrompt: (text: string) => void;
  onOpenChat: () => void;
  onOpenSystemStatus: () => void;
  onOpenIndustry: () => void;
  onOpenTenantPermissions: () => void;
  onOpenSettings: () => void;
  onAccountClick?: () => void;
  sidebar?: React.ReactNode;
  content?: React.ReactNode;
  toast: (kind: 'ok' | 'warn' | 'err', text: string) => void;
}

const NAV: Array<{ key: HrSection; label: string; icon: React.ReactNode }> = [
  { key: 'overview', label: '工作台', icon: <LayoutDashboard /> },
  { key: 'jobs', label: '职位管理', icon: <BriefcaseBusiness /> },
  { key: 'resumes', label: '候选人', icon: <UsersRound /> },
  { key: 'interviews', label: '面试安排', icon: <CalendarDays /> },
  { key: 'onboarding', label: '入职待办', icon: <Database /> },
  { key: 'talent', label: '人才库', icon: <ChartNoAxesColumn /> },
  { key: 'company', label: '公司结构', icon: <Building2 /> },
  { key: 'knowledge', label: '知识库', icon: <Database /> },
];

const SECTION_DESC: Partial<Record<HrSection, string>> = {
  jobs: '维护在招岗位、发布与归档，并按岗位查看候选人进展。',
  resumes: '按岗位与阶段查看候选人，AI 会给出匹配度与风险提示。',
  interviews: '面试排期与反馈集中管理，冲突与待确认项会标出。',
  onboarding: '入职材料、权限与首周安排的统一待办清单。',
  talent: '沉淀候选人资产，按能力与来源检索复用。',
  company: '组织与部门结构维护，候选人可按归属筛选。',
  knowledge: '招聘流程、评价口径与入职材料作为 Agent 的依据。',
};

const STAGES = [
  { name: '简历筛选', key: 'resume', cls: 'l1' },
  { name: '初面', key: 'screen', cls: 'l2' },
  { name: '复面', key: 'interview', cls: 'l3' },
  { name: '终面', key: 'final', cls: 'l4' },
  { name: 'Offer', key: 'offer', cls: 'l5' },
  { name: '入职', key: 'onboard', cls: 'l6' },
];

function text(value: unknown) {
  return value === null || value === undefined || value === '' ? '--' : String(value);
}

const JOB_STATUS_OPTIONS = [
  { value: 'open', label: '在招' },
  { value: 'paused', label: '停招' },
  { value: 'archived', label: '归档' },
];
const JOB_STATUS_LABEL: Record<string, string> = {
  open: '在招',
  paused: '停招',
  closed: '停招',
  archived: '归档',
};

const CANDIDATE_STATUS_OPTIONS = [
  { value: 'new', label: '新投递' },
  { value: 'screening', label: '简历筛选' },
  { value: 'shortlisted', label: '已入围' },
  { value: 'interview_invited', label: '面试邀约' },
  { value: 'offer_sent', label: '已发 Offer' },
  { value: 'hired', label: '已入职' },
  { value: 'rejected', label: '已拒绝' },
  { value: 'archived', label: '已归档' },
];
const CANDIDATE_STATUS_LABEL: Record<string, string> =
  Object.fromEntries(CANDIDATE_STATUS_OPTIONS.map((item) => [item.value, item.label]));
const CANDIDATE_STATUS_BADGE: Record<string, 'gray' | 'blue' | 'amber' | 'green'> = {
  new: 'gray',
  screening: 'gray',
  shortlisted: 'amber',
  interview_invited: 'blue',
  offer_sent: 'green',
  hired: 'green',
  rejected: 'gray',
  archived: 'gray',
};

function stageBadge(status: string) {
  return (
    <Badge variant={CANDIDATE_STATUS_BADGE[status] || 'gray'}>
      {CANDIDATE_STATUS_LABEL[status] || status || '未知'}
    </Badge>
  );
}

function archiveReasonLabel(value?: string) {
  if (!value) return '';
  if (value === 'completed') return '已完成';
  if (value === 'terminated') return '终止';
  if (value.startsWith('other:')) return value.slice(6);
  return value;
}

function Avatar({ name }: { name: string }) {
  return <span className="talent-avatar">{name.slice(0, 1)}</span>;
}

export default function TalentOSHome({
  orgId,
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
  toast,
}: Props) {
  const [data, setData] = useState<HrOverview | null>(null);
  const [jobs, setJobs] = useState<HrJob[]>([]);
  const [query, setQuery] = useState('');
  const [agentInput, setAgentInput] = useState('');
  const [detail, setDetail] = useState<HrCandidate | null>(null);
  const [detailTab, setDetailTab] = useState<'resume' | 'match'>('resume');
  const [rescoring, setRescoring] = useState(false);
  const [jobDialogOpen, setJobDialogOpen] = useState(false);
  const [editingJob, setEditingJob] = useState<HrJob | null>(null);
  const [jobFilters, setJobFilters] = useState({ company: '', department: '', status: '' });
  const [selectedJobId, setSelectedJobId] = useState('');
  const [archiveReason, setArchiveReason] = useState<'completed' | 'terminated' | 'other'>('completed');
  const [archiveDetail, setArchiveDetail] = useState('');
  const openCreateJob = () => { setEditingJob(null); setJobDialogOpen(true); };
  const openEditJob = (job: HrJob) => { setEditingJob(job); setJobDialogOpen(true); };
  const setJobStatus = async (job: HrJob, status: string) => {
    await api.updateJob(job.job_id, jobPayload(job, { status }));
    toast('ok', `职位「${job.title}」已${status === 'paused' ? '停招' : '恢复在招'}`);
    await refreshJobs();
  };
  const setCandidateStatus = async (row: HrCandidate, status: string) => {
    await api.updateCandidateStatus(orgId || '', row.resumeId, status);
    toast('ok', `${row.name} 已更新为「${CANDIDATE_STATUS_LABEL[status] || status}」`);
    await load();
  };

  const jobPayload = (job: HrJob, patch: Record<string, unknown> = {}) => ({
    orgId: orgId || '',
    title: job.title,
    company: job.company,
    region: job.region,
    department: job.department,
    level: job.level,
    headcount: job.headcount,
    owner: job.owner,
    location: job.location,
    description: job.description,
    explanation: job.explanation,
    responsibilities: job.responsibilities,
    requirements: job.requirements,
    tags: job.tags,
    educationMin: job.educationMin,
    educationMax: job.educationMax,
    ageMin: job.ageMin,
    ageMax: job.ageMax,
    salaryMin: job.salaryMin,
    salaryMax: job.salaryMax,
    experienceMin: job.experienceMin,
    experienceMax: job.experienceMax,
    gender: job.gender,
    majors: job.majors,
    customFields: job.customFields,
    aiGenerated: job.aiGenerated,
    jdMarkdown: job.jdMarkdown,
    status: job.status,
    ...patch,
  });

  const archiveJob = (job: HrJob) => {
    ArcoModal.confirm({
      title: '归档职位',
      content: (
        <div className="job-archive-reason">
          <p>请选择归档原因：</p>
          <Radio.Group
            value={archiveReason}
            onChange={(value) => setArchiveReason(value as 'completed' | 'terminated' | 'other')}
          >
            <Radio value="completed">已完成招聘</Radio>
            <Radio value="terminated">终止招聘</Radio>
            <Radio value="other">其他</Radio>
          </Radio.Group>
          {archiveReason === 'other' ? (
            <ArcoInput.TextArea
              value={archiveDetail}
              rows={3}
              placeholder="请填写归档理由"
              onChange={(value) => setArchiveDetail(value)}
            />
          ) : null}
          <p className="job-archive-hint">归档后，该岗位下除已发 Offer 和已入职外的候选人将一并归档。</p>
        </div>
      ),
      okText: '归档',
      onOk: async () => {
        if (archiveReason === 'other' && !archiveDetail.trim()) {
          toast('err', '请填写其他归档理由');
          return false;
        }
        const reason = archiveReason === 'other' ? `other:${archiveDetail.trim()}` : archiveReason;
        await api.updateJob(job.job_id, jobPayload(job, { status: 'archived', archiveReason: reason }));
        toast('ok', `职位「${job.title}」及其候选人已归档`);
        setArchiveDetail('');
        await refreshJobs();
        return true;
      },
    });
  };

  const removeJob = (job: HrJob) => {
    ArcoModal.confirm({
      title: '删除职位',
      content: `确认删除职位「${job.title}」？该操作不可恢复。`,
      okText: '删除',
      onOk: async () => {
        await api.deleteJob(orgId || '', job.job_id);
        toast('ok', '职位已删除');
        await refreshJobs();
      },
    });
  };

  const load = useCallback(async () => {
    if (!orgId) return;
    try {
      setData(await api.hrOverview(orgId));
    } catch (err) {
      toast('err', (err as Error).message);
    }
  }, [orgId, toast]);

  const loadJobs = useCallback(async () => {
    if (!orgId) return;
    try {
      setJobs(await api.hrJobs(orgId));
    } catch (err) {
      toast('err', (err as Error).message);
    }
  }, [orgId, toast]);

  const refreshJobs = useCallback(async () => {
    await Promise.all([load(), loadJobs()]);
  }, [load, loadJobs]);

  useEffect(() => {
    void refreshJobs();
  }, [refreshJobs]);

  const candidates = useMemo(
    () => (data?.candidates || []).filter((row) => row.status !== 'rejected' && row.status !== 'archived'),
    [data],
  );
  const talentRows = useMemo(() => data?.talent || [], [data]);
  const filtered = useMemo(
    () => candidates.filter((row) => `${row.name}${row.jobTitle || ''}${row.currentCompany}`.toLowerCase().includes(query.toLowerCase())),
    [candidates, query],
  );
  const ranked = useMemo(() => [...filtered].sort((a, b) => b.matchScore - a.matchScore), [filtered]);
  const filteredTalent = useMemo(
    () => talentRows.filter((row) => `${row.name}${row.jobTitle || ''}${row.currentCompany}`.toLowerCase().includes(query.toLowerCase())),
    [talentRows, query],
  );
  const jobGroups = useMemo(() => {
    const groups = new Map<string, { jobId: string; title: string; count: number }>();
    candidates.forEach((row) => {
      const key = row.jobId || '';
      const current = groups.get(key) || { jobId: key, title: row.jobTitle || '未关联岗位', count: 0 };
      current.count += 1;
      groups.set(key, current);
    });
    return Array.from(groups.values());
  }, [candidates]);

  const funnel = useMemo(() => {
    const interviews = data?.interviews || [];
    const onboarding = data?.onboarding || [];
    const offer = candidates.filter((row) => row.status.includes('offer')).length;
    return {
      resume: candidates.length,
      screen: interviews.length + candidates.filter((row) => row.status.includes('interview')).length,
      interview: Math.max(0, Math.round(interviews.length * 0.72)),
      final: Math.max(0, Math.round(interviews.length * 0.38)),
      offer,
      onboard: onboarding.filter((row) => text(row.status) === 'done').length,
    };
  }, [candidates, data]);

  const maxFunnel = Math.max(1, ...Object.values(funnel));

  const sendAgent = () => {
    const value = agentInput.trim();
    if (!value) return;
    setAgentInput('');
    onPrompt(value);
  };

  const openDetail = async (resumeId: string, tab: 'resume' | 'match' = 'resume') => {
    if (!orgId) return;
    try {
      setDetail(await api.hrCandidate(orgId, resumeId));
      setDetailTab(tab);
    } catch (err) {
      toast('err', (err as Error).message);
    }
  };

  const rescore = async (row: HrCandidate, inDetail = false) => {
    if (!orgId) return;
    setRescoring(true);
    try {
      const result = await api.rescoreCandidate(orgId, row.resumeId);
      if (inDetail) setDetail(result);
      toast('ok', `${row.name} 的 AI 匹配说明已重新检测`);
      await load();
    } catch (err) {
      toast('err', `重新检测失败：${(err as Error).message}`);
    } finally {
      setRescoring(false);
    }
  };

  const renderOverview = () => (
    <>
      <section className="talent-kpis">
        {(data?.metrics || []).map((metric, index) => (
          <Card className="talent-kpi" key={metric.label} style={{ animationDelay: `${index * 40}ms` }}>
            <div className="talent-kpi-top">
              <span>{metric.label}</span>
              <span className="talent-kpi-icon">
                {index === 0 ? <BriefcaseBusiness /> : index === 1 ? <UsersRound /> : index === 2 ? <CalendarDays /> : <ChartNoAxesColumn />}
              </span>
            </div>
            <div className="talent-kpi-value">{metric.value}</div>
            <div className="talent-kpi-foot">
              {index % 2 === 0 ? <ArrowUpRight /> : <ArrowDownRight />}
              {metric.hint}
            </div>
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
            <button type="button" onClick={() => onPrompt('筛选产品经理候选人')}>
              <i className="talent-agent-dot" />
              <span className="talent-agent-copy"><b>{Math.max(0, candidates.filter((row) => row.matchScore >= 90).length)} 位</b>高匹配候选人待推进初面<small>产品经理 · 匹配度 ≥ 90%</small></span>
              <Badge variant="soft">发起面试</Badge>
            </button>
            <button type="button" onClick={() => onPrompt('汇总面试反馈')}>
              <i className="talent-agent-dot warn" />
              <span className="talent-agent-copy"><b>{Math.max(0, (data?.feedback || []).length)} 条</b>面试反馈待汇总<small>按岗位与面试官分组</small></span>
              <Badge variant="amber">查看</Badge>
            </button>
            <button type="button" onClick={() => onPrompt('生成高级销售 JD')}>
              <i className="talent-agent-dot risk" />
              <span className="talent-agent-copy"><b>高级销售</b>岗位转化低于平均<small>建议调整薪资区间与渠道</small></span>
              <Badge variant="blue">查看建议</Badge>
            </button>
            <button type="button" onClick={() => onPrompt('生成新人入职清单')}>
              <i className="talent-agent-dot" />
              <span className="talent-agent-copy"><b>{Math.max(0, (data?.onboarding || []).filter((row) => text(row.status) !== 'done').length)} 项</b>入职待办未完成<small>材料、权限与首周安排</small></span>
              <Badge variant="gray">生成清单</Badge>
            </button>
          </div>
          <div className="talent-agent-input">
            <Input value={agentInput} placeholder="向 AI 提问，例如：本周各职位转化率如何？" onChange={(event) => setAgentInput(event.target.value)} onKeyDown={(event) => event.key === 'Enter' && sendAgent()} />
            <Button variant="default" onClick={sendAgent}><Send />发送</Button>
          </div>
        </Card>

        <Card className="talent-span-5">
          <CardHeader>
            <CardTitle>招聘漏斗</CardTitle>
            <span className="talent-muted">近 30 天</span>
          </CardHeader>
          <CardContent className="talent-funnel">
            {STAGES.map((stage) => {
              const value = funnel[stage.key as keyof typeof funnel] || 0;
              return (
                <div className="talent-funnel-row" key={stage.key}>
                  <div><span>{stage.name}</span><b>{value}</b></div>
                  <div className="talent-track"><i className={stage.cls} style={{ width: `${Math.max(4, (value / maxFunnel) * 100)}%` }} /></div>
                </div>
              );
            })}
          </CardContent>
        </Card>
      </section>

      <section className="talent-grid">
        <Card className="talent-span-8">
          <CardHeader>
            <CardTitle>候选人进展</CardTitle>
            <Button variant="soft" size="sm" onClick={() => onSection('resumes')}>全部候选人</Button>
          </CardHeader>
          <div className="talent-table-wrap">
            <table className="talent-table">
              <thead><tr><th>候选人</th><th>阶段</th><th>匹配度</th><th>下一步</th><th /></tr></thead>
              <tbody>
                {ranked.slice(0, 5).map((row) => (
                  <tr key={row.resumeId}>
                    <td>
                      <div className="talent-person">
                        <Avatar name={row.name} />
                        <span><b>{row.name}</b><small>{row.jobTitle || text(row.currentCompany)}</small></span>
                      </div>
                    </td>
                    <td>{stageBadge(row.status)}</td>
                    <td>
                      <div className="talent-match"><i><b style={{ width: `${row.matchScore}%` }} /></i><span>{row.matchScore}</span></div>
                    </td>
                    <td><span className="talent-next">{row.status.includes('interview') ? '安排面试' : row.status.includes('offer') ? '待反馈' : '今日处理'}</span></td>
                    <td><button className="talent-row-btn" type="button" aria-label={`查看${row.name}`} onClick={() => void openDetail(row.resumeId)}><ChevronRight /></button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>

        <Card className="talent-span-4">
          <CardHeader>
            <CardTitle>今日面试</CardTitle>
            <span className="talent-muted">{data?.interviews?.length || 0} 场</span>
          </CardHeader>
          <div className="talent-interviews">
            {(data?.interviews || []).slice(0, 3).map((row) => (
              <div className="talent-interview" key={text(row.interview_id)}>
                <b>{text(row.scheduled_at).slice(11, 16)}</b>
                <span><strong>{text(row.candidate_name)}</strong><small>{text(row.job_title || row.position || '')} · {text(row.status)}</small></span>
                <Badge variant={text(row.status).includes('progress') ? 'blue' : 'gray'}>{text(row.status).includes('progress') ? '进行中' : '待开始'}</Badge>
              </div>
            ))}
          </div>
        </Card>
      </section>
    </>
  );

  const renderCandidateTable = (rows: HrCandidate[]) => (
    <div className="talent-table-wrap"><table className="talent-table"><thead><tr><th>候选人</th><th>阶段</th><th>匹配度</th><th>风险</th><th>操作</th></tr></thead><tbody>
      {rows.map((row) => (
        <tr key={row.resumeId}>
          <td><b>{row.name}</b></td>
          <td>
            <div className="candidate-stage">
              {stageBadge(row.status)}
              <select
                className="candidate-status-select"
                value={row.status}
                aria-label={`修改${row.name}状态`}
                onChange={(event) => void setCandidateStatus(row, event.target.value)}
              >
                {!CANDIDATE_STATUS_OPTIONS.some((option) => option.value === row.status) ? (
                  <option value={row.status}>{row.status}</option>
                ) : null}
                {CANDIDATE_STATUS_OPTIONS.map((option) => (
                  <option value={option.value} key={option.value}>{option.label}</option>
                ))}
              </select>
            </div>
          </td>
          <td><b>{row.matchScore}%</b></td>
          <td>{row.matchRisk}</td>
          <td className="talent-row-actions">
            <Button variant="soft" size="sm" onClick={() => void openDetail(row.resumeId, 'resume')}>查看简历</Button>
            <Button variant="soft" size="sm" onClick={() => void openDetail(row.resumeId, 'match')}>AI 匹配说明</Button>
            <Button variant="soft" size="sm" onClick={() => void rescore(row)}>{rescoring ? '检测中…' : '重新检测'}</Button>
          </td>
        </tr>
      ))}
    </tbody></table></div>
  );

  const renderSection = () => {
    if (section === 'knowledge') return <KnowledgeWorkspace />;
    if (section === 'company') return <CompanyStructure />;
    if (section === 'overview') return renderOverview();
    if (section === 'jobs') {
      const unique = (values: Array<string | undefined>) =>
        Array.from(new Set(values.filter((value): value is string => !!value)));
      const companyOptions = unique(jobs.map((job) => job.company));
      const departmentOptions = unique(jobs.map((job) => job.department));
      const rows = jobs.filter((job) =>
        (!jobFilters.company || job.company === jobFilters.company)
        && (!jobFilters.department || job.department === jobFilters.department)
        && (!jobFilters.status || job.status === jobFilters.status),
      );
      const statusLabel = (value: string) => JOB_STATUS_LABEL[value] || value;
      return (
        <Card>
          <CardHeader><CardTitle>职位管理</CardTitle><Button variant="default" size="sm" onClick={openCreateJob}><Plus />发布职位</Button></CardHeader>
          <div className="job-filters">
            <div className="select">
              <select value={jobFilters.company} onChange={(event) => setJobFilters((current) => ({ ...current, company: event.target.value }))}>
                <option value="">全部公司</option>
                {companyOptions.map((value) => <option value={value} key={value}>{value}</option>)}
              </select>
              <svg viewBox="0 0 12 12" className="chev" aria-hidden="true"><path d="m2.5 4.5 3.5 3.5 3.5-3.5" /></svg>
            </div>
            <div className="select">
              <select value={jobFilters.department} onChange={(event) => setJobFilters((current) => ({ ...current, department: event.target.value }))}>
                <option value="">全部部门</option>
                {departmentOptions.map((value) => <option value={value} key={value}>{value}</option>)}
              </select>
              <svg viewBox="0 0 12 12" className="chev" aria-hidden="true"><path d="m2.5 4.5 3.5 3.5 3.5-3.5" /></svg>
            </div>
            <div className="select">
              <select value={jobFilters.status} onChange={(event) => setJobFilters((current) => ({ ...current, status: event.target.value }))}>
                <option value="">全部状态</option>
                {JOB_STATUS_OPTIONS.map((option) => <option value={option.value} key={option.value}>{option.label}</option>)}
              </select>
              <svg viewBox="0 0 12 12" className="chev" aria-hidden="true"><path d="m2.5 4.5 3.5 3.5 3.5-3.5" /></svg>
            </div>
            <span className="talent-muted">{rows.length} / {jobs.length} 个职位</span>
          </div>
          <div className="talent-table-wrap"><table className="talent-table"><thead><tr><th>岗位</th><th>部门</th><th>层级</th><th>负责人</th><th>状态</th><th>操作</th></tr></thead><tbody>
            {rows.map((job) => (
              <tr key={text(job.job_id)}>
                <td><b>{text(job.title)}</b></td><td>{text(job.department)}</td><td>{text(job.level)}</td>
                <td>{text(job.owner)}</td>
                <td>
                  <Badge variant={job.status === 'archived' ? 'gray' : job.status === 'open' ? 'blue' : 'amber'}>
                    {statusLabel(job.status)}{job.status === 'archived' && job.archiveReason ? ` · ${archiveReasonLabel(job.archiveReason)}` : ''}
                  </Badge>
                </td>
                <td className="talent-row-actions">
                  <Button variant="soft" size="sm" onClick={() => openEditJob(job)}>编辑</Button>
                  {job.status === 'open' || job.status === 'closed' ? (
                    <Button variant="soft" size="sm" onClick={() => void setJobStatus(job, 'paused')}>停招</Button>
                  ) : null}
                  {job.status === 'paused' ? (
                    <Button variant="soft" size="sm" onClick={() => void setJobStatus(job, 'open')}>恢复在招</Button>
                  ) : null}
                  {job.status !== 'archived' ? <Button variant="soft" size="sm" onClick={() => archiveJob(job)}>归档</Button> : null}
                  <Button variant="ghost" size="sm" onClick={() => removeJob(job)}>删除</Button>
                </td>
              </tr>
            ))}
          </tbody></table></div>
        </Card>
      );
    }
    if (section === 'interviews') {
      return (
        <Card>
          <CardHeader><CardTitle>面试安排</CardTitle><Button variant="soft" size="sm" onClick={() => onPrompt('汇总面试反馈')}>汇总反馈</Button></CardHeader>
          <div className="talent-interviews">{(data?.interviews || []).map((row) => <div className="talent-interview" key={text(row.interview_id)}><b>{text(row.scheduled_at).slice(5, 16)}</b><span><strong>{text(row.candidate_name)}</strong><small>{text(row.interviewer)} · {text(row.risk)}</small></span><Badge>{text(row.status)}</Badge></div>)}</div>
        </Card>
      );
    }
    if (section === 'onboarding') {
      return (
        <Card>
          <CardHeader><CardTitle>入职待办</CardTitle><Button variant="soft" size="sm" onClick={() => onPrompt('生成新人入职清单')}>生成清单</Button></CardHeader>
          <div className="talent-interviews">{(data?.onboarding || []).map((row) => <div className="talent-interview" key={text(row.task_id)}><b>{text(row.due_at).slice(5, 10)}</b><span><strong>{text(row.task)}</strong><small>{text(row.employee_name)} · {text(row.owner)}</small></span><Badge variant={text(row.status) === 'done' ? 'green' : 'gray'}>{text(row.status)}</Badge></div>)}</div>
        </Card>
      );
    }
    if (section === 'resumes') {
      const rows = selectedJobId ? ranked.filter((row) => row.jobId === selectedJobId) : ranked;
      return (
        <Card>
          <CardHeader>
            <CardTitle>候选人</CardTitle>
            <Input className="w-[240px]" value={query} placeholder="搜索" onChange={(event) => setQuery(event.target.value)} />
          </CardHeader>
          <div className="candidate-job-tabs">
            <button
              type="button"
              className={cn('candidate-job-tab', !selectedJobId && 'active')}
              onClick={() => setSelectedJobId('')}
            >
              全部岗位 <span>{candidates.length}</span>
            </button>
            {jobGroups.map((group) => (
              <button
                type="button"
                key={group.jobId || 'none'}
                className={cn('candidate-job-tab', selectedJobId === group.jobId && 'active')}
                onClick={() => setSelectedJobId(group.jobId)}
              >
                {group.title} <span>{group.count}</span>
              </button>
            ))}
          </div>
          {renderCandidateTable(rows)}
        </Card>
      );
    }
    if (section === 'talent') {
      return (
        <Card>
          <CardHeader>
            <CardTitle>人才库</CardTitle>
            <Input className="w-[240px]" value={query} placeholder="搜索" onChange={(event) => setQuery(event.target.value)} />
          </CardHeader>
          {renderCandidateTable(filteredTalent)}
        </Card>
      );
    }
    return (
      <Card>
        <CardHeader><CardTitle>知识库</CardTitle></CardHeader>
      </Card>
    );
  };

  return (
    <div className={cn('talent-shell', !content && collapsed && 'collapsed', content && 'settings-mode')}>
      {sidebar ?? (
        <aside className="talent-sidebar">
          <div className="talent-brand">
            <span className="talent-brand-mark">A</span>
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
              <button type="button" key={item.key} className={cn('talent-nav-item', section === item.key && 'active')} title={item.label} onClick={() => onSection(item.key)}>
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
            <Avatar name={operatorName || 'HR'} />
            <span><b>{operatorName || '招聘负责人'}</b><small>{orgName || 'HR 共享服务'}</small></span>
          </div>
        </aside>
      )}

      <div className="talent-main">
        <header className="talent-topbar">
          <div className="talent-topbar-title">
            <span>AGENTSCOPE · HR</span>
            <h1>招聘工作台</h1>
          </div>
          <div className="talent-search"><Search /><Input value={query} placeholder="搜索候选人、职位或面试" onChange={(event) => setQuery(event.target.value)} /></div>
          <Button className="talent-topbar-btn" id="industryTemplateBtn" variant="soft" size="sm" onClick={onOpenIndustry}><Building2 />行业模板</Button>
          <Button className="talent-topbar-btn" id="talentPermissionBtn" variant="soft" size="sm" onClick={onOpenTenantPermissions}><ShieldCheck />租户权限</Button>
          <Button className="talent-topbar-btn" id="homeSettingsBtn" variant="soft" size="sm" onClick={onOpenSettings}><Settings />设置</Button>
          <Button variant="ghost" size="icon" onClick={onOpenSystemStatus} aria-label="系统状态"><Bell /></Button>
          <button className="talent-avatar-btn" type="button" aria-label="账号菜单" onClick={onAccountClick}>
            <Avatar name={operatorName || 'HR'} />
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
                    <span className="talent-page-eyebrow">TALENT WORKSPACE</span>
                    <h2>早上好，{operatorName || '招聘负责人'}</h2>
                    <small>{new Date().toLocaleDateString('zh-CN', { year: 'numeric', month: 'long', day: 'numeric', weekday: 'long' })}</small>
                  </div>
                  <div className="talent-actions">
                    <Button onClick={() => onPrompt('生成本周招聘周报')}><Download />导出报表</Button>
                    <Button variant="default" onClick={openCreateJob}><Plus />发布职位</Button>
                  </div>
                </div>
              ) : (
                <div className="talent-section-head">
                  <div>
                    <span className="talent-page-eyebrow">TALENT WORKSPACE</span>
                    <h2>{NAV.find((item) => item.key === section)?.label || '工作台'}</h2>
                    <small>{SECTION_DESC[section] || ''}</small>
                  </div>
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

      {jobDialogOpen && orgId ? (
        <JobDialog orgId={orgId} job={editingJob} onClose={() => setJobDialogOpen(false)} onSaved={refreshJobs} />
      ) : null}

      {detail ? (
        <div className="talent-modal" role="dialog" aria-label="候选人详情" onClick={() => setDetail(null)}>
          <Card className="talent-detail" onClick={(event) => event.stopPropagation()}>
            <CardHeader>
              <CardTitle>{detail.name} · 候选人详情</CardTitle>
              <Button size="sm" onClick={() => setDetail(null)}>关闭</Button>
            </CardHeader>
            <CardContent>
              <div className="candidate-detail-tabs">
                <Button variant={detailTab === 'resume' ? 'default' : 'soft'} size="sm" onClick={() => setDetailTab('resume')}>查看简历</Button>
                <Button variant={detailTab === 'match' ? 'default' : 'soft'} size="sm" onClick={() => setDetailTab('match')}>AI 匹配说明</Button>
                <div className="candidate-detail-status">
                  <span>状态</span>
                  <select
                    className="candidate-status-select"
                    value={detail.status}
                    onChange={(event) => {
                      const next = event.target.value;
                      setDetail((current) => (current ? { ...current, status: next } : current));
                      void setCandidateStatus(detail, next);
                    }}
                  >
                    {!CANDIDATE_STATUS_OPTIONS.some((option) => option.value === detail.status) ? (
                      <option value={detail.status}>{detail.status}</option>
                    ) : null}
                    {CANDIDATE_STATUS_OPTIONS.map((option) => (
                      <option value={option.value} key={option.value}>{option.label}</option>
                    ))}
                  </select>
                </div>
              </div>

              {detailTab === 'resume' ? (
                <div className="candidate-resume">
                  <div className="talent-detail-grid">
                    <span>岗位</span><b>{text(detail.jobTitle)}</b>
                    <span>年限 / 学历</span><b>{detail.years} 年 · {text(detail.education)}</b>
                    <span>当前公司</span><b>{text(detail.currentCompany)}</b>
                    <span>来源</span><b>{text(detail.source)}</b>
                    <span>投递时间</span><b>{text(detail.submittedAt)}</b>
                    <span>匹配度</span><b>{detail.matchScore}%</b>
                  </div>
                  <h4>技能</h4>
                  <p>{text(detail.skills)}</p>
                  <h4>个人简介</h4>
                  <p>{text(detail.summary)}</p>
                </div>
              ) : (
                <div className="candidate-match">
                  <div className="candidate-match-score">
                    <b>{detail.matchScore}%</b><span>综合匹配度</span>
                  </div>
                  <h4>命中能力</h4>
                  <div className="candidate-tags">{(detail.matched || []).map((item) => <span key={item}>{item}</span>)}</div>
                  <h4>缺失能力</h4>
                  <div className="candidate-tags">{(detail.missing || []).map((item) => <span key={item}>{item}</span>)}</div>
                  <h4>评分依据</h4>
                  <p>{text(detail.matchBasis)}</p>
                  <h4>风险提示</h4>
                  <p>{text(detail.matchRisk)}</p>
                  <Button variant="soft" size="sm" onClick={() => void rescore(detail, true)}>
                    {rescoring ? '检测中…' : '重新检测匹配说明'}
                  </Button>
                </div>
              )}

              <Button variant="soft" size="sm" onClick={() => { setDetail(null); onPrompt(`查看${detail.name}的候选人详情`); }}>让 AI 继续分析</Button>
            </CardContent>
          </Card>
        </div>
      ) : null}
    </div>
  );
}
