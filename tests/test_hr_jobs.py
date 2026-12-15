"""职位更新：字段落库、组织隔离与空标题校验。"""

from __future__ import annotations

import pytest

from app import hr_service
from app.config import settings


def test_update_job_persists_and_is_tenant_scoped(env) -> None:
    path = settings.business_db_path
    job = hr_service.create_job(
        path, "acme", {"title": "原职位", "department": "原部门", "level": "P5"}
    )
    updated = hr_service.update_job(
        path,
        "acme",
        job["job_id"],
        {
            "title": "新职位",
            "department": "新部门",
            "company": "Acme",
            "region": "上海",
            "level": "P6",
            "status": "open",
        },
    )
    assert updated["title"] == "新职位"
    assert updated["department"] == "新部门"
    assert updated["company"] == "Acme"
    assert updated["level"] == "P6"

    rows = hr_service.overview(path, "acme")["jobs"]
    assert rows[0]["title"] == "新职位"
    assert rows[0]["region"] == "上海"

    with pytest.raises(ValueError, match="职位不存在"):
        hr_service.update_job(path, "globex", job["job_id"], {"title": "越权"})
    with pytest.raises(ValueError, match="职位名称不能为空"):
        hr_service.update_job(path, "acme", job["job_id"], {"title": ""})


def test_archive_reason_and_delete_job(env) -> None:
    path = settings.business_db_path
    job = hr_service.create_job(path, "acme", {"title": "待归档", "status": "open"})
    archived = hr_service.update_job(
        path,
        "acme",
        job["job_id"],
        {"title": "待归档", "status": "archived", "archiveReason": "completed"},
    )
    assert archived["status"] == "archived"
    assert archived["archiveReason"] == "completed"

    assert hr_service.delete_job(path, "acme", job["job_id"]) is True
    assert hr_service.delete_job(path, "acme", job["job_id"]) is False
