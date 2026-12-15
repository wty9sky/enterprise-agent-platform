#!/usr/bin/env bash
# Wipe demo state so the next start re-seeds a clean console.
# Destructive by design: confine it to this project's data/ directory.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

printf '清理所有演示数据（工作区、会话、审计、规则）？[y/N] '
read -r answer
case "$answer" in
  y|Y|yes|YES) ;;
  *) echo "取消"; exit 0 ;;
esac

rm -rf "$ROOT/data/workspaces" "$ROOT/data/state" "$ROOT/data/skills" \
       "$ROOT/data/snapshots" "$ROOT/data/knowledge" "$ROOT/data/business.db" "$ROOT/data/platform.db" \
       "$ROOT/data/skill-repo" "$ROOT/data/skill-configmaps"

if command -v psql >/dev/null 2>&1; then
  psql -d agentplatform -v ON_ERROR_STOP=0 -c "
    TRUNCATE TABLE plat_approvals, plat_audit, plat_sessions, plat_permission_rules,
                   plat_skills, plat_mcp_servers, plat_settings, plat_users, plat_tenants,
                   plat_tokens, plat_invites, plat_plans, plat_subagents, plat_org_settings;
  " >/dev/null 2>&1 || echo "[reset] PostgreSQL 不可用，跳过；SQLite 文件已删除。"
fi
rm -f "$ROOT/data/bootstrap-credentials.txt" "$ROOT/data/config/platform.yaml"

echo "[reset] 完成。重启服务即重新 seed 三个租户。"