"""演示数据初始化：业务数据、技能、租户人设与工作区文件。

这里每一步都是幂等的。重复启动不会写出重复行，也不会覆盖运维改过的内容。
"""

from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app import hr_docs
from app.config import settings
from app.tenancy import TenantContext

BUSINESS_SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    status TEXT NOT NULL,
    amount REAL NOT NULL,
    currency TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS customers (
    customer_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    name TEXT NOT NULL,
    tier TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS job_descriptions (
    job_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    title TEXT NOT NULL,
    department TEXT NOT NULL,
    level TEXT NOT NULL,
    headcount INTEGER NOT NULL DEFAULT 1,
    owner TEXT NOT NULL,
    location TEXT NOT NULL,
    requirements TEXT NOT NULL,
    responsibilities TEXT NOT NULL,
    status TEXT NOT NULL,
    extra_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS resumes (
    resume_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    name TEXT NOT NULL,
    years INTEGER NOT NULL,
    education TEXT NOT NULL,
    current_company TEXT NOT NULL,
    skills TEXT NOT NULL,
    source TEXT NOT NULL,
    summary TEXT NOT NULL,
    status TEXT NOT NULL,
    submitted_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS interviews (
    interview_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    resume_id TEXT NOT NULL,
    scheduled_at TEXT NOT NULL,
    interviewer TEXT NOT NULL,
    status TEXT NOT NULL,
    risk TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS interview_feedback (
    feedback_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    resume_id TEXT NOT NULL,
    interviewer TEXT NOT NULL,
    score INTEGER NOT NULL,
    recommendation TEXT NOT NULL,
    notes TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS onboarding_tasks (
    task_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    employee_name TEXT NOT NULL,
    job_id TEXT NOT NULL,
    task TEXT NOT NULL,
    owner TEXT NOT NULL,
    due_at TEXT NOT NULL,
    status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS background_checks (
    check_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    resume_id TEXT NOT NULL,
    vendor TEXT NOT NULL,
    status TEXT NOT NULL,
    risk TEXT NOT NULL,
    result TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS hr_documents (
    doc_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    title TEXT NOT NULL,
    kind TEXT NOT NULL,
    content_json TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    image_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS hr_doc_titles (
    org_id TEXT NOT NULL,
    title TEXT NOT NULL,
    doc_id TEXT NOT NULL,
    PRIMARY KEY (org_id, title)
);
"""

_SEED_ROWS: dict[str, dict[str, Any]] = {
    "acme": {
        "customers": [
            ("c-1001", "星河科技", "gold"),
            ("c-1002", "云图设计", "silver"),
            ("c-1003", "蓝湾贸易", "gold"),
        ],
        "orders": [
            ("SO-24001", "c-1001", "paid", 12800.0),
            ("SO-24002", "c-1002", "paid", 4200.0),
            ("SO-24003", "c-1001", "shipped", 9600.0),
            ("SO-24004", "c-1003", "refund_pending", 2200.0),
            ("SO-24005", "c-1002", "paid", 7800.0),
            ("SO-24006", "c-1003", "cancelled", 1500.0),
            ("SO-24007", "c-1001", "shipped", 15600.0),
            ("SO-24008", "c-1002", "paid", 3100.0),
        ],
    },
    "globex": {
        "customers": [
            ("g-2001", "北辰制造", "enterprise"),
            ("g-2002", "远航物流", "enterprise"),
        ],
        "orders": [
            ("GO-31001", "g-2001", "paid", 45800.0),
            ("GO-31002", "g-2002", "shipped", 23100.0),
            ("GO-31003", "g-2001", "refund_pending", 8700.0),
            ("GO-31004", "g-2002", "paid", 12300.0),
            ("GO-31005", "g-2001", "cancelled", 5600.0),
        ],
    },
    "internal": {
        "customers": [("i-3001", "内部研发", "internal")],
        "orders": [("IO-41001", "i-3001", "paid", 0.0)],
    },
    "retail-ops": {
        "customers": [
            ("r-1001", "悦购会员", "gold"),
            ("r-1002", "轻享生活", "silver"),
            ("r-1003", "橙心家居", "gold"),
        ],
        "orders": [
            ("RO-51001", "r-1001", "paid", 12800.0),
            ("RO-51002", "r-1002", "shipped", 4200.0),
            ("RO-51003", "r-1001", "refund_pending", 9600.0),
            ("RO-51004", "r-1003", "paid", 2200.0),
            ("RO-51005", "r-1002", "refund_pending", 7800.0),
            ("RO-51006", "r-1003", "shipped", 1500.0),
            ("RO-51007", "r-1001", "paid", 15600.0),
            ("RO-51008", "r-1002", "cancelled", 3100.0),
        ],
    },
    "finance-compliance": {
        "customers": [
            ("f-2001", "市场部", "cost_center"),
            ("f-2002", "研发部", "cost_center"),
            ("f-2003", "销售部", "cost_center"),
            ("f-2004", "行政部", "cost_center"),
        ],
        "orders": [
            ("EX-61001", "f-2001", "pending", 8800.0),
            ("EX-61002", "f-2002", "approved", 36000.0),
            ("EX-61003", "f-2003", "reimbursed", 12400.0),
            ("EX-61004", "f-2001", "pending", 6200.0),
            ("EX-61005", "f-2004", "rejected", 1800.0),
            ("EX-61006", "f-2002", "pending", 9600.0),
            ("EX-61007", "f-2003", "approved", 52000.0),
        ],
    },
    "hr-shared-service": {
        "customers": [
            ("h-3001", "产品经理", "position"),
            ("h-3002", "前端工程师", "position"),
            ("h-3003", "视觉设计师", "position"),
            ("h-3004", "数据分析师", "position"),
        ],
        "orders": [
            ("HR-71001", "h-3001", "screening", 0.0),
            ("HR-71002", "h-3002", "interview", 0.0),
            ("HR-71003", "h-3003", "offer", 0.0),
            ("HR-71004", "h-3002", "screening", 0.0),
            ("HR-71005", "h-3004", "interview", 0.0),
            ("HR-71006", "h-3001", "onboarding", 0.0),
        ],
    },
}

_HR_JOBS: tuple[tuple[str, str, str, str, int, str, str, str, str, str], ...] = (
    (
        "HR-JD-001", "产品经理", "产品中心", "P6", 2, "许岚", "上海",
        "B端产品、SaaS、需求分析、用户研究、原型设计、数据分析、跨部门协作、增长",
        "负责 B 端产品规划、需求分析和跨团队交付，持续跟踪数据结果与客户反馈。",
        "open",
    ),
    (
        "HR-JD-002", "高级销售", "销售中心", "P7", 1, "李昂", "北京",
        "大客户销售、SaaS、商机挖掘、谈判、客户成功、销售预测、跨部门协作、回款",
        "负责大客户商机挖掘、方案谈判与回款闭环，联动交付团队提升客户续约。",
        "open",
    ),
    (
        "HR-JD-003", "前端工程师", "研发中心", "P5", 2, "许岚", "深圳",
        "React、TypeScript、组件库、性能优化、工程化、可视化、跨部门协作、测试",
        "负责控制台前端研发、组件沉淀、性能与可访问性优化。",
        "open",
    ),
    (
        "HR-JD-004", "视觉设计师", "设计中心", "P5", 1, "许岚", "上海",
        "设计系统、交互设计、用户研究、品牌视觉、原型设计、数据驱动、跨部门协作、动效",
        "负责品牌与产品视觉、设计系统维护以及关键流程的交互设计。",
        "open",
    ),
)

_HR_RESUMES: tuple[tuple[str, str, str, int, str, str, str, str, str], ...] = (
    ("HR-CV-001", "HR-JD-001", "张敏", 8, "硕士", "星环科技", "B端产品、SaaS、需求分析、用户研究、原型设计、数据分析、跨部门协作、增长", "BOSS直聘", "主导过 SaaS 增长与续约项目，能独立负责完整产品生命周期。"),
    ("HR-CV-002", "HR-JD-001", "李伟", 6, "本科", "云启软件", "B端产品、SaaS、需求分析、用户研究、原型设计、数据分析、跨部门协作", "猎聘", "长期负责 B 端工作流产品，跨团队推动能力稳定。"),
    ("HR-CV-003", "HR-JD-001", "王芳", 7, "硕士", "北辰数据", "B端产品、SaaS、需求分析、原型设计、数据分析、跨部门协作、增长", "内推", "数据驱动增长经验充分，用户研究覆盖较少。"),
    ("HR-CV-004", "HR-JD-001", "陈浩", 5, "本科", "蓝湾网络", "B端产品、需求分析、用户研究、原型设计、数据分析、跨部门协作", "拉勾", "需求分析与原型能力扎实，暂无 SaaS 背景。"),
    ("HR-CV-005", "HR-JD-001", "赵静", 9, "硕士", "橙心科技", "B端产品、SaaS、需求分析、用户研究、数据分析、跨部门协作、增长", "猎聘", "增长与商业化经验丰富，原型设计需核实。"),
    ("HR-CV-006", "HR-JD-001", "刘洋", 4, "本科", "轻享生活", "B端产品、需求分析、原型设计、数据分析、跨部门协作", "BOSS直聘", "执行能力强，缺少 SaaS 与用户研究经验。"),
    ("HR-CV-007", "HR-JD-001", "孙倩", 6, "本科", "远航物流", "SaaS、用户研究、原型设计、数据分析、跨部门协作、增长", "内推", "增长项目经验丰富，B 端产品经历需核实。"),
    ("HR-CV-008", "HR-JD-001", "周航", 3, "本科", "悦购科技", "B端产品、需求分析、原型设计、数据分析", "BOSS直聘", "基础能力完整，跨部门协同与增长经验有限。"),
    ("HR-CV-009", "HR-JD-001", "吴迪", 7, "硕士", "智造云", "B端产品、SaaS、需求分析、跨部门协作、增长", "猎聘", "业务理解较好，用户研究与原型能力缺失。"),
    ("HR-CV-010", "HR-JD-001", "林悦", 5, "本科", "云图设计", "需求分析、用户研究、原型设计、数据分析", "拉勾", "设计与研究背景，B 端 SaaS 经验需重点核实。"),
    ("HR-CV-011", "HR-JD-002", "郑凯", 8, "本科", "启明销售", "大客户销售、SaaS、商机挖掘、谈判、客户成功、销售预测、跨部门协作、回款", "猎聘", "大客户闭环完整，带过 6 人销售小组。"),
    ("HR-CV-012", "HR-JD-002", "何欣", 6, "本科", "蓝湾贸易", "大客户销售、商机挖掘、谈判、客户成功、回款", "BOSS直聘", "客户成功与回款表现稳定，销售预测需核实。"),
    ("HR-CV-013", "HR-JD-003", "蒋楠", 6, "本科", "云启软件", "React、TypeScript、组件库、性能优化、工程化、跨部门协作、测试", "内推", "控制台与组件库经验丰富。"),
)

_HR_INTERVIEWS: tuple[tuple[str, str, str, str, str], ...] = (
    ("HR-IV-001", "HR-CV-001", "09:30", "许岚", "高匹配，重点核实薪酬预期"),
    ("HR-IV-002", "HR-CV-002", "11:00", "李昂", "缺少增长经验"),
    ("HR-IV-003", "HR-CV-005", "15:30", "许岚", "需核实原型设计能力"),
)

_HR_FEEDBACK: tuple[tuple[str, str, str, int, str, str], ...] = (
    ("HR-FB-001", "HR-CV-001", "许岚", 92, "strong_hire", "SaaS 增长案例完整，跨部门协同证据充分。"),
    ("HR-FB-002", "HR-CV-002", "李昂", 84, "hire", "B 端需求判断稳定，增长经验需补充。"),
    ("HR-FB-003", "HR-CV-003", "赵明", 79, "hire", "数据意识强，用户研究样本偏少。"),
    ("HR-FB-004", "HR-CV-005", "许岚", 76, "lean_hire", "业务经验强，原型与交付深度待核实。"),
)

_HR_ONBOARDING: tuple[tuple[str, str, str, str, str, str], ...] = (
    ("HR-OB-001", "张敏", "HR-JD-001", "提交学历与离职证明", "HRBP", "pending"),
    ("HR-OB-002", "张敏", "HR-JD-001", "开通邮箱与代码仓库权限", "IT", "pending"),
    ("HR-OB-003", "张敏", "HR-JD-001", "确认导师与 30 天目标", "许岚", "pending"),
    ("HR-OB-004", "蒋楠", "HR-JD-003", "提交银行账户信息", "HRBP", "pending"),
    ("HR-OB-005", "蒋楠", "HR-JD-003", "安排研发环境与安全培训", "IT", "pending"),
    ("HR-OB-006", "蒋楠", "HR-JD-003", "确认试用期里程碑", "研发负责人", "pending"),
)

_HR_BACKGROUND_CHECKS: tuple[tuple[str, str, str, str, str, str], ...] = (
    ("HR-BC-001", "HR-CV-001", "星环科技", "completed", "无异常", "履历与学历信息一致，离职原因已确认。"),
    ("HR-BC-002", "HR-CV-005", "橙心科技", "in_review", "待核实", "任职时间与简历存在差异，需HRBP复核。"),
    ("HR-BC-003", "HR-CV-011", "启明销售", "pending", "未开始", "待候选人授权后启动。"),
)

_HR_HANDBOOK = """# HR 共享服务员工手册（演示版）

## 入职材料
入职当天需提交身份证明、学历证明、离职证明与银行账户信息。材料由 HRBP 核验，敏感证件只在加密目录中保存，不在对话里回显证件号码。

## 系统权限
邮箱、协同文档、代码仓库与业务系统权限按岗位分组开通。研发岗位默认加入安全培训与代码评审流程，设计岗位加入设计系统工作区。

## 试用期目标
入职后 7 天内确认导师，30 天内完成首月目标对齐，60 天与 90 天分别复盘一次。所有里程碑写入入职待办，完成后由 HRBP 归档。

## 背景调查
候选人在发 Offer 前完成背景调查。背调结论分为无异常、待核实与有风险；待核实必须由 HRBP 复核后才能继续推进。

## 高风险动作
面试邀约、发送 Offer、拒绝候选人都必须人工确认。Agent 只能生成草稿与风险提示，不能自主发送外部沟通。
"""

_DEMO_SKILLS: dict[str, list[dict[str, str]]] = {
    "acme": [
        {
            "name": "order-status-report",
            "description": "按状态汇总租户订单并生成 Markdown 报表",
            "content": (
                "# 订单状态报表\n\n"
                "1. 调用 `sql_query` 执行 `SELECT status, COUNT(*) AS count, SUM(amount) AS amount "
                "FROM orders GROUP BY status`。\n"
                "2. 结果按 count 倒序解释，金额保留两位小数。\n"
                "3. 对齐 `refund_pending` 的单量，提醒运营跟进。\n"
                "4. 超过 6 行时只给前三行加总计。\n"
            ),
        },
        {
            "name": "refund-approval-flow",
            "description": "退款类问题先核实订单，再走人工审批",
            "content": (
                "# 退款处理\n\n"
                "1. 用 `sql_query` 查订单状态与金额，确认属于本租户。\n"
                "2. 说明退款金额与依据，不要直接承诺到账时间。\n"
                "3. 涉及写库的动作交给人工作业，Agent 只给出建议。\n"
            ),
        },
    ],
    "globex": [
        {
            "name": "manufacturing-order-audit",
            "description": "核对制造订单状态与金额一致性",
            "content": (
                "# 制造订单核对\n\n"
                "1. 查询订单与客户表，按 `status` 分组。\n"
                "2. 对大额订单（>20000）逐单标注客户等级。\n"
                "3. 输出差异清单，等待人工确认后再落盘。\n"
            ),
        }
    ],
    "internal": [],
    "retail-ops": [
        {
            "name": "retail-order-health",
            "description": "汇总订单状态并识别退款与取消风险",
            "content": (
                "# 零售订单健康度\n\n"
                "1. 调用 `mcp__builtin_business__order_summary` 获取状态分布。\n"
                "2. 调用 `mcp__builtin_business__recent_orders` 核对最近订单。\n"
                "3. 对 `refund_pending` 按金额降序排列，给出需要优先跟进的订单。\n"
                "4. 写报表前先说明口径，退款结论必须经过人工审批。\n"
            ),
        },
        {
            "name": "retail-customer-segmentation",
            "description": "按客户分层解释消费差异并给出运营动作",
            "content": (
                "# 零售客户分层\n\n"
                "1. 用 `mcp__builtin_business__customer_lookup` 查询客户。\n"
                "2. 结合订单金额按 gold / silver 分层说明差异。\n"
                "3. 对 gold 客户优先给出保有动作，silver 客户给出提升动作。\n"
            ),
        },
        {
            "name": "retail-refund-playbook",
            "description": "退款问题先核实订单，再提交人工审批建议",
            "content": (
                "# 退款处理手册\n\n"
                "1. 查询订单状态与金额，确认订单属于当前租户。\n"
                "2. 对照工作区 `knowledge/退款政策.md` 判断可否退款。\n"
                "3. 输出建议金额、依据与待确认事项，不承诺到账时间。\n"
            ),
        },
    ],
    "finance-compliance": [
        {
            "name": "expense-risk-review",
            "description": "汇总费用单据并标注需要复核的异常项",
            "content": (
                "# 费用风险审查\n\n"
                "1. 调用 `mcp__builtin_business__expense_summary` 按部门汇总。\n"
                "2. 标记 `pending`、`rejected` 与金额超过 5000 的单据。\n"
                "3. 对照 `knowledge/费用报销制度.md` 解释依据。\n"
                "4. 不直接审单，结论只作为财务复核建议。\n"
            ),
        },
        {
            "name": "budget-variance-brief",
            "description": "生成预算偏差简报，区分部门与费用状态",
            "content": (
                "# 预算偏差简报\n\n"
                "1. 从费用汇总里找出金额最高的部门与状态。\n"
                "2. 解释偏差时区分已入账与待审批金额。\n"
                "3. 输出不超过五条要点，写入工作区前请求确认。\n"
            ),
        },
        {
            "name": "travel-invoice-check",
            "description": "按发票核验规则检查差旅费用材料",
            "content": (
                "# 差旅票据核验\n\n"
                "1. 读取 `knowledge/发票核验规则.md` 的必填字段。\n"
                "2. 逐项核对费用单信息，缺失字段给出补充清单。\n"
                "3. 不修改原始单据，只输出核验意见。\n"
            ),
        },
    ],
    "hr-shared-service": [
        {
            "name": "jd-generation",
            "description": "按岗位生成结构化 JD 草稿与发布前风险提示",
            "content": (
                "# JD 生成\n\n"
                "1. 调用 `mcp__builtin_business__hr_generate_jd` 获取岗位草稿。\n"
                "2. 对照岗位库确认层级、汇报关系与薪酬区间。\n"
                "3. 只输出草稿，发布前必须 HRBP 确认。\n"
            ),
        },
        {
            "name": "resume-scoring",
            "description": "按 JD 关键能力对简历评分、排序并给出依据与风险",
            "content": (
                "# 简历评分\n\n"
                "1. 调用 `mcp__builtin_business__hr_resume_match` 获取匹配表。\n"
                "2. 按匹配度降序解释，优先看命中项与缺失项。\n"
                "3. 不直接拒绝候选人；拒绝必须人工确认。\n"
            ),
        },
        {
            "name": "interview-question-generation",
            "description": "根据候选人与 JD 缺口生成结构化面试问题",
            "content": (
                "# 面试问题生成\n\n"
                "1. 读取候选人评分依据与风险项。\n"
                "2. 按专业能力、协作能力、岗位匹配各出 2 个问题。\n"
                "3. 问题必须可验证，避免主观标签。\n"
            ),
        },
        {
            "name": "onboarding-checklist",
            "description": "根据入职材料清单生成待办列表",
            "content": (
                "# 入职清单生成\n\n"
                "1. 调用 `mcp__builtin_business__hr_onboarding_tasks` 获取待办。\n"
                "2. 按材料、系统权限、首周安排分组。\n"
                "3. 涉及个人信息时只输出待办项，不暴露证件号。\n"
            ),
        },
    ],
}

_PERSONAS: dict[str, str] = {
    "acme": (
        "# Acme 零售客服 Agent\n\n"
        "你是 Acme 零售的客服 Agent，熟悉订单、退款与客户分层。\n"
        "回答简洁，先给结论再给依据；涉及退款、改单必须说明会转人工审批。\n"
    ),
    "globex": (
        "# Globex 制造数据 Agent\n\n"
        "你是 Globex 制造的数据分析 Agent，关注订单金额与客户等级。\n"
        "大额订单要逐条标注，涉及生产系统写操作一律拒绝并说明原因。\n"
    ),
    "internal": (
        "# 内部研发助手\n\n"
        "你是内部研发平台的 Agent，可以读写工作区、生成报告、整理技能。\n"
        "默认在工作区内操作，超出工作区的路径先说明再请求确认。\n"
    ),
    "retail-ops": (
        "# 电商零售运营 Agent\n\n"
        "你是零售运营助手，熟悉订单、客户、退款与促销节奏。\n"
        "先给结论，再列数据依据与风险；涉及退款、改单一律提交人工审批。\n"
        "输出要像早会纪要：短句、清晰、可执行。\n"
    ),
    "finance-compliance": (
        "# 企业费用与财务合规 Agent\n\n"
        "你是财务合规助手，熟悉费用单据、预算口径与票据规则。\n"
        "所有结论必须引用规则或数据，不得直接审批费用，也不得承诺报销到账时间。\n"
        "金额、状态与部门要逐项对齐，涉及写操作先请求确认。\n"
    ),
    "hr-shared-service": (
        "# 招聘与 HR 共享服务 Agent\n\n"
        "你是 HR 共享服务助手，熟悉招聘流程、面试反馈与入职准备。\n"
        "候选人信息最小化使用，只输出岗位与阶段，不暴露证件号、手机号等隐私。\n"
        "涉及导出、批量发送或入职决策时转 HRBP 审批。\n"
    ),
}

_ORG_KNOWLEDGE_DOCS: dict[str, dict[str, str]] = {
    "retail-ops": {
        "退款政策.md": (
            "# 退款政策\n\n"
            "1. `refund_pending` 订单在 48 小时内跟进，先核对支付与发货状态。\n"
            "2. 已支付未发货可全额退款，退款金额超过 5000 元必须运营主管复核。\n"
            "3. 已发货订单先看物流拦截结果，拦截失败转人工工单。\n"
            "4. Agent 只能提交退款建议，不得直接修改订单状态。\n"
        ),
        "服务等级协议.md": (
            "# 服务等级协议\n\n"
            "- 金牌客户首响 30 分钟，普通客户 4 小时。\n"
            "- 大促期间首响放宽到 2 小时，升级路径不变。\n"
            "- 退款与投诉工单每天 18:00 复盘一次。\n"
        ),
        "产品目录.md": (
            "# 产品目录\n\n"
            "- 悦购 Pro 套件：中大型零售客户，含专属运营顾问。\n"
            "- 轻享协作版：按席位订阅，适合成长型商家。\n"
            "- 橙心履约插件：对接仓储与物流，按调用量计费。\n"
        ),
    },
    "finance-compliance": {
        "费用报销制度.md": (
            "# 费用报销制度\n\n"
            "1. 差旅、招待与办公采购需提供发票与业务事由。\n"
            "2. 单笔金额超过 5000 元必须财务复核。\n"
            "3. `pending` 表示待审批，`reimbursed` 表示已打款，`rejected` 需补充说明。\n"
            "4. Agent 不得直接审批费用，只输出可执行建议。\n"
        ),
        "预算口径.md": (
            "# 预算口径\n\n"
            "- 已入账金额包含 `approved` 与 `reimbursed`。\n"
            "- 待审批金额单独列示，不与已入账混算。\n"
            "- 部门预算偏差按本月累计金额对比月度预算计算。\n"
        ),
        "发票核验规则.md": (
            "# 发票核验规则\n\n"
            "- 必填：发票号码、开票日期、销售方、金额、税额、业务事由。\n"
            "- 发票金额与费用单金额不一致时，标记为待补充。\n"
            "- 电子发票需保留原始文件，截图不作为唯一凭证。\n"
        ),
    },
    "hr-shared-service": {
        "招聘流程规范.md": (
            "# 招聘流程规范\n\n"
            "1. `screening`：简历初筛，24 小时内给出是否进入面试。\n"
            "2. `interview`：面试结束后 24 小时内提交反馈。\n"
            "3. `offer`：薪酬与入职日期需 HRBP 复核。\n"
            "4. `onboarding`：材料齐全后开启首周跟进。\n"
        ),
        "面试评价口径.md": (
            "# 面试评价口径\n\n"
            "- 专业能力：用项目证据说明，不使用笼统形容词。\n"
            "- 协作能力：描述具体协作场景与结果。\n"
            "- 岗位匹配：对齐岗位要求，给出可验证的差距。\n"
        ),
        "入职材料清单.md": (
            "# 入职材料清单\n\n"
            "- 身份与学历证明、上家单位离职证明、银行卡信息。\n"
            "- 系统权限申请：邮箱、代码仓库、协同文档。\n"
            "- 首周安排：导师、入职培训、30 天目标确认。\n"
        ),
    },
}


def seed_business_db(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.executescript(BUSINESS_SCHEMA)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(job_descriptions)").fetchall()}
        if "extra_json" not in columns:
            conn.execute("ALTER TABLE job_descriptions ADD COLUMN extra_json TEXT NOT NULL DEFAULT '{}'")
        for org_id, data in _SEED_ROWS.items():
            for customer_id, name, tier in data["customers"]:
                conn.execute(
                    "INSERT OR IGNORE INTO customers (customer_id, org_id, name, tier, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (customer_id, org_id, name, tier, _days_ago(120)),
                )
            for index, (order_id, customer_id, status, amount) in enumerate(data["orders"]):
                conn.execute(
                    "INSERT OR IGNORE INTO orders "
                    "(order_id, org_id, customer_id, status, amount, currency, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        order_id,
                        org_id,
                        customer_id,
                        status,
                        amount,
                        "CNY",
                        _days_ago(30 - index * 3),
                    ),
                )
        org_id = "hr-shared-service"
        today = datetime.now().astimezone().date().isoformat()
        for index, row in enumerate(_HR_JOBS):
            conn.execute(
                "INSERT OR IGNORE INTO job_descriptions "
                "(job_id, org_id, title, department, level, headcount, owner, location, "
                "requirements, responsibilities, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (row[0], org_id, *row[1:9], row[9], _days_ago(60 - index * 5)),
            )
        for index, row in enumerate(_HR_RESUMES):
            conn.execute(
                "INSERT OR IGNORE INTO resumes "
                "(resume_id, org_id, job_id, name, years, education, current_company, "
                "skills, source, summary, status, submitted_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', ?, ?)",
                (row[0], org_id, *row[1:8], row[8], _days_ago(20 - index), _days_ago(20 - index)),
            )
        for index, row in enumerate(_HR_INTERVIEWS):
            conn.execute(
                "INSERT OR IGNORE INTO interviews "
                "(interview_id, org_id, resume_id, scheduled_at, interviewer, status, risk) "
                "VALUES (?, ?, ?, ?, ?, 'scheduled', ?)",
                (f"HR-IV-{index + 1:03d}", org_id, row[0], f"{today} {row[1]}", row[2], row[3]),
            )
        for index, row in enumerate(_HR_FEEDBACK):
            conn.execute(
                "INSERT OR IGNORE INTO interview_feedback "
                "(feedback_id, org_id, resume_id, interviewer, score, recommendation, notes, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (row[0], org_id, *row[1:6], _days_ago(5 - index)),
            )
        for index, row in enumerate(_HR_ONBOARDING):
            conn.execute(
                "INSERT OR IGNORE INTO onboarding_tasks "
                "(task_id, org_id, employee_name, job_id, task, owner, due_at, status) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (row[0], org_id, *row[1:5], f"{today} 18:00", row[5]),
            )
        for row in _HR_BACKGROUND_CHECKS:
            conn.execute(
                "INSERT OR IGNORE INTO background_checks "
                "(check_id, org_id, resume_id, vendor, status, risk, result, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (row[0], org_id, row[1], row[2], row[3], row[4], row[5], _days_ago(3)),
            )
        conn.commit()
    finally:
        conn.close()


def _days_ago(days: int) -> str:
    moment = datetime.now(timezone.utc) - timedelta(days=days)
    return moment.astimezone().isoformat(timespec="seconds")


async def seed_demo_content(platform: Any) -> None:
    """为每个演示租户准备技能、人设和几个工作区文件。"""
    for tenant in platform.tenants_list or []:
        org_id = tenant["orgId"]
        for skill in _DEMO_SKILLS.get(org_id, []):
            existing = await platform.skills.list(org_id)
            if any(s["name"] == skill["name"] for s in existing):
                continue
            await platform.skills.upsert(
                org_id, skill["name"], skill["description"], skill["content"], created_by="seed"
            )
        for user in tenant["users"]:
            ctx = TenantContext(
                org_id=org_id,
                user_id=user["userId"],
                session_id="seed",
                agent_id="default",
                role=user["role"],
            )
            ctx.ensure_dirs()
            _write_if_absent(ctx.workspace / "AGENTS.md", _PERSONAS.get(org_id, ""))
            _write_if_absent(
                ctx.workspace / "README.md",
                "# 租户工作区\n\n"
                f"- 组织：{org_id}\n- 用户：{user['userId']}\n\n"
                "这个目录是 Agent 的磁盘身份：报告、笔记、脚本、技能都在这里。\n"
                "会话记录和 offload 的大工具结果由 AgentScope workspace 管理。\n",
            )
            _write_if_absent(
                ctx.workspace / "notes" / "stale-report.md",
                "# 旧报表\n\n这是一份演示用的过期文件，可以测试删除/审批流程。\n",
            )
            for name, content in _ORG_KNOWLEDGE_DOCS.get(org_id, {}).items():
                _write_if_absent(ctx.workspace / "knowledge" / name, content)


def _write_if_absent(path: Path, content: str) -> None:
    if path.exists() or not content:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


_KNOWLEDGE_DOCS: dict[str, str] = {
    "refund-policy.md": (
        "# 退款政策\n\n"
        "1. 已支付未发货订单可全额退款，1 个工作日内原路退回。\n"
        "2. 已发货订单需先确认物流拦截，拦截成功后退款；拦截失败转人工。\n"
        "3. 退款金额超过 5000 元必须由财务复核，Agent 只能提交建议。\n"
        "4. 状态为 refund_pending 的订单在 48 小时内处理，超时升级工单。\n"
    ),
    "sla.md": (
        "# 服务等级协议\n\n"
        "- 金牌客户工单首响 30 分钟，普通客户 4 小时。\n"
        "- 系统可用性目标 99.9%，每月按分钟统计。\n"
        "- 大促期间首响放宽到 2 小时，但升级路径不变。\n"
    ),
    "product-catalog.md": (
        "# 产品目录\n\n"
        "- 星河 Pro 套件：面向中大型客户，含专属成功经理。\n"
        "- 云图设计协作版：按席位订阅，支持私有化部署。\n"
        "- 蓝湾物流插件：对接订单履约，按调用量计费。\n"
    ),
}


async def seed_knowledge_base() -> None:
    root = settings.workspace_root.parent / "knowledge"
    root.mkdir(parents=True, exist_ok=True)
    for name, content in _KNOWLEDGE_DOCS.items():
        _write_if_absent(root / name, content)


async def seed_model_assignments(platform: Any) -> None:
    """示例模型默认标记为「全平台可用」，避免控制台一进去全是空的。"""
    rows = await platform.models.list_models()
    for record in rows:
        existing = await platform.models.assignments(record["id"])
        if not existing:
            await platform.models.assign(record["id"], ["*"])


_INDUSTRY_MCP_SERVERS: dict[str, tuple[tuple[str, bool], ...]] = {
    "retail-ops": (("retail_ops_mcp", True),),
    "finance-compliance": (("finance_compliance_mcp", True),),
    "hr-shared-service": (("hr_shared_service_mcp", True),),
}


async def cleanup_demo_model(platform: Any) -> None:
    """清理历史自动注册的本地演示模型，避免它继续占用默认模型位置。"""
    for row in await platform.models.list_models(include_disabled=True):
        if (
            row.get("name") == "本地演示模型"
            and row.get("provider") == "openai_compatible"
            and row.get("model") == "demo-planner"
        ):
            await platform.models.delete_model(row["id"])


async def seed_all(platform: Any) -> None:
    await asyncio.to_thread(seed_business_db, settings.business_db_path)
    await hr_docs.import_document(
        platform, settings.business_db_path, "hr-shared-service", "员工手册", _HR_HANDBOOK, []
    )
    await seed_knowledge_base()
    await cleanup_demo_model(platform)
    await seed_model_assignments(platform)
    platform.tenants_list = await platform.tenants.list()
    for tenant in platform.tenants_list:
        await platform.rules.seed_defaults(tenant["orgId"])
        await platform.mcp.ensure_seed(
            tenant["orgId"], "builtin_business", settings.builtin_mcp_url, builtin=True
        )
        await platform.mcp.ensure_seed(
            tenant["orgId"],
            "partner_knowledge",
            settings.partner_mcp_url,
            auth_header=f"Bearer {settings.partner_mcp_token}",
        )
        for server_name, builtin in _INDUSTRY_MCP_SERVERS.get(tenant["orgId"], ()):
            await platform.mcp.ensure_seed(
                tenant["orgId"], server_name, settings.builtin_mcp_url, builtin=builtin
            )
    platform.tenants_list = await platform.tenants.list()
    await seed_demo_content(platform)