// 工作区面板：目录树（可折叠）+ 文件预览 + 长期记忆（管理员可编辑）
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../api';
import { useApp } from '../state';
import { Empty, ErrorBox, Loading, SectionHead } from '../ui';
import { cls, fmtNum } from '../util';

interface TreeNode {
  path: string;
  name: string;
  type: 'dir' | 'file';
  size: number;
  children: TreeNode[];
}

// 后端 updatedAt 是秒级时间戳，兼容毫秒
function toMillis(value: number | null | undefined): number {
  const n = Number(value) || 0;
  if (!n) return 0;
  return n < 1e12 ? n * 1000 : n;
}

function fmtBytes(value: number | null | undefined): string {
  const n = Number(value) || 0;
  if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  if (n >= 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${Math.round(n)} B`;
}

function buildTree(entries: Array<{ path: string; type: string; size: number }>): TreeNode[] {
  const root: TreeNode = { path: '', name: '', type: 'dir', size: 0, children: [] };
  const index = new Map<string, TreeNode>();
  entries.forEach((entry) => {
    const parts = String(entry.path || '').split('/').filter(Boolean);
    let parent = root;
    parts.forEach((part, idx) => {
      const path = parts.slice(0, idx + 1).join('/');
      let node = index.get(path);
      if (!node) {
        const last = idx === parts.length - 1;
        node = {
          path,
          name: part,
          type: last && entry.type === 'file' ? 'file' : 'dir',
          size: last ? Number(entry.size) || 0 : 0,
          children: [],
        };
        index.set(path, node);
        parent.children.push(node);
      }
      parent = node;
    });
  });
  const sort = (nodes: TreeNode[]) => {
    nodes.sort((a, b) => {
      if (a.type !== b.type) return a.type === 'dir' ? -1 : 1;
      return a.name.localeCompare(b.name, 'zh');
    });
    nodes.forEach((node) => sort(node.children));
  };
  sort(root.children);
  return root.children;
}

function IconChevron() {
  return (
    <svg viewBox="0 0 12 12" className="tchev" aria-hidden="true">
      <path d="m4.5 2.5 3.5 3.5-3.5 3.5" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function IconFolder() {
  return (
    <svg viewBox="0 0 16 16" className="tic" aria-hidden="true">
      <path d="M3 5.5A1.5 1.5 0 0 1 4.5 4H7l1.5 1.5h3A1.5 1.5 0 0 1 13 7v4.5A1.5 1.5 0 0 1 11.5 13h-7A1.5 1.5 0 0 1 3 11.5Z" fill="none" stroke="currentColor" strokeWidth="1.2" />
    </svg>
  );
}

function IconFile() {
  return (
    <svg viewBox="0 0 16 16" className="tic" aria-hidden="true">
      <path d="M4 2.5h5L12 5.5v8H4Z" fill="none" stroke="currentColor" strokeWidth="1.2" />
      <path d="M8.5 2.5v3h3" fill="none" stroke="currentColor" strokeWidth="1.2" />
    </svg>
  );
}

export default function WorkspacePanel() {
  const { org, user, isAdmin, toast } = useApp();
  const orgId = org?.orgId || '';
  const userId = user?.userId || '';

  const [tree, setTree] = useState<TreeNode[]>([]);
  const [root, setRoot] = useState('');
  const [treeLoading, setTreeLoading] = useState(true);
  const [treeErr, setTreeErr] = useState('');
  const [openDirs, setOpenDirs] = useState<Record<string, boolean>>({});

  const [file, setFile] = useState<{ path: string; content: string; size: number } | null>(null);
  const [fileLoadingPath, setFileLoadingPath] = useState('');
  const [fileErr, setFileErr] = useState('');

  const [memory, setMemory] = useState<{ content: string; size: number; updatedAt: number | null; limit: number } | null>(null);
  const [memoryLoading, setMemoryLoading] = useState(true);
  const [memoryErr, setMemoryErr] = useState('');
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const [saving, setSaving] = useState(false);
  const [saveErr, setSaveErr] = useState('');

  const treeSeq = useRef(0);
  const memSeq = useRef(0);
  const fileSeq = useRef(0);

  const loadTree = useCallback(async (id: string, actorId: string) => {
    const ticket = ++treeSeq.current;
    setTreeLoading(true);
    setTreeErr('');
    try {
      const data = await api.workspaceTree(id, actorId, 2);
      if (ticket !== treeSeq.current) return;
      setRoot(data.root || '');
      setTree(buildTree(data.entries || []));
    } catch (err) {
      if (ticket !== treeSeq.current) return;
      setTree([]);
      setTreeErr((err as Error).message);
    } finally {
      if (ticket === treeSeq.current) setTreeLoading(false);
    }
  }, []);

  const loadMemory = useCallback(async (id: string, actorId: string) => {
    const ticket = ++memSeq.current;
    setMemoryLoading(true);
    setMemoryErr('');
    try {
      const data = await api.agentMemory(id, actorId, 'default');
      if (ticket !== memSeq.current) return;
      setMemory({ content: data.content || '', size: data.size || 0, updatedAt: data.updatedAt, limit: data.limit });
    } catch (err) {
      if (ticket !== memSeq.current) return;
      setMemory(null);
      setMemoryErr((err as Error).message);
    } finally {
      if (ticket === memSeq.current) setMemoryLoading(false);
    }
  }, []);

  useEffect(() => {
    setFile(null);
    setFileErr('');
    setEditing(false);
    setSaveErr('');
    setOpenDirs({});
    if (!orgId || !userId) {
      setTree([]);
      setMemory(null);
      setTreeLoading(false);
      setMemoryLoading(false);
      return;
    }
    void loadTree(orgId, userId);
    void loadMemory(orgId, userId);
    return () => {
      treeSeq.current += 1;
      memSeq.current += 1;
      fileSeq.current += 1;
    };
  }, [orgId, userId, loadTree, loadMemory]);

  const openFile = async (path: string) => {
    if (!orgId || !userId) return;
    const ticket = ++fileSeq.current;
    setFileLoadingPath(path);
    setFileErr('');
    try {
      const data = await api.workspaceFile(orgId, userId, path);
      if (ticket !== fileSeq.current) return;
      setFile({ path: data.path || path, content: data.content || '', size: data.size || 0 });
    } catch (err) {
      if (ticket !== fileSeq.current) return;
      setFile(null);
      setFileErr((err as Error).message);
      toast('err', `文件读取失败：${(err as Error).message}`);
    } finally {
      if (ticket === fileSeq.current) setFileLoadingPath('');
    }
  };

  const saveMemory = async () => {
    if (!orgId || !userId || !isAdmin || saving) return;
    setSaving(true);
    setSaveErr('');
    try {
      await api.saveAgentMemory({ orgId, userId, agentId: 'default', content: draft });
      setEditing(false);
      await loadMemory(orgId, userId);
      toast('ok', '长期记忆已保存');
    } catch (err) {
      setSaveErr(`保存失败：${(err as Error).message}`);
      toast('err', `长期记忆保存失败：${(err as Error).message}`);
    } finally {
      setSaving(false);
    }
  };

  const renderLevel = (nodes: TreeNode[]): React.ReactNode => (
    <ul>
      {nodes.map((node) => {
        if (node.type === 'dir') {
          if (!node.children.length) {
            return (
              <li key={node.path}>
                <div className="tnode is-dir is-empty" title="更深层未展开">
                  <span className="tchev blank">
                    <IconChevron />
                  </span>
                  <IconFolder />
                  <span className="tname">{node.name}</span>
                  <span className="tsize">目录</span>
                </div>
              </li>
            );
          }
          const open = !!openDirs[node.path];
          return (
            <li key={node.path}>
              <button
                className="tnode is-dir"
                type="button"
                aria-expanded={open}
                title={node.path}
                onClick={() => setOpenDirs((prev) => ({ ...prev, [node.path]: !prev[node.path] }))}
              >
                <IconChevron />
                <IconFolder />
                <span className="tname">{node.name}</span>
              </button>
              {open ? renderLevel(node.children) : null}
            </li>
          );
        }
        return (
          <li key={node.path}>
            <button
              className={cls('tnode is-file', fileLoadingPath === node.path && 'is-busy')}
              type="button"
              title={node.path}
              onClick={() => void openFile(node.path)}
            >
              <span className="tchev blank">
                <IconChevron />
              </span>
              <IconFile />
              <span className="tname">{node.name}</span>
              <span className="tsize">{fmtBytes(node.size)}</span>
            </button>
          </li>
        );
      })}
    </ul>
  );

  const memoryUpdated = memory?.updatedAt
    ? new Date(toMillis(memory.updatedAt)).toLocaleString('zh-CN', { hour12: false })
    : '';
  const memoryNote = memory
    ? `${fmtBytes(memory.size)} · ${memoryUpdated ? memoryUpdated.slice(0, 16) : '尚未生成'}`
    : 'MEMORY.md';

  return (
    <>
      <div className="pane-sec">
        <div className="sec-head">
          <h2 className="sec-t">长期记忆</h2>
          <span className="sec-note mono" title={memoryUpdated ? `更新于 ${memoryUpdated}` : 'MEMORY.md'}>
            {memoryNote}
          </span>
          {isAdmin && memory && !editing ? (
            <button
              className="btn ghost xs"
              type="button"
              title="编辑 MEMORY.md"
              onClick={() => {
                setDraft(memory.content || '');
                setSaveErr('');
                setEditing(true);
              }}
            >
              编辑
            </button>
          ) : null}
        </div>

        {memoryErr ? (
          <ErrorBox>
            长期记忆载入失败：{memoryErr}
            <div>
              <button className="btn neutral sm" type="button" onClick={() => void loadMemory(orgId, userId)}>
                重试
              </button>
            </div>
          </ErrorBox>
        ) : memoryLoading && !memory ? (
          <Loading text="载入长期记忆…" />
        ) : editing ? (
          <>
            <textarea
              className="ta mono memory-edit"
              rows={10}
              value={draft}
              spellCheck={false}
              disabled={saving}
              title={`MEMORY.md 内容；超出上限（${fmtNum(memory?.limit)} 字符）时后端按最旧段落先淘汰`}
              onChange={(event) => setDraft(event.target.value)}
            />
            {saveErr ? (
              <p className="form-err" role="alert">
                {saveErr}
              </p>
            ) : null}
            <div className="form-actions memory-actions">
              <button
                className="btn ghost sm"
                type="button"
                disabled={saving}
                onClick={() => {
                  setEditing(false);
                  setSaveErr('');
                }}
              >
                取消
              </button>
              <button className="btn primary sm" type="button" disabled={saving} onClick={() => void saveMemory()}>
                {saving ? '保存中…' : '保存'}
              </button>
            </div>
          </>
        ) : !memory?.content ? (
          <p className="empty-line">暂无长期记忆</p>
        ) : (
          <pre className="memory-pre mono" tabIndex={0}>
            {memory.content}
          </pre>
        )}
      </div>

      <div className="pane-sec">
        <SectionHead title="工作区目录" note={`${fmtNum(tree.length)} 项`} />
        {treeErr ? (
          <ErrorBox>
            目录树载入失败：{treeErr}
            <div>
              <button className="btn neutral sm" type="button" onClick={() => void loadTree(orgId, userId)}>
                重试
              </button>
            </div>
          </ErrorBox>
        ) : treeLoading && !tree.length ? (
          <Loading text="载入目录树…" />
        ) : !tree.length ? (
          <Empty>工作区为空</Empty>
        ) : (
          <>
            <p className="ws-root mono" title={root}>
              {root || '--'}
            </p>
            <div className="tree">{renderLevel(tree)}</div>
          </>
        )}
      </div>

      {file || fileErr || fileLoadingPath ? (
        <div className="file-view">
          <div className="file-head">
            <span className="file-path mono" title={file?.path || fileLoadingPath}>
              {file?.path || fileLoadingPath || '--'}
            </span>
            <span className="file-size mono">{file ? fmtBytes(file.size) : fileLoadingPath ? '载入中…' : '--'}</span>
            <button
              className="btn ghost icon"
              type="button"
              aria-label="关闭文件预览"
              title="关闭预览"
              onClick={() => {
                fileSeq.current += 1;
                setFile(null);
                setFileErr('');
                setFileLoadingPath('');
              }}
            >
              ×
            </button>
          </div>
          <pre className="file-pre mono" tabIndex={0}>
            {fileErr ? `读取失败：${fileErr}` : file?.content || ''}
          </pre>
        </div>
      ) : null}
    </>
  );
}