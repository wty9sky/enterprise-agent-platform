// 发布/编辑职位弹窗：Arco 原生组件排版，蓝白色系。左侧完整表单，右侧 AI 生成面板。
import React, { useEffect, useState } from 'react';
import {
  Button,
  Checkbox,
  Form,
  Grid,
  Input,
  Modal as ArcoModal,
  Progress,
  Radio,
  Select,
  Space,
  Typography,
} from '@arco-design/web-react';
import { api } from '../api';
import { useApp } from '../state';
import { normalizeJobSettings, type JobSettings } from '../jobFields';
import type { CompanySetting, HrJob } from '../types';
import RichTextEditor from './RichTextEditor';

const { Option } = Select;
const { Row, Col } = Grid;

interface Draft {
  title: string;
  company: string;
  region: string;
  department: string;
  level: string;
  owner: string;
  headcount: string;
  description: string;
  explanation: string;
  responsibilities: string;
  requirements: string;
  tags: string;
  educationMin: string;
  educationMax: string;
  ageMin: string;
  ageMax: string;
  salaryMin: string;
  salaryMax: string;
  experienceMin: string;
  experienceMax: string;
  gender: string;
  majors: string;
}

const EMPTY_DRAFT: Draft = {
  title: '',
  company: '',
  region: '',
  department: '',
  level: 'P5',
  owner: '',
  headcount: '1',
  description: '',
  explanation: '',
  responsibilities: '',
  requirements: '',
  tags: '',
  educationMin: '本科',
  educationMax: '硕士',
  ageMin: '22',
  ageMax: '40',
  salaryMin: '',
  salaryMax: '',
  experienceMin: '3',
  experienceMax: '5',
  gender: '不限',
  majors: '',
};

const EDUCATIONS = ['高中', '大专', '本科', '硕士', '博士', '不限'];
const GENDERS = ['不限', '男', '女'];

const AI_FIELD_LABELS: Record<string, string> = {
  title: '岗位名称',
  company: '公司',
  department: '部门',
  requirement: '需求说明',
  description: '职位描述',
  responsibilities: '岗位职责',
  requirements: '任职要求',
  tags: '职位标签',
  level: '岗位层级',
  educationMin: '最低学历',
  educationMax: '最高学历',
  ageMin: '最低年龄',
  ageMax: '最高年龄',
  salaryMin: '最低月薪',
  salaryMax: '最高月薪',
  experienceMin: '最低经验年限',
  experienceMax: '最高经验年限',
  gender: '性别要求',
  majors: '专业要求',
  aiGenerated: 'AI 生成',
  usedHistory: '参考历史岗位',
  historyCount: '参考岗位数',
};

function draftFromJob(job: HrJob): Draft {
  const text = (value: unknown) => (value === null || value === undefined ? '' : String(value));
  return {
    title: job.title || '',
    company: job.company || '',
    region: job.region || '',
    department: job.department || '',
    level: job.level || '',
    owner: job.owner || '',
    headcount: String(job.headcount || 1),
    description: job.description || '',
    explanation: job.explanation || '',
    responsibilities: job.responsibilities || '',
    requirements: job.requirements || '',
    tags: Array.isArray(job.tags) ? job.tags.join('，') : '',
    educationMin: job.educationMin || '本科',
    educationMax: job.educationMax || '硕士',
    ageMin: text(job.ageMin) || '22',
    ageMax: text(job.ageMax) || '40',
    salaryMin: text(job.salaryMin),
    salaryMax: text(job.salaryMax),
    experienceMin: text(job.experienceMin) || '3',
    experienceMax: text(job.experienceMax) || '5',
    gender: job.gender || '不限',
    majors: job.majors || '',
  };
}

export default function JobDialog({
  orgId,
  job,
  onClose,
  onSaved,
}: {
  orgId: string;
  job?: HrJob | null;
  onClose: () => void;
  onSaved: () => Promise<void> | void;
}) {
  const { toast } = useApp();
  const editing = !!job;
  const [mode, setMode] = useState<'fill' | 'ai'>('fill');
  const [aiTitle, setAiTitle] = useState('');
  const [aiRequirement, setAiRequirement] = useState('');
  const [aiCompany, setAiCompany] = useState('');
  const [aiDepartment, setAiDepartment] = useState('');
  const [aiUseHistory, setAiUseHistory] = useState(false);
  const [aiDraft, setAiDraft] = useState<Draft | null>(null);
  const [aiResult, setAiResult] = useState<Record<string, unknown> | null>(null);
  const [aiJdMarkdown, setAiJdMarkdown] = useState('');
  const [generating, setGenerating] = useState(false);
  const [generatingProgress, setGeneratingProgress] = useState(0);
  const [draft, setDraft] = useState<Draft>(() => (job ? draftFromJob(job) : EMPTY_DRAFT));
  const [companies, setCompanies] = useState<CompanySetting[]>([]);
  const [jobSettings, setJobSettings] = useState<JobSettings>(() => normalizeJobSettings(undefined));
  const [customValues, setCustomValues] = useState<Record<string, string>>(() =>
    Object.fromEntries((job?.customFields || []).map((field) => [field.id, field.value || ''])),
  );
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let alive = true;
    api.orgSettings(orgId)
      .then((settings) => {
        if (!alive) return;
        setCompanies(settings.configJson?.companies || []);
        const configured = normalizeJobSettings(settings.configJson?.jobSettings);
        setJobSettings(configured);
        if (!editing) {
          setDraft((current) => {
            const next = { ...current };
            Object.keys(next).forEach((key) => {
              const value = configured.template[key];
              if (value !== undefined) (next as Record<string, string>)[key] = value;
            });
            return next;
          });
          setCustomValues(
            Object.fromEntries(configured.customFields.map((field) => [field.id, field.value || ''])),
          );
        }
      })
      .catch(() => undefined);
    return () => { alive = false; };
  }, [orgId, editing]);

  useEffect(() => {
    if (!generating) return;
    const timer = window.setInterval(() => {
      setGeneratingProgress((value) => Math.min(92, value + 8));
    }, 100);
    return () => window.clearInterval(timer);
  }, [generating]);

  const company = companies.find((item) => item.name === draft.company);
  const withCurrent = (options: string[], current: string) =>
    current && !options.includes(current) ? [current, ...options] : options;
  const set = <K extends keyof Draft>(key: K, value: Draft[K]) => {
    setDraft((current) => ({ ...current, [key]: value }));
  };
  const show = (key: string, node: React.ReactNode) =>
    jobSettings.fields.find((field) => field.key === key)?.enabled !== false ? node : null;

  const inputField = (key: keyof Draft, label: string, span = 8, placeholder = '') =>
    show(key, (
      <Col span={span} key={key}>
        <Form.Item label={label}>
          <Input
            value={draft[key]}
            placeholder={placeholder || undefined}
            onChange={(value) => set(key, value)}
          />
        </Form.Item>
      </Col>
    ));

  const numberField = (key: keyof Draft, label: string, span = 8, placeholder = '') =>
    show(key, (
      <Col span={span} key={key}>
        <Form.Item label={label}>
          <Input
            type="number"
            value={draft[key]}
            placeholder={placeholder || undefined}
            onChange={(value) => set(key, value)}
          />
        </Form.Item>
      </Col>
    ));

  const selectField = (
    key: keyof Draft,
    label: string,
    options: string[],
    span = 8,
    onPick?: (value: string) => void,
  ) =>
    show(key, (
      <Col span={span} key={key}>
        <Form.Item label={label}>
          <Select
            value={draft[key]}
            onChange={(value) => {
              set(key, value);
              onPick?.(value);
            }}
          >
            {options.map((item) => <Option value={item} key={item}>{item}</Option>)}
          </Select>
        </Form.Item>
      </Col>
    ));

  const generate = async () => {
    if (!aiTitle.trim()) { toast('err', '请填写岗位名称。'); return; }
    setGenerating(true);
    setGeneratingProgress(0);
    try {
      const [result] = await Promise.all([
        api.generateJobDraft({
          orgId,
          title: aiTitle.trim(),
          requirement: aiRequirement.trim(),
          company: aiCompany,
          department: aiDepartment,
          useHistory: aiUseHistory,
        }),
        new Promise<void>((resolve) => window.setTimeout(resolve, 520)),
      ]);
      setGeneratingProgress(100);
      const text = (value: unknown) => (value === null || value === undefined ? '' : String(value));
      setAiResult(result);
      setAiDraft({
        title: text(result.title) || aiTitle.trim(),
        company: text(result.company) || aiCompany,
        region: draft.region,
        department: text(result.department) || aiDepartment,
        level: text(result.level) || draft.level,
        owner: draft.owner,
        headcount: draft.headcount,
        description: text(result.description),
        explanation: text(result.explanation),
        responsibilities: text(result.responsibilities),
        requirements: text(result.requirements),
        tags: Array.isArray(result.tags) ? result.tags.join('，') : text(result.tags),
        educationMin: text(result.educationMin) || draft.educationMin,
        educationMax: text(result.educationMax) || draft.educationMax,
        ageMin: text(result.ageMin) || draft.ageMin,
        ageMax: text(result.ageMax) || draft.ageMax,
        salaryMin: text(result.salaryMin) || draft.salaryMin,
        salaryMax: text(result.salaryMax) || draft.salaryMax,
        experienceMin: text(result.experienceMin) || draft.experienceMin,
        experienceMax: text(result.experienceMax) || draft.experienceMax,
        gender: text(result.gender) || draft.gender,
        majors: text(result.majors),
      });
      setAiJdMarkdown(text(result.jdMarkdown));
    } catch (err) {
      toast('err', `生成失败：${(err as Error).message}`);
    } finally {
      setGenerating(false);
    }
  };

  const fillAiDraft = () => {
    if (!aiDraft) return;
    if (!aiDraft.title.trim()) { toast('err', '请填写职位名称。'); return; }
    setDraft({ ...aiDraft });
    toast('ok', '已填充到左侧表单，确认无误后提交');
  };

  const save = async () => {
    if (!draft.title.trim()) { toast('err', '请填写职位名称。'); return; }
    const missingCustom = jobSettings.customFields.find(
      (field) => field.visible && field.required && !(customValues[field.id] || '').trim(),
    );
    if (missingCustom) { toast('err', `请填写：${missingCustom.label}`); return; }
    setSaving(true);
    try {
      const payload = {
        orgId,
        title: draft.title.trim(),
        company: draft.company,
        region: draft.region,
        location: draft.region,
        department: draft.department,
        level: draft.level,
        owner: draft.owner,
        headcount: Number(draft.headcount) || 1,
        description: draft.description,
        explanation: draft.explanation,
        responsibilities: draft.responsibilities,
        requirements: draft.requirements,
        tags: draft.tags.split(/[,，]/).map((item) => item.trim()).filter(Boolean),
        educationMin: draft.educationMin,
        educationMax: draft.educationMax,
        ageMin: Number(draft.ageMin) || 0,
        ageMax: Number(draft.ageMax) || 0,
        salaryMin: Number(draft.salaryMin) || 0,
        salaryMax: Number(draft.salaryMax) || 0,
        experienceMin: Number(draft.experienceMin) || 0,
        experienceMax: Number(draft.experienceMax) || 0,
        gender: draft.gender,
        majors: draft.majors,
        customFields: jobSettings.customFields
          .filter((field) => field.visible)
          .map((field) => ({ ...field, value: customValues[field.id] || '' })),
        aiGenerated: mode === 'ai',
        status: editing && job ? job.status || 'open' : 'open',
      };
      if (editing && job) await api.updateJob(job.job_id, payload);
      else await api.createJob(payload);
      await onSaved();
      toast('ok', `职位「${draft.title.trim()}」${editing ? '已更新' : '已发布'}`);
      onClose();
    } catch (err) {
      toast('err', `保存失败：${(err as Error).message}`);
    } finally {
      setSaving(false);
    }
  };

  return (
    <ArcoModal
      visible
      title={editing ? '编辑职位' : '添加职位'}
      onCancel={onClose}
      className="job-arco-modal"
      style={{
        width: 'calc(100vw - 32px)',
        height: 'calc(100vh - 32px)',
        maxWidth: 'none',
        maxHeight: 'calc(100vh - 32px)',
      }}
      footer={
        <Space>
          <Button onClick={onClose}>取消</Button>
          <Button type="primary" loading={saving} onClick={() => void save()}>
            {editing ? '保存修改' : '添加职位'}
          </Button>
        </Space>
      }
    >
      <div className="job-dialog-root">
        {!editing ? (
          <Radio.Group
            type="button"
            value={mode}
            onChange={(value) => setMode(value as 'fill' | 'ai')}
          >
            <Radio value="fill">填写</Radio>
            <Radio value="ai">AI生成</Radio>
          </Radio.Group>
        ) : null}

        <div className={`job-dialog-shell${mode === 'ai' ? ' with-ai' : ''}`}>
          <div className="job-dialog-main">
            <Form layout="vertical">
              <Typography.Text style={{ display: 'block', margin: '0 0 12px', fontWeight: 600 }}>
                基础信息
              </Typography.Text>
              <Row gutter={16}>
                {inputField('title', '职位名称 / TITLE', 8)}
                {selectField(
                  'company',
                  '公司 / COMPANY',
                  companies.map((item) => item.name),
                  8,
                  () => setDraft((current) => ({ ...current, region: '', department: '' })),
                )}
                {selectField('region', '职位地区 / REGION', withCurrent(company?.regions || [], draft.region), 8)}
                {selectField('department', '职位部门 / DEPARTMENT', withCurrent(company?.departments || [], draft.department), 8)}
                {selectField('level', '岗位层级 / LEVEL', withCurrent(jobSettings.levels, draft.level), 8)}
                {numberField('headcount', '招聘人数 / HEADCOUNT', 8)}
                {inputField('owner', '负责人 / OWNER', 8)}
                {inputField('tags', '职位标签 / TAGS', 8, '用逗号分隔，例如：SaaS，需求分析')}
              </Row>

              <Typography.Text style={{ display: 'block', margin: '16px 0 12px', fontWeight: 600 }}>
                任职条件
              </Typography.Text>
              <Row gutter={16}>
                {selectField('educationMin', '最低学历', withCurrent(EDUCATIONS, draft.educationMin), 8)}
                {selectField('educationMax', '最高学历', withCurrent(EDUCATIONS, draft.educationMax), 8)}
                {numberField('ageMin', '最低年龄', 8)}
                {numberField('ageMax', '最高年龄', 8)}
                {numberField('salaryMin', '最低月薪（元）', 8, '15000')}
                {numberField('salaryMax', '最高月薪（元）', 8, '30000')}
                {numberField('experienceMin', '经验年限（最低）', 8)}
                {numberField('experienceMax', '经验年限（最高）', 8)}
                {selectField('gender', '性别要求', withCurrent(GENDERS, draft.gender), 8)}
                {inputField('majors', '专业要求 / MAJORS', 8, '按学历阶段写明对应专业')}
              </Row>
              {jobSettings.customFields.filter((field) => field.visible).length ? (
                <Typography.Text style={{ display: 'block', margin: '16px 0 12px', fontWeight: 600 }}>
                  自定义字段
                </Typography.Text>
              ) : null}
              <Row gutter={16}>
                {jobSettings.customFields.filter((field) => field.visible).map((field) => (
                  <Col span={8} key={field.id}>
                    <Form.Item label={field.label}>
                      {field.type === 'select' ? (
                        <Select
                          value={customValues[field.id] || ''}
                          placeholder="请选择"
                          onChange={(value) => setCustomValues((current) => ({ ...current, [field.id]: value }))}
                        >
                          {field.options.map((option) => <Option value={option} key={option}>{option}</Option>)}
                        </Select>
                      ) : (
                        <Input
                          type={field.type === 'number' ? 'number' : undefined}
                          value={customValues[field.id] || ''}
                          placeholder={field.options.join('，') || undefined}
                          onChange={(value) => setCustomValues((current) => ({ ...current, [field.id]: value }))}
                        />
                      )}
                    </Form.Item>
                  </Col>
                ))}
              </Row>

              <Typography.Text style={{ display: 'block', margin: '16px 0 12px', fontWeight: 600 }}>
                JD 内容
              </Typography.Text>
              {show('description', (
                <Form.Item label="职位描述 / DESCRIPTION">
                  <RichTextEditor value={draft.description} onChange={(html) => set('description', html)} minHeight={110} placeholder="填写职位描述…" />
                </Form.Item>
              ))}
              {show('explanation', (
                <Form.Item label="职位说明 / EXPLANATION">
                  <RichTextEditor value={draft.explanation} onChange={(html) => set('explanation', html)} minHeight={110} placeholder="填写职位说明…" />
                </Form.Item>
              ))}
              {show('responsibilities', (
                <Form.Item label="岗位职责 / RESPONSIBILITIES">
                  <RichTextEditor value={draft.responsibilities} onChange={(html) => set('responsibilities', html)} minHeight={140} placeholder="填写岗位职责…" />
                </Form.Item>
              ))}
              {show('requirements', (
                <Form.Item label="任职要求 / REQUIREMENTS">
                  <RichTextEditor value={draft.requirements} onChange={(html) => set('requirements', html)} minHeight={140} placeholder="填写任职要求…" />
                </Form.Item>
              ))}
            </Form>
          </div>

          {mode === 'ai' ? (
            <div className="job-dialog-ai">
              <div className="job-ai-head">
                <Typography.Text style={{ fontWeight: 600 }}>AI 生成信息</Typography.Text>
                <Button size="mini" onClick={() => setMode('fill')}>收起</Button>
              </div>
              <Form layout="vertical">
                <Form.Item label="岗位名称">
                  <Input
                    value={aiTitle}
                    placeholder="例如：高级销售"
                    onChange={setAiTitle}
                  />
                </Form.Item>
                <Form.Item label="公司">
                  <Select
                    value={aiCompany}
                    allowClear
                    placeholder="请选择公司"
                    onChange={(value) => {
                      setAiCompany(String(value || ''));
                      setAiDepartment('');
                    }}
                  >
                    {companies.map((item) => <Option value={item.name} key={item.name}>{item.name}</Option>)}
                  </Select>
                </Form.Item>
                <Form.Item label="部门">
                  <Select
                    value={aiDepartment}
                    allowClear
                    placeholder="请选择部门"
                    onChange={(value) => setAiDepartment(String(value || ''))}
                  >
                    {withCurrent(
                      companies.find((item) => item.name === aiCompany)?.departments || [],
                      aiDepartment,
                    ).map((item) => <Option value={item} key={item}>{item}</Option>)}
                  </Select>
                </Form.Item>
                <Form.Item label="岗位需求说明" extra="可写多条，用换行或分号分隔">
                  <Input.TextArea
                    value={aiRequirement}
                    rows={4}
                    placeholder="例如：负责企业客户交付；熟悉 SaaS 产品；可接受短期出差"
                    onChange={setAiRequirement}
                  />
                </Form.Item>
                <Form.Item>
                  <Checkbox checked={aiUseHistory} onChange={(checked) => setAiUseHistory(checked)}>
                    参考历史同岗位的信息
                  </Checkbox>
                </Form.Item>
              </Form>
              <Button type="primary" long loading={generating} onClick={() => void generate()}>
                AI生成
              </Button>

              {generating ? (
                <Space direction="vertical" size={6} style={{ width: '100%' }}>
                  <Typography.Text type="secondary">正在根据提交的信息生成 JD…</Typography.Text>
                  <Progress percent={generatingProgress} size="small" />
                </Space>
              ) : null}

              {aiResult && !generating ? (
                <Space direction="vertical" size={10} style={{ width: '100%' }}>
                  <Typography.Text style={{ fontWeight: 600 }}>生成字段预览</Typography.Text>
                  <div className="job-ai-fields">
                    {Object.entries(aiResult)
                      .filter(([key]) => key !== 'jdMarkdown')
                      .map(([key, value]) => (
                        <div className="job-ai-field" key={key}>
                          <span className="job-ai-field-label">{AI_FIELD_LABELS[key] || key}</span>
                          <span className="job-ai-field-value">
                            {Array.isArray(value)
                              ? value.join('，')
                              : typeof value === 'boolean'
                                ? (value ? '是' : '否')
                                : value === null || value === undefined ? '' : String(value)}
                          </span>
                        </div>
                      ))}
                  </div>
                  <Typography.Text style={{ fontWeight: 600 }}>JD 预览</Typography.Text>
                  <pre className="job-jd-preview">{aiJdMarkdown}</pre>
                  <Space>
                    <Button type="primary" onClick={fillAiDraft}>确认无误，填充左侧表单</Button>
                    <Button onClick={() => void generate()}>重新生成</Button>
                  </Space>
                </Space>
              ) : null}
            </div>
          ) : null}
        </div>
      </div>
    </ArcoModal>
  );
}
