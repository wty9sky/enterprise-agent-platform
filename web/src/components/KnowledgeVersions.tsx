// 知识文档版本历史：查看版本链、审计事件、as-of 快照并回滚。
import React, { useCallback, useEffect, useState } from 'react';
import { api } from '../api';
import { Modal } from './Overlay';
import { Input } from './ui/input';

type VersionRow = { version: number; chunks: number; valid_from?: string; valid_to?: string | null };
type EventRow = {
  id: string;
  event_type: string;
  doc_version?: number;
  created_at: string;
  actor?: string;
  reason?: string;
};
type SnapshotRow = { chunk_no: number; content: string; version: number };
type ToastKind = 'ok' | 'warn' | 'err';

export default function KnowledgeVersions({
  orgId,
  docId,
  title,
  isAdmin,
  toast,
  onClose,
}: {
  orgId: string;
  docId: string;
  title: string;
  isAdmin: boolean;
  toast: (kind: ToastKind, text: string) => void;
  onClose: () => void;
}) {
  const [versions, setVersions] = useState<VersionRow[]>([]);
  const [events, setEvents] = useState<EventRow[]>([]);
  const [asOf, setAsOf] = useState('');
  const [snapshot, setSnapshot] = useState<SnapshotRow[]>([]);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const data = await api.hrDocumentVersions(orgId, docId);
      setVersions(Array.isArray(data.versions) ? data.versions : []);
      setEvents(Array.isArray(data.events) ? data.events : []);
    } catch (err) {
      toast('err', `版本历史载入失败：${(err as Error).message}`);
    }
  }, [orgId, docId, toast]);

  useEffect(() => {
    void load();
  }, [load]);

  const rollback = async (version: number) => {
    setBusy(true);
    try {
      await api.hrDocumentRollback(orgId, docId, version, '界面回滚');
      toast('ok', `已回滚到版本 ${version}`);
      await load();
    } catch (err) {
      toast('err', `回滚失败：${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  };

  const viewSnapshot = async () => {
    if (!asOf.trim()) return;
    try {
      const data = await api.hrDocumentSnapshot(orgId, docId, asOf.trim());
      setSnapshot(Array.isArray(data.chunks) ? data.chunks : []);
    } catch (err) {
      toast('err', `快照查询失败：${(err as Error).message}`);
    }
  };

  return (
    <Modal open onClose={onClose} title={`版本历史 · ${title}`} description="按时间回溯内容，并复用历史向量回滚" wide>
      <div className="kb-version-panel">
        <h4>版本链</h4>
        <div className="kb-version-list">
          {versions.map((row) => (
            <div className="kb-version-row" key={row.version}>
              <span>v{row.version}</span>
              <span>{row.chunks} 个切片</span>
              <span>{row.valid_from || '-'}</span>
              {isAdmin ? (
                <button className="btn neutral" type="button" disabled={busy} onClick={() => void rollback(row.version)}>回滚</button>
              ) : null}
            </div>
          ))}
          {!versions.length ? <div className="market-empty">暂无版本记录</div> : null}
        </div>

        <h4>审计事件</h4>
        <div className="kb-version-list">
          {events.slice(0, 20).map((event) => (
            <div className="kb-version-row" key={event.id}>
              <span>{event.event_type}</span>
              <span>{event.created_at}</span>
              <span>{event.actor || '-'}</span>
              <span>{event.reason || '-'}</span>
            </div>
          ))}
          {!events.length ? <div className="market-empty">暂无审计事件</div> : null}
        </div>

        <h4>as-of 快照</h4>
        <div className="kb-version-snapshot">
          <Input
            value={asOf}
            onChange={(event) => setAsOf(event.target.value)}
            placeholder="例如 2026-11-27T12:00:00+08:00"
          />
          <button className="btn neutral" type="button" onClick={() => void viewSnapshot()}>查询快照</button>
        </div>
        {snapshot.length ? (
          <div className="kb-version-list">
            {snapshot.map((row, index) => (
              <div className="kb-version-row" key={`${row.chunk_no}-${index}`}>
                <span>#{row.chunk_no}</span>
                <span>v{row.version}</span>
                <span className="kb-version-content">{row.content}</span>
              </div>
            ))}
          </div>
        ) : null}
      </div>
    </Modal>
  );
}
