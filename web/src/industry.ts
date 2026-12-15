// 垂直行业 Demo 配置：一个行业 = 一个租户，前端只靠这张表驱动欢迎语、快捷指令与首页模块。
export interface IndustryMetric {
  label: string;
  value: string;
  hint: string;
}

export interface IndustryProfile {
  id: string;
  orgId: string;
  code: string;
  name: string;
  shortName: string;
  accent: string;
  welcome: string;
  description: string;
  prompts: string[];
  metrics: IndustryMetric[];
  skills: string[];
  tools: string[];
  approval: string;
  knowledge: string[];
}

export const INDUSTRY_PROFILES: IndustryProfile[] = [
  {
    id: 'hr-shared-service',
    orgId: 'hr-shared-service',
    code: 'HR SS',
    name: '招聘与 HR 共享服务',
    shortName: 'HR 共享',
    accent: '#2d5bd8',
    welcome: 'HRBP / 招聘负责人的筛选与协同工作台：先看匹配度，再做高风险动作。',
    description: '围绕 JD、简历、面试反馈与入职材料，把筛选、协同和审批串成一条可追溯流程。',
    prompts: [
      '筛选产品经理候选人',
      '生成高级销售 JD',
      '汇总面试反馈',
      '生成新人入职清单',
    ],
    metrics: [
      { label: '在招岗位', value: '--', hint: '开放中' },
      { label: '待筛简历', value: '--', hint: '待初筛' },
      { label: '今日面试', value: '--', hint: '已排期' },
      { label: '入职待办', value: '--', hint: '未完成' },
    ],
    skills: ['JD 生成', '简历评分', '面试问题生成', '入职清单生成'],
    tools: ['岗位库', '简历库', '面试反馈', '员工手册'],
    approval: '拒绝候选人、发 offer、发面试邀约必须人工确认',
    knowledge: ['招聘流程规范', '面试评价口径', '入职材料清单'],
  },
  {
    id: 'retail-ops',
    orgId: 'retail-ops',
    code: 'RETAIL',
    name: '电商零售运营',
    shortName: '零售运营',
    accent: '#3d70d7',
    welcome: '先看订单履约和退款风险，再决定今天的运营动作。',
    description: '围绕订单、客户与售后，把数据查询、异常识别和报表沉淀成运营工作台。',
    prompts: [
      '汇总最近订单状态，标出退款风险',
      '分析金牌客户近 30 天消费',
      '生成今日运营晨报',
      '把退款处理沉淀成可复用技能',
    ],
    metrics: [
      { label: '退款待处理', value: '2', hint: '48h 内跟进' },
      { label: '有效订单', value: '5', hint: '支付 / 已发货' },
      { label: '金牌客户', value: '2', hint: '优先保障' },
      { label: '客单价', value: '¥6,950', hint: '近 30 天' },
    ],
    skills: ['订单状态报表', '退款审批流程', '客户分层运营'],
    tools: ['订单摘要', '客户画像', '售后政策检索'],
    approval: '退款与改单需运营主管确认',
    knowledge: ['退款政策', '服务等级协议', '产品目录'],
  },
];

const DEFAULT_PROFILE: IndustryProfile = {
  id: 'general',
  orgId: '',
  code: 'AGENT',
  name: '通用企业 Agent',
  shortName: '通用工作台',
  accent: '#2d5bd8',
  welcome: '描述你要完成的任务，Agent 会在权限边界内执行。',
  description: '统一的对话工作台：查询业务数据、生成报告，并把处理过程沉淀成技能。',
  prompts: ['帮我查一下最近的订单', '按状态汇总订单数量', '帮我写一份报告', '把这次处理沉淀成技能'],
  metrics: [
    { label: '当前模式', value: '只读', hint: '默认权限' },
    { label: '技能库', value: '按需', hint: '可复用经验' },
    { label: '会话', value: '独立', hint: '按账号隔离' },
    { label: '审批', value: '受控', hint: '写操作需确认' },
  ],
  skills: ['订单状态报表', '退款审批流程'],
  tools: ['订单摘要', '客户查询', '资料检索'],
  approval: '写操作按租户规则进入人工审批',
  knowledge: ['退款政策', '服务等级协议', '产品目录'],
};

export function resolveIndustryProfile(tenant?: { orgId?: string; slug?: string; name?: string } | null): IndustryProfile {
  if (!tenant) return DEFAULT_PROFILE;
  return (
    INDUSTRY_PROFILES.find((item) => item.orgId === tenant.orgId || item.orgId === tenant.slug) ||
    (tenant.name ? { ...DEFAULT_PROFILE, shortName: tenant.name } : DEFAULT_PROFILE)
  );
}
