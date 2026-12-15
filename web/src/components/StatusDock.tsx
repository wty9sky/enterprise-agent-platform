// 平台状态卡：可独立悬浮在角落，也可嵌入顶部“系统状态”弹窗。
import type { Health } from '../types';
import { cls } from '../util';

interface Props {
  health: Health | null;
  mode?: string;
  embedded?: boolean;
}

export default function StatusDock({ health, mode, embedded = false }: Props) {
  const modelName = health?.model.configured ? health.model.name || '已配置' : '未配置';
  return (
    <aside className={cls('status-dock', embedded && 'embedded')} id="hrStatusDock" aria-label="平台运行状态">
      <div className="sd-head">
        <span className="sd-title">平台状态</span>
        <span className="sd-live mono">LIVE</span>
      </div>
      <div className="sd-grid">
        <div data-state={health?.checks.database ? 'ok' : 'warn'}>
          <span>DB</span>
          <b className="mono">{health?.backends.database || '--'}</b>
        </div>
        <div data-state={health?.checks.stateStore ? 'ok' : 'warn'}>
          <span>STATE</span>
          <b className="mono">{health?.backends.state || '--'}</b>
        </div>
        <div data-state={health?.model.configured ? 'ok' : 'warn'}>
          <span>MODEL</span>
          <b title={modelName}>{modelName}</b>
        </div>
        <div data-state="ok">
          <span>PERM</span>
          <b className="mono">{mode || '--'}</b>
        </div>
      </div>
      <p className="sd-foot mono">AgentScope · {health?.agentscopeVersion || '--'}</p>
    </aside>
  );
}
