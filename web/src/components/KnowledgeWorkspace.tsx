// 行业工作台知识库：Finder 风格文件容器，右键菜单、拖放移动、多选与多层文件夹。
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { api } from '../api';
import { useApp } from '../state';
import type { HrDocument, HrDocumentResult, KnowledgeFile } from '../types';
import { Modal } from './Overlay';
import KnowledgeVersions from './KnowledgeVersions';
import { Button } from './ui/button';
import { Input } from './ui/input';
import { cls } from '../util';

const uid = (prefix: string) => `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`;
const DRAG_TYPE = 'application/x-knowledge-files';

function recomputePaths(files: KnowledgeFile[]): KnowledgeFile[] {
  const byId = new Map(files.map((file) => [file.id, file]));
  const pathOf = (file: KnowledgeFile): string => {
    if (!file.parentId) return file.name;
    const parent = byId.get(file.parentId);
    return parent ? `${pathOf(parent)} / ${file.name}` : file.name;
  };
  return files.map((file) => ({ ...file, path: pathOf(file) }));
}

function descendants(files: KnowledgeFile[], id: string): string[] {
  const children = files.filter((file) => file.parentId === id);
  return [id, ...children.flatMap((child) => descendants(files, child.id))];
}

function chainOf(files: KnowledgeFile[], id: string | null): KnowledgeFile[] {
  if (!id) return [];
  const node = files.find((file) => file.id === id);
  if (!node) return [];
  const parentChain = node.parentId ? chainOf(files, node.parentId) : [];
  return [...parentChain, node];
}

function seedFiles(docs: HrDocument[]): KnowledgeFile[] {
  return docs.map((doc) => ({
    id: uid('file'),
    name: doc.title || doc.documentId,
    type: 'file',
    parentId: null,
    path: doc.title || doc.documentId,
    docId: doc.documentId,
    kind: doc.kind,
    createdAt: doc.updatedAt || new Date().toISOString(),
  }));
}

interface AddEntry {
  title: string;
  text: string;
  images: string[];
  assets: Array<{ kind: string; ref: string; caption: string }>;
}

interface ContextState {
  x: number;
  y: number;
  file: KnowledgeFile | null;
}

export default function KnowledgeWorkspace() {
  const { org, isAdmin, toast } = useApp();
  const orgId = org?.orgId || '';
  const [config, setConfig] = useState<Record<string, unknown>>({});
  const [files, setFiles] = useState<KnowledgeFile[]>([]);
  const [docs, setDocs] = useState<HrDocument[]>([]);
  const [currentId, setCurrentId] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const [hits, setHits] = useState<Array<{ documentId: string; chunkNo: number; content: string; score: number }>>([]);
  const [addOpen, setAddOpen] = useState(false);
  const [detail, setDetail] = useState<HrDocument | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [context, setContext] = useState<ContextState | null>(null);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState('');
  const [dropTargetId, setDropTargetId] = useState<string | null>(null);
  const [moveIds, setMoveIds] = useState<string[] | null>(null);
  const [view, setView] = useState<'grid' | 'list'>('grid');
  const [expanded, setExpanded] = useState<string[]>([]);
  const [versionsDoc, setVersionsDoc] = useState<KnowledgeFile | null>(null);

  const load = useCallback(async () => {
    if (!orgId) {
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const [settings, docRows] = await Promise.all([api.orgSettings(orgId), api.hrDocuments(orgId)]);
      setConfig(settings.configJson || {});
      setDocs(Array.isArray(docRows) ? docRows : []);
      const stored = settings.configJson?.knowledgeFiles;
      setFiles(stored?.length ? stored : seedFiles(Array.isArray(docRows) ? docRows : []));
    } catch (err) {
      toast('err', `知识库载入失败：${(err as Error).message}`);
    } finally {
      setLoading(false);
    }
  }, [orgId, toast]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    const close = () => setContext(null);
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setContext(null);
        setMoveIds(null);
      }
    };
    window.addEventListener('click', close);
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('click', close);
      window.removeEventListener('keydown', onKey);
    };
  }, []);

  const persist = async (rows: KnowledgeFile[]) => {
    const next = recomputePaths(rows);
    setFiles(next);
    await api.saveOrgSettings({ orgId, configJson: { ...config, knowledgeFiles: next } });
  };

  const currentFolder = files.find((file) => file.id === currentId && file.type === 'folder');
  const breadcrumb = chainOf(files, currentId);
  const children = useMemo(() => files.filter((file) => file.parentId === currentId), [files, currentId]);
  const folderOptions = useMemo(
    () => files.filter((file) => file.type === 'folder').sort((a, b) => a.path.localeCompare(b.path)),
    [files],
  );

  const search = async () => {
    if (!query.trim()) return;
    setBusy(true);
    try {
      const result = await api.hrDocumentSearch({ orgId, query: query.trim() });
      setHits(result.hits || []);
    } catch (err) {
      toast('err', `检索失败：${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  };

  const createFolder = (parentId: string | null) => {
    const name = window.prompt('文件夹名称', '新建文件夹');
    if (!name?.trim()) return;
    void persist([
      ...files,
      { id: uid('folder'), name: name.trim(), type: 'folder', parentId, path: '', createdAt: new Date().toISOString() },
    ]);
    if (parentId) setExpanded((rows) => (rows.includes(parentId) ? rows : [...rows, parentId]));
  };

  const commitRename = (file: KnowledgeFile) => {
    const name = renameValue.trim();
    setRenamingId(null);
    if (!name || name === file.name) return;
    void (async () => {
      if (file.type === 'file' && file.docId) {
        try {
          await api.hrDocumentRename(orgId, file.docId, name);
          const refreshed = await api.hrDocuments(orgId);
          setDocs(Array.isArray(refreshed) ? refreshed : []);
        } catch (err) {
          toast('err', `重命名失败：${(err as Error).message}`);
          return;
        }
      }
      await persist(files.map((row) => (row.id === file.id ? { ...row, name } : row)));
    })();
  };

  const moveMany = (ids: string[], parentId: string | null) => {
    const invalid = ids.some((id) => parentId && descendants(files, id).includes(parentId));
    if (invalid) {
      toast('err', '不能移动进自己的子文件夹');
      return;
    }
    const moving = new Set(ids);
    void persist(files.map((row) => (moving.has(row.id) ? { ...row, parentId } : row)));
    if (parentId) setExpanded((rows) => (rows.includes(parentId) ? rows : [...rows, parentId]));
    setSelectedIds([]);
    setMoveIds(null);
    toast('ok', '已移动，文件存储位置保持不变');
  };

  const removeMany = (ids: string[]) => {
    if (!window.confirm(`确认删除选中的 ${ids.length} 项？文件夹内子项会一并从容器移除。`)) return;
    const removeSet = new Set(ids.flatMap((id) => descendants(files, id)));
    void persist(files.filter((row) => !removeSet.has(row.id)));
    setSelectedIds([]);
    if (removeSet.has(currentId || '')) setCurrentId(null);
  };

  const open = (file: KnowledgeFile) => {
    if (file.type === 'folder') {
      setCurrentId(file.id);
      setExpanded((rows) => (rows.includes(file.id) ? rows : [...rows, file.id]));
      return;
    }
    if (!file.docId) return;
    api.hrDocumentDetail(orgId, file.docId)
      .then(setDetail)
      .catch((err) => toast('err', `打开失败：${(err as Error).message}`));
  };

  const onSelect = (event: React.MouseEvent, file: KnowledgeFile) => {
    const multi = event.metaKey || event.ctrlKey;
    if (multi) {
      setSelectedIds((rows) => (rows.includes(file.id) ? rows.filter((id) => id !== file.id) : [...rows, file.id]));
    } else {
      setSelectedIds([file.id]);
    }
  };

  const onDragStart = (event: React.DragEvent, file: KnowledgeFile) => {
    const ids = selectedIds.includes(file.id) ? selectedIds : [file.id];
    setSelectedIds(ids);
    event.dataTransfer.effectAllowed = 'move';
    event.dataTransfer.setData(DRAG_TYPE, JSON.stringify(ids));
  };

  const dropIds = (event: React.DragEvent, parentId: string | null) => {
    event.preventDefault();
    event.stopPropagation();
    setDropTargetId(null);
    try {
      const ids = JSON.parse(event.dataTransfer.getData(DRAG_TYPE) || '[]') as string[];
      if (ids.length) moveMany(ids, parentId);
    } catch {
      /* 忽略非知识库拖入内容 */
    }
  };

  const openContext = (event: React.MouseEvent, file: KnowledgeFile | null) => {
    event.preventDefault();
    event.stopPropagation();
    if (file && !selectedIds.includes(file.id)) setSelectedIds([file.id]);
    setContext({ x: Math.min(event.clientX, window.innerWidth - 210), y: Math.min(event.clientY, window.innerHeight - 280), file });
  };

  const contextIds = context?.file ? (selectedIds.includes(context.file.id) ? selectedIds : [context.file.id]) : [];

  const renderTree = (parentId: string | null, depth = 0): React.ReactNode =>
    files
      .filter((file) => file.type === 'folder' && file.parentId === parentId)
      .map((folder) => {
        const hasChildren = files.some((file) => file.parentId === folder.id && file.type === 'folder');
        const isOpen = expanded.includes(folder.id);
        return (
          <div key={folder.id}>
            <div
              className={cls('kb-tree-item', currentId === folder.id && 'on', dropTargetId === folder.id && 'drop')}
              style={{ paddingLeft: 8 + depth * 16 }}
              onClick={() => open(folder)}
              onContextMenu={(event) => openContext(event, folder)}
              onDragOver={(event) => { event.preventDefault(); setDropTargetId(folder.id); }}
              onDragLeave={() => setDropTargetId(null)}
              onDrop={(event) => dropIds(event, folder.id)}
            >
              <button
                type="button"
                className={cls('kb-tree-arrow', isOpen && 'on')}
                onClick={(event) => {
                  event.stopPropagation();
                  setExpanded((rows) => (isOpen ? rows.filter((id) => id !== folder.id) : [...rows, folder.id]));
                }}
              >
                {hasChildren ? '▸' : '·'}
              </button>
              <span>▣</span> {folder.name}
            </div>
            {isOpen ? renderTree(folder.id, depth + 1) : null}
          </div>
        );
      });

  const renderItem = (file: KnowledgeFile) => (
    <div
      key={file.id}
      className={cls(
        view === 'grid' ? 'kb-file-card' : 'kb-file-row',
        file.type === 'folder' && 'is-folder',
        selectedIds.includes(file.id) && 'selected',
        dropTargetId === file.id && 'drop',
      )}
      draggable={!renamingId}
      onClick={(event) => onSelect(event, file)}
      onDoubleClick={() => open(file)}
      onContextMenu={(event) => openContext(event, file)}
      onDragStart={(event) => onDragStart(event, file)}
      onDragOver={(event) => { event.preventDefault(); if (file.type === 'folder') setDropTargetId(file.id); }}
      onDragLeave={() => setDropTargetId(null)}
      onDrop={(event) => dropIds(event, file.type === 'folder' ? file.id : file.parentId)}
    >
      <div className="kb-file-icon">{file.type === 'folder' ? '▣' : file.kind === '图文' ? '▧' : '▤'}</div>
      {renamingId === file.id ? (
        <input
          className="inp kb-rename"
          autoFocus
          value={renameValue}
          onChange={(event) => setRenameValue(event.target.value)}
          onBlur={() => commitRename(file)}
          onKeyDown={(event) => { if (event.key === 'Enter') commitRename(file); }}
          onClick={(event) => event.stopPropagation()}
        />
      ) : (
        <b title={file.path}>{file.name}</b>
      )}
      <small>{file.type === 'folder' ? '文件夹' : file.kind || '文档'}</small>
    </div>
  );

  return (
    <div className="kb-shell">
      <div className="kb-topbar">
        <Input
          className="kb-search"
          value={query}
          placeholder="搜索知识库内容"
          onChange={(event) => setQuery(event.target.value)}
          onKeyDown={(event) => { if (event.key === 'Enter') void search(); }}
        />
        <Button size="sm" onClick={() => void search()} disabled={busy}>{busy ? '检索中…' : '检索'}</Button>
        <div className="kb-view-toggle">
          <button type="button" className={cls(view === 'grid' && 'on')} onClick={() => setView('grid')} title="图标视图">▦</button>
          <button type="button" className={cls(view === 'list' && 'on')} onClick={() => setView('list')} title="列表视图">☰</button>
        </div>
        {isAdmin ? <Button variant="default" size="sm" onClick={() => setAddOpen(true)}>+ 添加知识库</Button> : null}
      </div>

      {hits.length ? (
        <div className="kb-hits">
          {hits.map((hit, index) => (
            <div key={`${hit.documentId}-${hit.chunkNo}-${index}`}>
              <b>{hit.documentId} · #{hit.chunkNo}</b>
              <span>{hit.content}</span>
              <small>score {hit.score}</small>
            </div>
          ))}
        </div>
      ) : null}

      <div className="kb-body">
        <aside className="kb-tree">
          <div
            className={cls('kb-tree-item', !currentId && 'on', dropTargetId === '__root' && 'drop')}
            onClick={() => setCurrentId(null)}
            onContextMenu={(event) => openContext(event, null)}
            onDragOver={(event) => { event.preventDefault(); setDropTargetId('__root'); }}
            onDragLeave={() => setDropTargetId(null)}
            onDrop={(event) => dropIds(event, null)}
          >
            <span>⌂</span> 全部文件
          </div>
          {renderTree(null)}
        </aside>

        <section
          className="kb-files"
          onContextMenu={(event) => { if (event.target === event.currentTarget) openContext(event, null); }}
          onDragOver={(event) => { if (event.target === event.currentTarget) { event.preventDefault(); setDropTargetId('__root'); } }}
          onDragLeave={() => setDropTargetId(null)}
          onDrop={(event) => { if (event.target === event.currentTarget) dropIds(event, null); }}
        >
          <header>
            <div className="kb-breadcrumb">
              <button type="button" onClick={() => setCurrentId(null)}>全部文件</button>
              {breadcrumb.map((folder) => (
                <React.Fragment key={folder.id}>
                  <span>/</span>
                  <button type="button" onClick={() => setCurrentId(folder.id)}>{folder.name}</button>
                </React.Fragment>
              ))}
            </div>
            {isAdmin ? <Button size="sm" variant="soft" onClick={() => createFolder(currentId)}>+ 新建文件夹</Button> : null}
          </header>
          {loading ? <p className="talent-muted">载入知识库…</p> : null}
          <div className={cls(view === 'grid' ? 'kb-file-grid' : 'kb-file-list')}>
            {children.map(renderItem)}
            {!loading && !children.length ? <div className="market-empty">此文件夹为空，右键可新建文件夹。</div> : null}
          </div>
        </section>
      </div>

      {context ? (
        <div className="kb-context-menu" style={{ left: context.x, top: context.y }} onClick={(event) => event.stopPropagation()}>
          {context.file ? (
            <>
              <button type="button" onClick={() => { open(context.file!); setContext(null); }}>打开{context.file.type === 'folder' ? '文件夹' : '文档'}</button>
              {context.file.type === 'file' && context.file.docId ? (
                <button type="button" onClick={() => { setVersionsDoc(context.file); setContext(null); }}>版本历史</button>
              ) : null}
              {isAdmin ? <button type="button" onClick={() => { setRenamingId(context.file!.id); setRenameValue(context.file!.name); setContext(null); }}>重命名</button> : null}
              {isAdmin ? <button type="button" onClick={() => { setMoveIds(contextIds); setContext(null); }}>移动到…</button> : null}
              {isAdmin ? <button type="button" onClick={() => { createFolder(context.file!.type === 'folder' ? context.file!.id : context.file!.parentId); setContext(null); }}>在此新建文件夹</button> : null}
              {isAdmin ? <button type="button" className="danger" onClick={() => { removeMany(contextIds); setContext(null); }}>删除</button> : null}
            </>
          ) : (
            <>
              {isAdmin ? <button type="button" onClick={() => { createFolder(currentId); setContext(null); }}>新建文件夹</button> : null}
              {isAdmin ? <button type="button" onClick={() => { setAddOpen(true); setContext(null); }}>添加知识库</button> : null}
              <button type="button" onClick={() => { void load(); setContext(null); }}>刷新</button>
            </>
          )}
          <div className="kb-context-hint">已选中 {selectedIds.length || 0} 项</div>
        </div>
      ) : null}

      {moveIds && moveIds.length ? (
        <MoveDialog
          folders={folderOptions.filter((folder) => !moveIds.some((id) => descendants(files, id).includes(folder.id)))}
          onClose={() => setMoveIds(null)}
          onConfirm={(parentId) => moveMany(moveIds, parentId)}
        />
      ) : null}

      {addOpen ? (
        <AddKnowledgeDialog
          orgId={orgId}
          folders={folderOptions}
          defaultFolderId={currentId}
          onClose={() => setAddOpen(false)}
          onCreated={(entries, folderId) => {
            const created = entries.map((entry) => ({
              id: uid('file'),
              name: entry.title,
              type: 'file' as const,
              parentId: folderId,
              path: '',
              docId: entry.docId,
              kind: entry.assets.length ? '多模态' : entry.images.length ? '图文' : '文档',
              createdAt: new Date().toISOString(),
            }));
            void persist([...files, ...created]).then(() => void load());
            setAddOpen(false);
            toast('ok', `已添加 ${entries.length} 个知识文件`);
          }}
        />
      ) : null}

      {versionsDoc?.docId ? (
        <KnowledgeVersions
          orgId={orgId}
          docId={versionsDoc.docId}
          title={versionsDoc.name}
          isAdmin={isAdmin}
          toast={toast}
          onClose={() => setVersionsDoc(null)}
        />
      ) : null}

      {detail ? (
        <Modal open onClose={() => setDetail(null)} title={detail.title} description={`${detail.kind} · ${detail.chunkCount} 个切片`}>
          <div className="kb-rich-view" dangerouslySetInnerHTML={{ __html: detail.text || '<p>暂无正文</p>' }} />
          {detail.images?.length ? (
            <div className="kb-images">{detail.images.map((image, index) => <img src={image} alt={`${detail.title}-${index}`} key={index} />)}</div>
          ) : null}
          {detail.assets?.length ? (
            <div className="kb-assets">
              {detail.assets.map((asset, index) => (
                <div className="kb-asset" key={`${asset.kind}-${index}`}>
                  {asset.kind === 'video' ? (
                    <video src={asset.ref} controls preload="metadata" />
                  ) : (
                    <a href={asset.ref} download={asset.caption || `资产-${index + 1}`}>
                      <span className="kb-asset-icon">{asset.kind === 'table' ? '▤' : '▣'}</span>
                      {asset.caption || asset.kind}
                    </a>
                  )}
                  {asset.ocrText ? <small>{asset.ocrText.slice(0, 120)}</small> : null}
                </div>
              ))}
            </div>
          ) : null}
        </Modal>
      ) : null}
    </div>
  );
}

function MoveDialog({
  folders,
  onClose,
  onConfirm,
}: {
  folders: KnowledgeFile[];
  onClose: () => void;
  onConfirm: (parentId: string | null) => void;
}) {
  const [target, setTarget] = useState<string | null>(null);
  return (
    <Modal open onClose={onClose} title="移动到文件夹" description="仅改变文件容器路径，实际知识文档存储位置不变。">
      <div className="kb-move-list">
        <label className={cls('kb-move-item', target === null && 'on')}>
          <input type="radio" checked={target === null} onChange={() => setTarget(null)} /> 全部文件（根目录）
        </label>
        {folders.map((folder) => (
          <label className={cls('kb-move-item', target === folder.id && 'on')} key={folder.id}>
            <input type="radio" checked={target === folder.id} onChange={() => setTarget(folder.id)} /> {folder.path}
          </label>
        ))}
      </div>
      <div className="form-actions">
        <button className="btn neutral" type="button" onClick={onClose}>取消</button>
        <button className="btn primary" type="button" onClick={() => onConfirm(target)}>移动</button>
      </div>
    </Modal>
  );
}

function AddKnowledgeDialog({
  orgId,
  folders,
  defaultFolderId,
  onClose,
  onCreated,
}: {
  orgId: string;
  folders: KnowledgeFile[];
  defaultFolderId: string | null;
  onClose: () => void;
  onCreated: (entries: Array<AddEntry & { docId: string }>, folderId: string | null) => void;
}) {
  const [mode, setMode] = useState<'rich' | 'upload'>('rich');
  const [title, setTitle] = useState('');
  const [folderId, setFolderId] = useState<string | null>(defaultFolderId);
  const [html, setHtml] = useState('');
  const [uploadEntries, setUploadEntries] = useState<AddEntry[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const editorRef = React.useRef<HTMLDivElement | null>(null);

  const exec = (command: string, value?: string) => {
    editorRef.current?.focus();
    document.execCommand(command, false, value);
    setHtml(editorRef.current?.innerHTML || '');
  };

  const readDataUrl = (file: File) => new Promise<string>((resolve) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ''));
    reader.readAsDataURL(file);
  });

  const pickFiles = async (input: HTMLInputElement) => {
    const entries: AddEntry[] = [];
    for (const file of Array.from(input.files || [])) {
      const lower = file.name.toLowerCase();
      const isTable = /\.(csv|tsv|xlsx|xls)$/.test(lower);
      const isLargeAsset = (file.type.startsWith('video/') || isTable) && file.size > 25 * 1024 * 1024;
      if (isLargeAsset) {
        setError(`${file.name} 超过 25MB，已跳过（资产以内嵌 data URL 登记）`);
        continue;
      }
      if (file.type.startsWith('image/')) {
        entries.push({ title: file.name, text: '', images: [await readDataUrl(file)], assets: [] });
      } else if (file.type.startsWith('video/')) {
        entries.push({
          title: file.name,
          text: `视频资产：${file.name}`,
          images: [],
          assets: [{ kind: 'video', ref: await readDataUrl(file), caption: file.name }],
        });
      } else if (isTable) {
        const ref = await readDataUrl(file);
        const text = /\.(csv|tsv)$/.test(lower) ? await file.text() : `表格资产：${file.name}`;
        entries.push({
          title: file.name,
          text,
          images: [],
          assets: [{ kind: 'table', ref, caption: file.name }],
        });
      } else {
        entries.push({ title: file.name, text: await file.text(), images: [], assets: [] });
      }
    }
    setUploadEntries(entries);
  };

  const save = async () => {
    const entries: AddEntry[] = mode === 'rich'
      ? [{ title: title.trim(), text: html, images: [], assets: [] }]
      : uploadEntries;
    if (!entries.length || entries.some((item) => !item.title.trim() || (!item.text.trim() && !item.images.length && !item.assets.length))) {
      return setError('请填写标题与内容，或选择要上传的文件。');
    }
    setBusy(true);
    setError('');
    try {
      const results: Array<AddEntry & { docId: string }> = [];
      for (const entry of entries) {
        const result: HrDocumentResult = await api.hrDocumentImport({
          orgId,
          title: entry.title.trim(),
          text: entry.text,
          images: entry.images,
          assets: entry.assets,
        });
        results.push({ ...entry, docId: result.documentId });
      }
      onCreated(results, folderId);
    } catch (err) {
      setError(`添加失败：${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open onClose={onClose} title="添加知识库" description="使用富文本编写内容，或上传文档、图片、视频与表格。">
      <div className="form kb-add-form">
        <div className="provider-tabs" role="tablist" aria-label="添加方式">
          <button type="button" role="tab" aria-selected={mode === 'rich'} className={cls('provider-tab', mode === 'rich' && 'on')} onClick={() => setMode('rich')}>富文本内容</button>
          <button type="button" role="tab" aria-selected={mode === 'upload'} className={cls('provider-tab', mode === 'upload' && 'on')} onClick={() => setMode('upload')}>上传文件</button>
        </div>
        <Field label="目标文件夹" htmlFor="kbFolder">
          <div className="select">
            <select id="kbFolder" value={folderId || ''} onChange={(event) => setFolderId(event.target.value || null)}>
              <option value="">全部文件（根目录）</option>
              {folders.map((folder) => <option value={folder.id} key={folder.id}>{folder.path}</option>)}
            </select>
            <svg viewBox="0 0 12 12" className="chev" aria-hidden="true"><path d="m2.5 4.5 3.5 3.5 3.5-3.5" /></svg>
          </div>
        </Field>
        {mode === 'rich' ? (
          <>
            <Field label="标题" htmlFor="kbTitle">
              <Input id="kbTitle" value={title} placeholder="知识标题" onChange={(event) => setTitle(event.target.value)} />
            </Field>
            <div className="kb-editor">
              <div className="kb-editor-toolbar">
                <button type="button" onClick={() => exec('bold')}>B</button>
                <button type="button" onClick={() => exec('italic')}><i>I</i></button>
                <button type="button" onClick={() => exec('insertUnorderedList')}>列表</button>
                <button type="button" onClick={() => exec('formatBlock', 'h3')}>标题</button>
              </div>
              <div ref={editorRef} className="kb-editor-area" contentEditable suppressContentEditableWarning data-placeholder="输入知识内容…" onInput={(event) => setHtml(event.currentTarget.innerHTML)} />
            </div>
          </>
        ) : (
          <Field label="选择文件" htmlFor="kbUpload" hint="支持文本、Markdown、图片、视频与 CSV/Excel 表格，可多选">
            <input id="kbUpload" className="inp" type="file" multiple accept=".txt,.md,.html,.json,.csv,.tsv,.xlsx,.xls,image/*,video/*" onChange={(event) => void pickFiles(event.currentTarget)} />
          </Field>
        )}
        {uploadEntries.length ? <p className="hint">已选择 {uploadEntries.length} 个文件：{uploadEntries.map((item) => item.title).join('、')}</p> : null}
        {error ? <p className="form-msg err" role="alert">{error}</p> : null}
        <div className="form-actions">
          <button className="btn neutral" type="button" onClick={onClose}>取消</button>
          <button className="btn primary" type="button" disabled={busy} onClick={() => void save()}>{busy ? '添加中…' : '添加知识库'}</button>
        </div>
      </div>
    </Modal>
  );
}

function Field({ label, htmlFor, hint, children }: { label: string; htmlFor?: string; hint?: string; children: React.ReactNode }) {
  return (
    <label className="field" htmlFor={htmlFor}>
      <span>{label}</span>
      {children}
      {hint ? <small>{hint}</small> : null}
    </label>
  );
}
