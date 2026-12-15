// HR 共享服务工作台：简历评分、日程、入职、人才库、背调与图文知识库。
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { api } from '../api';
import type { HrCandidate, HrDocument, HrDocumentResult, HrOverview } from '../types';
import { Modal } from './Overlay';
import type { HrSection } from './HrSidebar';

type ActionKind = 'invite' | 'offer' | 'reject' | 'shortlist' | 'background_check' | 'onboarding';

interface Props {
  orgId?: string;
  sessionId?: string;
  section: HrSection;
  onSection: (section: HrSection) => void;
  onPrompt: (text: string) => void;
  onOpenAudit: () => void;
  canAudit?: boolean;
  toast: (kind: 'ok' | 'warn' | 'err', text: string) => void;
}

const ACTION_LABEL: Record<ActionKind, string> = {
  invite: '发送面试邀约',
  offer: '发送 Offer',
  reject: '拒绝候选人',
  shortlist: '加入候选人清单',
  background_check: '发起背景调查',
  onboarding: '完成入职待办',
};

function defaultSchedule() {
  const date = new Date();
  date.setDate(date.getDate() + 1);
  return `${date.toISOString().slice(0, 10)} 10:00`;
}

function asText(value: unknown): string {
  return value === null || value === undefined ? '--' : String(value);
}

export default function HrWorkbench({
  orgId,
  sessionId,
  section,
  onSection,
  onPrompt,
  onOpenAudit,
  canAudit = true,
  toast,
}: Props) {
  const [overview, setOverview] = useState<HrOverview | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [jobId, setJobId] = useState('HR-JD-001');
  const [selected, setSelected] = useState<string[]>([]);
  const [scheduledAt, setScheduledAt] = useState(defaultSchedule);
  const [draft, setDraft] = useState('');
  const [detail, setDetail] = useState<HrCandidate | null>(null);
  const [confirmAction, setConfirmAction] = useState<ActionKind | null>(null);
  const [busy, setBusy] = useState(false);
  const [lastAudit, setLastAudit] = useState('');

  const [documents, setDocuments] = useState<HrDocument[]>([]);
  const [docTitle, setDocTitle] = useState('员工手册补充材料');
  const [docText, setDocText] = useState('');
  const [docImages, setDocImages] = useState<string[]>([]);
  const [docResult, setDocResult] = useState<HrDocumentResult | null>(null);
  const [docDetail, setDocDetail] = useState<HrDocument | null>(null);
  const [searchQuery, setSearchQuery] = useState('试用期目标');
  const [searchHits, setSearchHits] = useState<Array<{ documentId: string; chunkNo: number; content: string; score: number }>>([]);

  const load = useCallback(async () => {
    if (!orgId) return;
    setLoading(true);
    setError('');
    try {
      const data = await api.hrOverview(orgId);
      setOverview(data);
      const firstJob = data.jobs.find((job) => job.title === '产品经理');
      if (firstJob?.job_id) setJobId(String(firstJob.job_id));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }, [orgId]);

  const loadDocuments = useCallback(async () => {
    if (!orgId) return;
    try {
      setDocuments(await api.hrDocuments(orgId));
    } catch (err) {
      toast('err', (err as Error).message);
    }
  }, [orgId, toast]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (section === 'knowledge') void loadDocuments();
  }, [section, loadDocuments]);

  const candidates = useMemo(() => {
    const rows = overview?.candidates || [];
    const filtered = section === 'overview' || section === 'resumes' || section === 'talent'
      ? rows.filter((row) => row.jobId === jobId)
      : rows;
    return [...filtered].sort((a, b) => b.matchScore - a.matchScore);
  }, [overview, jobId, section]);

  const talentRows = useMemo(() => {
    const rows = section === 'talent' ? (overview?.talent || []) : overview?.candidates || [];
    return [...rows].sort((a, b) => b.matchScore - a.matchScore);
  }, [overview, section]);

  const selectedRows = candidates.filter((row) => selected.includes(row.resumeId));
  const targetIds = selectedRows.length
    ? selectedRows.map((row) => row.resumeId)
    : candidates.slice(0, 2).map((row) => row.resumeId);
  const riskText = (selectedRows.length ? selectedRows : candidates.slice(0, 2))
    .map((row) => `${row.name}：${row.matchRisk}`)
    .join('；');

  const toggle = (resumeId: string) => {
    setSelected((prev) => (prev.includes(resumeId) ? prev.filter((id) => id !== resumeId) : [...prev, resumeId]));
  };

  const createDraft = async () => {
    if (!orgId) return;
    setBusy(true);
    try {
      const result = await api.hrInviteDraft({ orgId, candidateIds: targetIds.join(','), scheduledAt });
      setDraft(result.markdown);
      toast('ok', '邀约邮件草稿已生成');
    } catch (err) {
      toast('err', (err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const runAction = async (action: ActionKind, explicitIds?: string[], note = '') => {
    if (!orgId) return;
    setBusy(true);
    try {
      const ids = explicitIds || targetIds;
      const result = await api.hrAction({
        orgId,
        sessionId: sessionId || '',
        action,
        candidateIds: ids.join(','),
        scheduledAt,
        note,
        confirm: true,
      });
      setLastAudit(`${ACTION_LABEL[action]}已记录审计：permission.ask / approval.allow / hr.action`);
      toast('ok', `${ACTION_LABEL[action]}已完成`);
      setConfirmAction(null);
      setSelected([]);
      await load();
      return result;
    } catch (err) {
      toast('err', (err as Error).message);
      return null;
    } finally {
      setBusy(false);
    }
  };

  const openDetail = async (resumeId: string) => {
    if (!orgId) return;
    try {
      setDetail(await api.hrCandidate(orgId, resumeId));
    } catch (err) {
      toast('err', (err as Error).message);
    }
  };

  const importImages = async (files: FileList | null) => {
    if (!files) return;
    const images = await Promise.all(
      Array.from(files)
        .filter((file) => file.type.startsWith('image/'))
        .map(
          (file) =>
            new Promise<string>((resolve) => {
              const reader = new FileReader();
              reader.onload = () => resolve(String(reader.result || ''));
              reader.readAsDataURL(file);
            }),
        ),
    );
    setDocImages(images);
  };

  const importDocument = async () => {
    if (!orgId) return;
    setBusy(true);
    try {
      const result = await api.hrDocumentImport({
        orgId,
        sessionId: sessionId || '',
        title: docTitle,
        text: docText,
        images: docImages,
      });
      setDocResult(result);
      toast('ok', result.status === 'skipped' ? '内容未变化，已跳过重复更新' : '文档已导入并完成增量向量化');
      await loadDocuments();
    } catch (err) {
      toast('err', (err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const openDocument = async (documentId: string) => {
    if (!orgId) return;
    try {
      setDocDetail(await api.hrDocumentDetail(orgId, documentId));
    } catch (err) {
      toast('err', (err as Error).message);
    }
  };

  const searchDocuments = async () => {
    if (!orgId) return;
    try {
      const result = await api.hrDocumentSearch({ orgId, query: searchQuery });
      setSearchHits(result.hits);
      toast('ok', `检索到 ${result.hits.length} 个分块`);
    } catch (err) {
      toast('err', (err as Error).message);
    }
  };

  const renderSectionBody = () => {
    if (section === 'jobs') {
      return (
        <div className="hr-table-wrap">
          <table className="hr-table compact" id="hrJobTable">
            <thead><tr><th>岗位</th><th>部门</th><th>层级</th><th>招聘负责人</th><th>地点</th><th>状态</th></tr></thead>
            <tbody>
              {(overview?.jobs || []).map((job) => (
                <tr key={String(job.job_id)}>
                  <td><b>{asText(job.title)}</b></td>
                  <td>{asText(job.department)}</td>
                  <td>{asText(job.level)}</td>
                  <td>{asText(job.owner)}</td>
                  <td>{asText(job.location)}</td>
                  <td><span className="badge mute">{asText(job.status)}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    }

    if (section === 'interviews') {
      return (
        <div className="hr-table-wrap">
          <table className="hr-table compact" id="hrInterviewTable">
            <thead><tr><th>候选人</th><th>时间</th><th>面试官</th><th>状态</th><th>风险提示</th></tr></thead>
            <tbody>
              {(overview?.interviews || []).map((row) => (
                <tr key={String(row.interview_id)}>
                  <td><b>{asText(row.candidate_name)}</b></td>
                  <td className="mono">{asText(row.scheduled_at)}</td>
                  <td>{asText(row.interviewer)}</td>
                  <td><span className="badge mute">{asText(row.status)}</span></td>
                  <td>{asText(row.risk)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    }

    if (section === 'onboarding') {
      return (
        <div className="hr-task-list" id="hrOnboardingList">
          {(overview?.onboarding || []).map((row) => (
            <div className="hr-task" key={String(row.task_id)} data-task-id={String(row.task_id)}>
              <div>
                <b>{asText(row.task)}</b>
                <small>{asText(row.employee_name)} · {asText(row.owner)} · {asText(row.due_at)}</small>
              </div>
              <span className="badge mute">{asText(row.status)}</span>
              <button
                className="btn ghost xs"
                type="button"
                disabled={busy || asText(row.status) === 'done'}
                onClick={() => void runAction('onboarding', [String(row.task_id)])}
              >
                标记完成
              </button>
            </div>
          ))}
        </div>
      );
    }

    if (section === 'knowledge') {
      return (
        <div className="hr-knowledge" id="hrKnowledge">
          <div className="hr-doc-form">
            <div className="hr-doc-grid">
              <label className="lab" htmlFor="hrDocTitle">文档标题</label>
              <input id="hrDocTitle" className="inp" value={docTitle} onChange={(event) => setDocTitle(event.target.value)} />
              <label className="lab" htmlFor="hrDocText">原文（完整保存，不截断）</label>
              <textarea id="hrDocText" className="ta" rows={5} value={docText} onChange={(event) => setDocText(event.target.value)} placeholder="粘贴岗位说明、面试记录或员工手册补充材料" />
              <label className="lab" htmlFor="hrDocImages">图文附件</label>
              <input id="hrDocImages" className="inp" type="file" accept="image/*" multiple onChange={(event) => void importImages(event.target.files)} />
            </div>
            <div className="hr-doc-actions">
              <button className="btn primary sm" type="button" id="hrDocImportBtn" disabled={busy} onClick={() => void importDocument()}>
                导入并增量向量化
              </button>
              <span className="mono">{docImages.length ? `已选择 ${docImages.length} 张图片` : '未选择图片'}</span>
            </div>
            {docResult ? (
              <p className="hr-audit-note mono" id="hrDocResult">
                {docResult.status === 'skipped'
                  ? docResult.reason
                  : `已写入 ${docResult.chunks} 个分块 / ${docResult.images} 张图片 / 原文 ${docResult.fullTextChars} 字符，存储于 ${docResult.vectorStore}`}
              </p>
            ) : null}
          </div>

          <div className="hr-doc-columns">
            <div className="hr-doc-list">
              <span className="hr-side-label">文档库</span>
              {documents.map((doc) => (
                <button className="hr-doc-item" type="button" key={doc.documentId} data-doc-id={doc.documentId} onClick={() => void openDocument(doc.documentId)}>
                  <b>{doc.title}</b>
                  <small>{doc.kind} · {doc.chunkCount} 分块 · {doc.imageCount} 图片</small>
                  <span>{doc.preview}</span>
                </button>
              ))}
            </div>
            <div className="hr-doc-search">
              <span className="hr-side-label">向量检索</span>
              <div className="hr-doc-search-row">
                <input className="inp" id="hrDocSearch" value={searchQuery} onChange={(event) => setSearchQuery(event.target.value)} />
                <button className="btn ghost sm" type="button" id="hrDocSearchBtn" onClick={() => void searchDocuments()}>检索</button>
              </div>
              {searchHits.map((hit) => (
                <div className="hr-hit" key={`${hit.documentId}-${hit.chunkNo}`}>
                  <span className="mono">{hit.documentId} / #{hit.chunkNo} / {hit.score}</span>
                  <p>{hit.content}</p>
                </div>
              ))}
            </div>
          </div>
        </div>
      );
    }

    return (
      <div className="hr-table-wrap">
        <table className="hr-table" id="hrCandidateTable">
          <thead>
            <tr>
              <th aria-label="选择" />
              <th>候选人</th>
              <th>年限 / 学历</th>
              <th>匹配度</th>
              <th>评分依据</th>
              <th>风险 / 待核实</th>
              <th>状态</th>
              <th aria-label="操作" />
            </tr>
          </thead>
          <tbody>
            {(section === 'talent' ? talentRows : candidates).map((row) => (
              <tr key={row.resumeId} data-candidate-id={row.resumeId}>
                <td>
                  <input type="checkbox" checked={selected.includes(row.resumeId)} onChange={() => toggle(row.resumeId)} aria-label={`选择${row.name}`} />
                </td>
                <td>
                  <button className="hr-name" type="button" onClick={() => void openDetail(row.resumeId)}>{row.name}</button>
                  <small className="mono">{row.resumeId}</small>
                </td>
                <td>{row.years} 年 · {row.education}</td>
                <td><b className="hr-score">{row.matchScore}%</b></td>
                <td><span className="hr-cell">{row.matchBasis}</span></td>
                <td><span className="hr-cell hr-risk">{row.matchRisk}</span></td>
                <td><span className="badge mute">{row.status}</span></td>
                <td><button className="btn ghost xs" type="button" onClick={() => void openDetail(row.resumeId)}>详情</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  };

  return (
    <section className="hr-workbench" id="hrWorkbench" aria-label="HR 共享服务工作台">
      {section === 'overview' ? (
        <div className="hr-metrics" id="hrMetrics">
          {(overview?.metrics || [
            { label: '在招岗位', value: '--', hint: '开放中' },
            { label: '待筛简历', value: '--', hint: '待初筛' },
            { label: '今日面试', value: '--', hint: '已排期' },
            { label: '入职待办', value: '--', hint: '未完成' },
          ]).map((metric) => (
            <div className="industry-metric" key={metric.label}>
              <span>{metric.label}</span>
              <b>{metric.value}</b>
            </div>
          ))}
        </div>
      ) : null}

      <div className="hr-panel">
        {section === 'overview' ? (
          <div className="hr-command-row" id="hrPanelQuickCommands">
            <button type="button" className="btn ghost sm" onClick={() => onPrompt('筛选产品经理候选人')}>筛选候选人</button>
            <button type="button" className="btn ghost sm" onClick={() => onPrompt('生成高级销售 JD')}>生成 JD</button>
            <button type="button" className="btn ghost sm" onClick={() => onPrompt('汇总面试反馈')}>面试反馈</button>
            <button type="button" className="btn ghost sm" onClick={() => onPrompt('生成新人入职清单')}>入职清单</button>
          </div>
        ) : null}

        {error ? <p className="pane-error">{error}</p> : null}

        <div className="hr-toolbar">
          <select
            id="hrDataTable"
            className="sel"
            aria-label="数据表"
            value={section}
            onChange={(event) => onSection(event.target.value as HrSection)}
          >
            <option value="overview">简历概览</option>
            <option value="jobs">在招岗位</option>
            <option value="resumes">简历管理</option>
            <option value="interviews">面试日程</option>
            <option value="onboarding">入职待办</option>
            <option value="talent">人才库</option>
            <option value="knowledge">知识库</option>
          </select>
          <select
            id="hrJobSelect"
            className="sel"
            aria-label="岗位"
            value={jobId}
            onChange={(event) => { setJobId(event.target.value); setSelected([]); }}
          >
            {(overview?.jobs || []).map((job) => (
              <option key={String(job.job_id)} value={String(job.job_id)}>{String(job.title)}</option>
            ))}
          </select>
          <input
            id="hrSchedule"
            className="inp"
            aria-label="面试时间"
            value={scheduledAt}
            onChange={(event) => setScheduledAt(event.target.value)}
          />
          <span className="hr-selected mono">{selectedRows.length || Math.min(2, candidates.length)} 人</span>
        </div>

        {loading ? <p className="pane-loading">正在加载候选人…</p> : null}
        {!loading && candidates.length === 0 && ['overview', 'resumes', 'talent'].includes(section) ? <p className="pane-empty">该岗位暂无简历。</p> : null}
        {renderSectionBody()}

        {section !== 'knowledge' ? (
          <div className="hr-actions">
            <button className="btn ghost" type="button" disabled={busy} onClick={() => void createDraft()}>生成邀约邮件草稿</button>
            <button className="btn primary" type="button" disabled={busy} onClick={() => setConfirmAction('invite')}>发送邀约</button>
            <button className="btn neutral" type="button" disabled={busy} onClick={() => void runAction('shortlist')}>加入候选人清单</button>
            <button className="btn neutral" type="button" disabled={busy} onClick={() => setConfirmAction('offer')}>发送 Offer</button>
            <button className="btn danger" type="button" disabled={busy} onClick={() => setConfirmAction('reject')}>拒绝候选人</button>
          </div>
        ) : null}

        {draft ? (
          <div className="hr-draft">
            <div className="hr-draft-head">
              <b>邀约邮件草稿</b>
              <button className="btn ghost xs" type="button" onClick={() => setDraft('')}>收起</button>
            </div>
            <textarea id="hrInviteDraft" className="ta" readOnly value={draft} rows={7} />
          </div>
        ) : null}

        {lastAudit ? (
          <p className="hr-audit-note mono">
            {lastAudit}
            {canAudit ? <button className="btn ghost xs" type="button" onClick={onOpenAudit}>查看审计</button> : null}
          </p>
        ) : null}
      </div>

      <Modal
        open={!!confirmAction}
        onClose={() => setConfirmAction(null)}
        title={confirmAction ? `确认${ACTION_LABEL[confirmAction]}` : ''}
        description="这是高风险写操作，确认后才会执行并写入审计。"
        footer={
          <>
            <button className="btn neutral" type="button" onClick={() => setConfirmAction(null)}>取消</button>
            <button className="btn primary" id="hrConfirmAction" type="button" disabled={busy} onClick={() => void runAction(confirmAction || 'invite')}>确认执行</button>
          </>
        }
      >
        <div className="hr-confirm">
          <p>候选人：{targetIds.join('、')}</p>
          <p>执行时间：{scheduledAt}</p>
          <p className="switch-note">风险提示：{riskText || '暂无明显风险'}</p>
        </div>
      </Modal>

      <Modal open={!!detail} onClose={() => setDetail(null)} title="候选人详情与画像" wide>
        {detail ? (
          <div className="hr-detail">
            <div className="hr-detail-head">
              <span className="account-avatar lg mono">{detail.name.slice(0, 1)}</span>
              <div>
                <b>{detail.name}</b>
                <span className="mono">{detail.resumeId} · {detail.jobTitle}</span>
              </div>
              <span className="hr-score lg">{detail.matchScore}%</span>
            </div>
            <dl className="hr-detail-grid">
              <div><dt>年限 / 学历</dt><dd>{detail.years} 年 · {detail.education}</dd></div>
              <div><dt>当前公司</dt><dd>{detail.currentCompany}</dd></div>
              <div><dt>来源</dt><dd>{detail.source}</dd></div>
              <div><dt>状态</dt><dd>{detail.status}</dd></div>
            </dl>
            <p className="hr-detail-summary">{detail.summary}</p>
            <p className="switch-note">{detail.matchBasis}；{detail.matchRisk}</p>
            {(detail.feedback || []).length ? (
              <div className="hr-feedback">
                <b>面试反馈</b>
                {(detail.feedback || []).map((item, index) => (
                  <p key={index}>
                    {String(item.interviewer || '')} · {String(item.score || '')} 分 · {String(item.recommendation || '')}
                    <br />{String(item.notes || '')}
                  </p>
                ))}
              </div>
            ) : null}
            <div className="hr-detail-actions">
              <button className="btn ghost sm" type="button" disabled={busy} onClick={() => void runAction('background_check', [detail.resumeId], 'HRBP 发起背景调查')}>
                发起背景调查
              </button>
            </div>
          </div>
        ) : null}
      </Modal>

      <Modal open={!!docDetail} onClose={() => setDocDetail(null)} title={docDetail?.title || '文档详情'} wide>
        {docDetail ? (
          <div className="hr-doc-detail">
            <p className="switch-note mono">{docDetail.documentId} · {docDetail.chunkCount} 分块 · {docDetail.imageCount} 图片</p>
            <pre>{docDetail.text}</pre>
            {(docDetail.images || []).length ? (
              <div className="hr-doc-images">
                {(docDetail.images || []).map((image, index) => <img key={index} src={image} alt={`附件 ${index + 1}`} />)}
              </div>
            ) : null}
          </div>
        ) : null}
      </Modal>
    </section>
  );
}
