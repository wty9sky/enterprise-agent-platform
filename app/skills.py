"""技能服务：数据库记录 + 三种后端（Postgres / Git / ConfigMap）。

无论走哪种后端，最终都会把技能物化成
`data/skills/{org}/{name}/SKILL.md`，因为 AgentScope 的 `LocalSkillLoader`
只认磁盘上的 Markdown。后端决定的是"版本与共享"这一层：

- Postgres：默认，多副本共享同一张表，版本号自增；
- Git：每次保存生成一次提交，技能历史可审计、可回滚；
- ConfigMap：写成 K8s ConfigMap 清单，便于挂载热更新。
"""

from __future__ import annotations

import asyncio
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from app.config import settings
from app.store.repository import SkillRepository


class SkillBackendError(RuntimeError):
    """后端不可用（例如没有安装 git）。"""


class SkillService:
    """对外统一的技能读写入口。"""

    def __init__(
        self,
        db_repo: SkillRepository,
        default_backend: str = "postgres",
        org_settings: Any = None,
    ) -> None:
        self.db = db_repo
        self.default_backend = default_backend
        self.org_settings = org_settings
        self.git_root = settings.skill_git_path
        self.configmap_root = settings.skill_configmap_path

    # ---- 查询 ----------------------------------------------------------
    async def backend_for(self, org_id: str) -> str:
        """后端按租户配置，缺省回落到全局默认。"""
        if self.org_settings is not None:
            settings_row = await self.org_settings.get(org_id)
            return str(settings_row.get("skillBackend") or self.default_backend)
        return self.default_backend

    async def list(self, org_id: str) -> list[dict[str, Any]]:
        rows = await self.db.list(org_id)
        backend = await self.backend_for(org_id)
        for row in rows:
            row["backend"] = backend
        return rows

    async def skill_dir(self, org_id: str) -> Path:
        return await self.db.skill_dir(org_id)

    async def materialize_all(self, org_id: str) -> None:
        await self.db.materialize_all(org_id)

    # ---- 写入 ----------------------------------------------------------
    async def upsert(
        self,
        org_id: str,
        name: str,
        description: str,
        content: str,
        created_by: str = "",
        backend: str | None = None,
    ) -> dict[str, Any]:
        record = await self.db.upsert(org_id, name, description, content, created_by)
        target = (backend or await self.backend_for(org_id)).lower()
        if target == "git":
            await self._git_commit(org_id, name, description, content)
        elif target == "configmap":
            await self._write_configmap(org_id, name, content)
        record["backend"] = target
        return record

    async def delete(self, org_id: str, name: str) -> bool:
        deleted = await self.db.delete(org_id, name)
        backend = await self.backend_for(org_id)
        if deleted and backend == "git":
            await self._git_commit(org_id, name, "", "")
        if deleted and backend == "configmap":
            await self._write_configmap(org_id, name, None)
        return deleted

    # ---- Git 后端 ------------------------------------------------------
    def _git(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(self.git_root), *args],
            capture_output=True,
            text=True,
            timeout=20,
        )

    async def _git_commit(self, org_id: str, name: str, description: str, content: str) -> None:
        """把技能写进仓库并提交；没有 git 时退化成纯文件写入并记录原因。"""
        repo = self.git_root
        repo.mkdir(parents=True, exist_ok=True)
        target_dir = repo / org_id / name
        if content is None or content == "":
            if target_dir.exists():
                shutil.rmtree(target_dir, ignore_errors=True)
        else:
            target_dir.mkdir(parents=True, exist_ok=True)
            safe_desc = description.replace('"', "'").replace("\n", " ")
            (target_dir / "SKILL.md").write_text(
                f"---\nname: {name}\ndescription: \"{safe_desc}\"\n---\n\n{content}\n",
                encoding="utf-8",
            )

        if not (repo / ".git").exists():
            init = await asyncio.to_thread(self._git, "init", "-q")
            if init.returncode != 0:
                raise SkillBackendError(f"git init 失败：{init.stderr.strip()}")
            await asyncio.to_thread(self._git, "config", "user.email", "agent@platform.local")
            await asyncio.to_thread(self._git, "config", "user.name", "Agent Platform")

        await asyncio.to_thread(self._git, "add", "-A")
        message = f"skill({org_id}): {'remove' if not content else 'save'} {name}"
        commit = await asyncio.to_thread(self._git, "commit", "-q", "-m", message)
        if commit.returncode not in (0, 1):  # 1 = 没有变更
            raise SkillBackendError(f"git commit 失败：{commit.stderr.strip()}")

    async def git_history(self, org_id: str, name: str, limit: int = 10) -> list[dict[str, Any]]:
        """返回某技能的提交历史，供控制台展示版本。"""
        repo = self.git_root
        if not (repo / ".git").exists():
            return []
        result = await asyncio.to_thread(
            self._git,
            "log",
            f"-{limit}",
            "--pretty=%H|%ad|%s",
            "--date=iso-strict",
            "--",
            f"{org_id}/{name}",
        )
        if result.returncode != 0:
            return []
        items: list[dict[str, Any]] = []
        for line in result.stdout.strip().splitlines():
            parts = line.split("|", 2)
            if len(parts) == 3:
                items.append({"commit": parts[0][:12], "date": parts[1], "message": parts[2]})
        return items

    # ---- ConfigMap 后端 -------------------------------------------------
    async def _write_configmap(self, org_id: str, name: str, content: str | None) -> None:
        """生成/更新 `{org}-skills.yaml`，键名用 `{name}.md`。"""
        root = self.configmap_root
        root.mkdir(parents=True, exist_ok=True)
        manifest = root / f"{org_id}-skills.yaml"

        docs: dict[str, str] = {}
        if manifest.exists():
            for key in _parse_configmap_data(manifest.read_text(encoding="utf-8")):
                docs[key] = ""
        if content is None:
            docs.pop(f"{name}.md", None)
        else:
            docs[f"{name}.md"] = content

        lines = [
            "apiVersion: v1",
            "kind: ConfigMap",
            "metadata:",
            f"  name: {org_id}-skills",
            "  labels:",
            "    app: agent-platform",
            "    component: skills",
            f"    org: {org_id}",
            "data:",
        ]
        if not docs:
            lines.append("  {}")
        for key in sorted(docs):
            lines.append(f"  {key}: |")
            for body_line in docs[key].rstrip("\n").splitlines() or [""]:
                lines.append(f"    {body_line}")
        manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _parse_configmap_data(text: str) -> list[str]:
    """从已有清单里抠出 data 段的键名，用于增量更新。

    只认 `  key: |` / `  key: |-` 这种块标量声明，正文行（缩进四个空格以上）忽略。
    """
    keys: list[str] = []
    in_data = False
    for line in text.splitlines():
        if line.startswith("data:"):
            in_data = True
            continue
        if in_data:
            if line and not line.startswith(" "):
                break
            match = re.match(r"^  ([A-Za-z0-9_.-]+):\s*\|[-+]?\s*$", line)
            if match:
                keys.append(match.group(1))
    return keys
