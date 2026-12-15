"""HR 共享服务演示数据：岗位、简历、面试反馈、入职待办与高风险动作。

所有读写都强制带 org_id，避免 Agent 或接口跨租户访问候选人信息。
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

HR_ORG_ID = "hr-shared-service"

_JD_REQUIREMENTS: dict[str, tuple[str, ...]] = {
    "产品经理": ("B端产品", "SaaS", "需求分析", "用户研究", "原型设计", "数据分析", "跨部门协作", "增长"),
    "高级销售": ("大客户销售", "SaaS", "商机挖掘", "谈判", "客户成功", "销售预测", "跨部门协作", "回款"),
    "前端工程师": ("React", "TypeScript", "组件库", "性能优化", "工程化", "可视化", "跨部门协作", "测试"),
    "视觉设计师": ("设计系统", "交互设计", "用户研究", "品牌视觉", "原型设计", "数据驱动", "跨部门协作", "动效"),
}


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _rows(conn: sqlite3.Connection, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute(sql, params).fetchall()]


def _today() -> str:
    return datetime.now().astimezone().date().isoformat()


def _attach_frontend_fields(candidate: dict[str, Any]) -> dict[str, Any]:
    candidate.update(
        {
            "resumeId": candidate.get("resume_id"),
            "jobId": candidate.get("job_id"),
            "jobTitle": candidate.get("job_title"),
            "currentCompany": candidate.get("current_company"),
            "source": candidate.get("source"),
            "summary": candidate.get("summary"),
            "submittedAt": candidate.get("submitted_at"),
            "matchScore": candidate.get("match_score"),
            "matchBasis": candidate.get("match_basis"),
            "matchRisk": candidate.get("match_risk"),
        }
    )
    return candidate


def overview(db_path: Path, org_id: str) -> dict[str, Any]:
    if not db_path.exists():
        return {
            "metrics": [], "jobs": [], "candidates": [], "feedback": [], "onboarding": [],
            "interviews": [], "backgrounds": [], "talent": [],
        }
    with _connect(db_path) as conn:
        open_jobs = conn.execute(
            "SELECT COUNT(*) FROM job_descriptions WHERE org_id = ? AND status = 'open'", (org_id,)
        ).fetchone()[0]
        new_resumes = conn.execute(
            "SELECT COUNT(*) FROM resumes WHERE org_id = ? AND status IN ('new','screening')", (org_id,)
        ).fetchone()[0]
        today_interviews = conn.execute(
            "SELECT COUNT(*) FROM interviews WHERE org_id = ? AND substr(scheduled_at,1,10) = ?",
            (org_id, _today()),
        ).fetchone()[0]
        onboarding_todo = conn.execute(
            "SELECT COUNT(*) FROM onboarding_tasks WHERE org_id = ? AND status = 'pending'", (org_id,)
        ).fetchone()[0]
        jobs = _rows(
            conn,
            "SELECT * FROM job_descriptions WHERE org_id = ? ORDER BY created_at DESC",
            (org_id,),
        )
        for job in jobs:
            try:
                job.update(json.loads(job.pop("extra_json", "") or "{}"))
            except (TypeError, ValueError):
                job.pop("extra_json", None)
        candidates = _rows(
            conn,
            "SELECT r.*, j.title AS job_title FROM resumes r "
            "LEFT JOIN job_descriptions j ON j.org_id = r.org_id AND j.job_id = r.job_id "
            "WHERE r.org_id = ? ORDER BY r.submitted_at DESC",
            (org_id,),
        )
        for candidate in candidates:
            jd = next((job for job in jobs if job["job_id"] == candidate["job_id"]), None)
            candidate.update(_score(candidate, jd))
            _attach_frontend_fields(candidate)
        candidates.sort(key=lambda row: row["match_score"], reverse=True)
        feedback = _rows(
            conn,
            "SELECT f.*, r.name AS candidate_name FROM interview_feedback f "
            "LEFT JOIN resumes r ON r.org_id = f.org_id AND r.resume_id = f.resume_id "
            "WHERE f.org_id = ? ORDER BY f.created_at DESC",
            (org_id,),
        )
        onboarding = _rows(
            conn,
            "SELECT * FROM onboarding_tasks WHERE org_id = ? ORDER BY due_at, task_id",
            (org_id,),
        )
        interviews = _rows(
            conn,
            "SELECT i.*, r.name AS candidate_name FROM interviews i "
            "LEFT JOIN resumes r ON r.org_id = i.org_id AND r.resume_id = i.resume_id "
            "WHERE i.org_id = ? ORDER BY i.scheduled_at",
            (org_id,),
        )
        backgrounds = _rows(
            conn,
            "SELECT b.*, r.name AS candidate_name FROM background_checks b "
            "LEFT JOIN resumes r ON r.org_id = b.org_id AND r.resume_id = b.resume_id "
            "WHERE b.org_id = ? ORDER BY b.created_at DESC",
            (org_id,),
        )
        talent = [
            row for row in candidates
            if row.get("status") in {"rejected", "archived"}
        ]
    return {
        "metrics": [
            {"label": "在招岗位", "value": str(open_jobs), "hint": "开放中"},
            {"label": "待筛简历", "value": str(new_resumes), "hint": "待初筛"},
            {"label": "今日面试", "value": str(today_interviews), "hint": "已排期"},
            {"label": "入职待办", "value": str(onboarding_todo), "hint": "未完成"},
        ],
        "jobs": jobs,
        "candidates": candidates,
        "feedback": feedback,
        "onboarding": onboarding,
        "interviews": interviews,
        "backgrounds": backgrounds,
        "talent": talent,
    }


def candidate_detail(db_path: Path, org_id: str, candidate_id: str) -> dict[str, Any] | None:
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT r.*, j.title AS job_title FROM resumes r "
            "LEFT JOIN job_descriptions j ON j.org_id = r.org_id AND j.job_id = r.job_id "
            "WHERE r.org_id = ? AND r.resume_id = ?",
            (org_id, candidate_id),
        ).fetchone()
        if row is None:
            return None
        candidate = dict(row)
        jd = conn.execute(
            "SELECT * FROM job_descriptions WHERE org_id = ? AND job_id = ?",
            (org_id, candidate["job_id"]),
        ).fetchone()
        feedback = _rows(
            conn,
            "SELECT * FROM interview_feedback WHERE org_id = ? AND resume_id = ? ORDER BY created_at DESC",
            (org_id, candidate_id),
        )
    candidate.update(_score(candidate, dict(jd) if jd else None))
    _attach_frontend_fields(candidate)
    candidate["feedback"] = feedback
    return candidate


def rescore_candidate(
    db_path: Path, org_id: str, resume_id: str
) -> dict[str, Any] | None:
    """重新计算候选人与岗位的匹配评分与说明。"""
    return candidate_detail(db_path, org_id, resume_id)


def _score(candidate: dict[str, Any], jd: dict[str, Any] | None) -> dict[str, Any]:
    title = (jd or {}).get("title") or candidate.get("target_role") or "产品经理"
    requirements = _JD_REQUIREMENTS.get(title, _JD_REQUIREMENTS["产品经理"])
    skills = str(candidate.get("skills") or "")
    matched = [item for item in requirements if item in skills]
    missing = [item for item in requirements if item not in matched]
    years = int(candidate.get("years") or 0)
    score = 46 + round(46 * len(matched) / max(1, len(requirements))) + min(6, years // 2)
    score = min(98, score)
    basis = "命中：" + ("、".join(matched[:4]) if matched else "暂无 JD 关键能力命中")
    risk = "缺失：" + ("、".join(missing[:3]) if missing else "未见硬性缺口")
    if years >= 8:
        risk += "；需核对岗位层级与薪酬预期"
    return {
        "match_score": score,
        "match_basis": basis,
        "match_risk": risk,
        "matched": matched,
        "missing": missing,
    }


def resume_match_table(db_path: Path, org_id: str, job_title: str = "", limit: int = 10) -> str:
    data = overview(db_path, org_id)
    title = job_title.strip()
    candidates = data["candidates"]
    if title:
        candidates = [row for row in candidates if title in (row.get("job_title") or "") or title in (row.get("target_role") or "")]
        if not candidates:
            candidates = [row for row in data["candidates"] if title in str(row.get("skills") or "")]
    candidates = candidates[: max(1, min(int(limit), 20))]
    if not candidates:
        return "没有找到匹配的候选人简历。"
    lines = [
        f"# 简历筛选结果（{title or '全部岗位'}）",
        "",
        "| 排名 | 候选人 | 目标岗位 | 匹配度 | 评分依据 | 风险 / 待核实 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for index, row in enumerate(candidates, 1):
        note = row["match_risk"].replace("|", "\\|")
        basis = row["match_basis"].replace("|", "\\|")
        lines.append(
            f"| {index} | {row['name']}（{row['resume_id']}） | {row.get('job_title') or row.get('target_role')} | "
            f"{row['match_score']}% | {basis} | {note} |"
        )
    lines.extend(
        [
            "",
            "评分口径：JD 关键能力命中 46 分 + 基础分 46 分 + 年限加分（最高 6 分），按匹配度降序排列。",
            "高风险动作（邀约、Offer、拒绝）必须人工确认，Agent 不会直接发送。",
        ]
    )
    return "\n".join(lines)


def _split_requirement(text: str) -> list[str]:
    """把自由文本的需求说明拆成条目，便于写入职责与任职要求。"""
    parts = re.split(r"[\n\r；;。]+", (text or "").strip())
    return [part.strip(" -•·\t") for part in parts if part.strip(" -•·\t")]


def _as_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def generate_jd(
    job_title: str,
    requirement: str = "",
    company: str = "",
    department: str = "",
    history_count: int = 0,
) -> str:
    title = (job_title or "").strip() or "产品经理"
    requirement = (requirement or "").strip()
    company = (company or "").strip()
    department = (department or "").strip()
    extra = _split_requirement(requirement)
    requirements = _JD_REQUIREMENTS.get(title, _JD_REQUIREMENTS["产品经理"])
    header = [f"# {title} JD（草稿）", ""]
    if company or department:
        header.extend([f"> 公司：{company or '未指定'}　｜　部门：{department or '未指定'}", ""])
    if history_count:
        header.extend([f"> 已参考 {history_count} 条历史同岗位信息", ""])
    if requirement:
        header.extend(["## 岗位需求说明", requirement, ""])
    duties = [
        f"1. 负责{title}相关需求调研、方案设计与跨团队推进。",
        "2. 与业务、设计、研发、运营协同，按里程碑交付并复盘结果。",
        "3. 建立可追踪的数据指标，持续优化转化、效率与体验。",
    ]
    duties.extend(f"{index + 4}. {item}" for index, item in enumerate(extra))
    return "\n".join(
        [
            *header,
            "## 岗位职责",
            *duties,
            "",
            "## 任职要求",
            *[f"- {item}" for item in dict.fromkeys([*extra, *requirements])],
            "- 5 年以上相关经验，具备完整项目闭环案例。",
            "",
            "## 风险提示",
            "- 岗位层级、汇报关系与薪酬区间需 HRBP 确认后再发布。",
        ]
    )


JOB_EXTRA_KEYS = (
    "company",
    "region",
    "description",
    "explanation",
    "tags",
    "educationMin",
    "educationMax",
    "ageMin",
    "ageMax",
    "salaryMin",
    "salaryMax",
    "experienceMin",
    "experienceMax",
    "gender",
    "majors",
    "customFields",
    "aiGenerated",
    "jdMarkdown",
    "archiveReason",
)

_JOB_STATUSES = {"open", "paused", "archived"}
_CANDIDATE_STATUSES = {
    "new", "screening", "shortlisted", "interview_invited",
    "offer_sent", "hired", "rejected", "archived",
}


def _normalize_job_status(value: Any) -> str:
    status = str(value or "open")
    if status == "closed":
        return "paused"
    return status if status in _JOB_STATUSES else "open"


def find_similar_jobs(db_path: Path, org_id: str, title: str, limit: int = 5) -> list[dict[str, Any]]:
    """按岗位名称查找同租户的历史岗位，供 AI 生成时参考。"""
    keyword = (title or "").strip()
    if not keyword or not db_path.exists():
        return []
    with _connect(db_path) as conn:
        rows = _rows(
            conn,
            "SELECT * FROM job_descriptions WHERE org_id = ? AND (title = ? OR title LIKE ?) "
            "ORDER BY created_at DESC LIMIT ?",
            (org_id, keyword, f"%{keyword}%", max(1, min(int(limit), 20))),
        )
    result: list[dict[str, Any]] = []
    for row in rows:
        try:
            row.update(json.loads(row.pop("extra_json", "") or "{}"))
        except (TypeError, ValueError):
            row.pop("extra_json", None)
        result.append(row)
    return result


def generate_job_draft(
    job_title: str = "",
    requirement: str = "",
    company: str = "",
    department: str = "",
    history: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    title = (job_title or "").strip() or "产品经理"
    requirement = (requirement or "").strip()
    company = (company or "").strip()
    department = (department or "").strip()
    history = history or []
    extra = _split_requirement(requirement)
    base = _JD_REQUIREMENTS.get(title, _JD_REQUIREMENTS["产品经理"])

    history_tags: list[str] = []
    duty_items = [
        f"负责{title}相关需求调研、方案设计与跨团队推进。",
        "与业务、设计、研发、运营协同，按里程碑交付并复盘结果。",
        "建立可追踪的数据指标，持续优化转化、效率与体验。",
    ]
    duty_items.extend(extra)
    level = "P6"
    education_min, education_max = "本科", "硕士"
    salary_min, salary_max = 15000, 30000
    experience_min, experience_max = 3, 5
    gender = "不限"
    majors = "计算机科学与技术、软件工程、工商管理"

    if history:
        recent = history[0]
        level = str(recent.get("level") or level)
        education_min = str(recent.get("educationMin") or education_min)
        education_max = str(recent.get("educationMax") or education_max)
        gender = str(recent.get("gender") or gender)
        majors = str(recent.get("majors") or majors)
        salary_min = _as_int(recent.get("salaryMin"), salary_min)
        salary_max = _as_int(recent.get("salaryMax"), salary_max)
        experience_min = _as_int(recent.get("experienceMin"), experience_min)
        experience_max = _as_int(recent.get("experienceMax"), experience_max)
        for item in history:
            tags = item.get("tags") or []
            if isinstance(tags, str):
                tags = [part.strip() for part in re.split(r"[,，]", tags) if part.strip()]
            history_tags.extend(str(tag).strip() for tag in tags if str(tag).strip())
            for line in str(item.get("responsibilities") or "").splitlines()[:3]:
                line = line.strip().lstrip("-•·0123456789. ")
                if line and line not in duty_items:
                    duty_items.append(line)

    keywords = list(dict.fromkeys([*extra, *history_tags, *base]))
    duties = [f"{index}. {item}" for index, item in enumerate(duty_items, 1)]
    description = f"负责{title}相关需求调研、方案设计与跨团队推进。"
    if requirement:
        description += f" 重点需求：{requirement}"
    return {
        "title": title,
        "company": company,
        "department": department,
        "requirement": requirement,
        "description": description,
        "responsibilities": "\n".join(duties),
        "requirements": "\n".join(
            [f"- {item}" for item in keywords] + ["- 5 年以上相关经验，具备完整项目闭环案例。"]
        ),
        "tags": keywords[:6],
        "level": level,
        "educationMin": education_min,
        "educationMax": education_max,
        "ageMin": 22,
        "ageMax": 40,
        "salaryMin": salary_min,
        "salaryMax": salary_max,
        "experienceMin": experience_min,
        "experienceMax": experience_max,
        "gender": gender,
        "majors": majors,
        "aiGenerated": True,
        "usedHistory": bool(history),
        "historyCount": len(history),
        "jdMarkdown": generate_jd(title, requirement, company, department, len(history)),
    }


def create_job(db_path: Path, org_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    title = str(payload.get("title") or "").strip()
    if not title:
        raise ValueError("职位名称不能为空")
    extra = {
        key: payload.get(key)
        for key in JOB_EXTRA_KEYS
        if payload.get(key) not in (None, "", [], {})
    }
    job_id = f"HR-JD-{uuid4().hex[:8].upper()}"
    with _connect(db_path) as conn:
        conn.execute(
            "INSERT INTO job_descriptions "
            "(job_id, org_id, title, department, level, headcount, owner, location, "
            "requirements, responsibilities, status, extra_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                job_id,
                org_id,
                title,
                str(payload.get("department") or ""),
                str(payload.get("level") or "P5"),
                int(payload.get("headcount") or 1),
                str(payload.get("owner") or ""),
                str(payload.get("location") or ""),
                str(payload.get("requirements") or ""),
                str(payload.get("responsibilities") or ""),
                _normalize_job_status(payload.get("status")),
                json.dumps(extra, ensure_ascii=False),
                _now(),
            ),
        )
        row = conn.execute(
            "SELECT * FROM job_descriptions WHERE job_id = ? AND org_id = ?", (job_id, org_id)
        ).fetchone()
    result = dict(row)
    result.update(json.loads(result.pop("extra_json", "") or "{}"))
    return result


def update_job(db_path: Path, org_id: str, job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    title = str(payload.get("title") or "").strip()
    if not title:
        raise ValueError("职位名称不能为空")
    extra = {
        key: payload.get(key)
        for key in JOB_EXTRA_KEYS
        if payload.get(key) not in (None, "", [], {})
    }
    with _connect(db_path) as conn:
        exists = conn.execute(
            "SELECT 1 FROM job_descriptions WHERE job_id = ? AND org_id = ?", (job_id, org_id)
        ).fetchone()
        if exists is None:
            raise ValueError("职位不存在")
        status = _normalize_job_status(payload.get("status"))
        conn.execute(
            "UPDATE job_descriptions SET title = ?, department = ?, level = ?, headcount = ?, "
            "owner = ?, location = ?, requirements = ?, responsibilities = ?, status = ?, "
            "extra_json = ? WHERE job_id = ? AND org_id = ?",
            (
                title,
                str(payload.get("department") or ""),
                str(payload.get("level") or "P5"),
                int(payload.get("headcount") or 1),
                str(payload.get("owner") or ""),
                str(payload.get("location") or ""),
                str(payload.get("requirements") or ""),
                str(payload.get("responsibilities") or ""),
                status,
                json.dumps(extra, ensure_ascii=False),
                job_id,
                org_id,
            ),
        )
        if status == "archived":
            conn.execute(
                "UPDATE resumes SET status = 'archived', updated_at = ? "
                "WHERE org_id = ? AND job_id = ? AND status NOT IN ('offer_sent', 'hired')",
                (_now(), org_id, job_id),
            )
        row = conn.execute(
            "SELECT * FROM job_descriptions WHERE job_id = ? AND org_id = ?", (job_id, org_id)
        ).fetchone()
    result = dict(row)
    result.update(json.loads(result.pop("extra_json", "") or "{}"))
    return result


def delete_job(db_path: Path, org_id: str, job_id: str) -> bool:
    with _connect(db_path) as conn:
        cursor = conn.execute(
            "DELETE FROM job_descriptions WHERE job_id = ? AND org_id = ?", (job_id, org_id)
        )
        return cursor.rowcount > 0


def list_jobs(db_path: Path, org_id: str) -> list[dict[str, Any]]:
    if not db_path.exists():
        return []
    with _connect(db_path) as conn:
        jobs = _rows(
            conn,
            "SELECT * FROM job_descriptions WHERE org_id = ? ORDER BY created_at DESC",
            (org_id,),
        )
    for job in jobs:
        try:
            job.update(json.loads(job.pop("extra_json", "") or "{}"))
        except (TypeError, ValueError):
            job.pop("extra_json", None)
    return jobs


def update_candidate_status(
    db_path: Path, org_id: str, resume_id: str, status: str
) -> dict[str, Any] | None:
    if status not in _CANDIDATE_STATUSES:
        raise ValueError("不支持的候选人状态")
    with _connect(db_path) as conn:
        cursor = conn.execute(
            "UPDATE resumes SET status = ?, updated_at = ? WHERE org_id = ? AND resume_id = ?",
            (status, _now(), org_id, resume_id),
        )
        if not cursor.rowcount:
            return None
        row = conn.execute(
            "SELECT * FROM resumes WHERE org_id = ? AND resume_id = ?", (org_id, resume_id)
        ).fetchone()
    return dict(row)


def invite_draft(db_path: Path, org_id: str, candidate_ids: str = "", scheduled_at: str = "") -> str:
    data = overview(db_path, org_id)
    candidates = data["candidates"]
    ids = [item.strip() for item in candidate_ids.split(",") if item.strip()]
    if not ids or "top" in candidate_ids.lower():
        ids = [row["resume_id"] for row in candidates[:2]]
    selected = [row for row in candidates if row["resume_id"] in ids]
    if not selected:
        return "没有找到可邀约的候选人。"
    when = scheduled_at.strip() or (_today() + " 10:00")
    lines = [f"# 面试邀约邮件草稿（{when}）", ""]
    for row in selected:
        risk = "；需重点核实：" + row["match_risk"].replace("；", " ") if row["match_score"] < 80 else "；匹配度较高"
        lines.extend(
            [
                f"## {row['name']} · {row.get('job_title') or row.get('target_role')}",
                f"主题：面试邀约｜{row.get('job_title') or '岗位'}｜{row['name']}",
                f"正文：{row['name']} 您好，我们诚邀您参加 {when} 的面试。请确认时间并准备一段代表性项目介绍。",
                f"匹配度：{row['match_score']}%{risk}",
                "",
            ]
        )
    lines.append("发送前必须人工确认；发送动作会写入审计。")
    return "\n".join(lines)


def apply_action(
    db_path: Path,
    org_id: str,
    action: str,
    candidate_ids: str,
    scheduled_at: str = "",
    note: str = "",
) -> dict[str, Any]:
    """执行 HR 写操作；调用方必须先取得人工确认。"""
    allowed = {"invite", "offer", "reject", "shortlist", "background_check", "onboarding"}
    if action not in allowed:
        raise ValueError(f"unsupported action: {action}")

    if action == "background_check":
        target = candidate_ids.strip()
        with _connect(db_path) as conn:
            cursor = conn.execute(
                "UPDATE background_checks SET status = ?, risk = ?, result = ?, created_at = ? "
                "WHERE org_id = ? AND check_id = ?",
                ("in_review", "待HRBP复核", note or "已发起背调，等待供应商回传。", _now(), org_id, target),
            )
            if not cursor.rowcount:
                cursor = conn.execute(
                    "INSERT INTO background_checks "
                    "(check_id, org_id, resume_id, vendor, status, risk, result, created_at) "
                    "VALUES (?, ?, ?, 'HRBP', 'in_review', '待HRBP复核', ?, ?)",
                    (f"HR-BC-{int(datetime.now().timestamp())}", org_id, target, note or "已发起背调", _now()),
                )
            conn.commit()
        return {
            "action": action,
            "label": "背景调查",
            "candidateIds": [target],
            "scheduledAt": _today(),
        }

    if action == "onboarding":
        task_ids = [item.strip() for item in candidate_ids.split(",") if item.strip()]
        if not task_ids:
            raise ValueError("taskIds 不能为空")
        with _connect(db_path) as conn:
            for task_id in task_ids:
                conn.execute(
                    "UPDATE onboarding_tasks SET status = 'done' WHERE org_id = ? AND task_id = ?",
                    (org_id, task_id),
                )
            conn.commit()
        return {"action": action, "label": "入职待办完成", "candidateIds": task_ids, "scheduledAt": _today()}

    ids = [item.strip() for item in candidate_ids.split(",") if item.strip()]
    if not ids or "top" in candidate_ids.lower():
        data = overview(db_path, org_id)
        count = 2
        match = re.search(r"\d+", candidate_ids)
        if match:
            count = max(1, min(int(match.group()), 10))
        ids = [row["resume_id"] for row in data["candidates"][:count]]
    if not ids:
        raise ValueError("candidate_ids 不能为空")
    status = {
        "invite": "interview_invited",
        "offer": "offer_sent",
        "reject": "rejected",
        "shortlist": "shortlisted",
    }[action]
    when = scheduled_at.strip() or (_today() + " 10:00")
    changed: list[str] = []
    with _connect(db_path) as conn:
        for candidate_id in ids:
            cursor = conn.execute(
                "UPDATE resumes SET status = ?, updated_at = ? WHERE org_id = ? AND resume_id = ?",
                (status, _now(), org_id, candidate_id),
            )
            if cursor.rowcount:
                changed.append(candidate_id)
            if action == "invite" and cursor.rowcount:
                conn.execute(
                    "INSERT INTO interviews (interview_id, org_id, resume_id, scheduled_at, interviewer, status, risk) "
                    "VALUES (?, ?, ?, ?, ?, 'invited', ?)",
                    (
                        f"IV-{candidate_id}-{int(datetime.now().timestamp())}",
                        org_id,
                        candidate_id,
                        when,
                        note or "HRBP",
                        "已按匹配度排序并提示风险" if note else "",
                    ),
                )
        conn.commit()
    if not changed:
        raise ValueError("没有找到对应候选人")
    label = {"invite": "面试邀约", "offer": "Offer", "reject": "拒绝", "shortlist": "候选人清单"}[action]
    return {"action": action, "label": label, "candidateIds": changed, "scheduledAt": when}
