// 招聘工作台：公司结构管理，按公司 → 多层级部门 → 员工组织成树。
import React, { useCallback, useEffect, useState } from 'react';
import { api } from '../api';
import { useApp } from '../state';
import type { CompanySetting, OrgNode } from '../types';
import { Button } from './ui/button';
import { Card, CardHeader, CardTitle } from './ui/card';
import { Input } from './ui/input';

const uid = (prefix: string) => `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`;

function mapTree(nodes: OrgNode[], id: string, patch: (node: OrgNode) => OrgNode): OrgNode[] {
  return nodes.map((node) =>
    node.id === id
      ? patch(node)
      : { ...node, children: node.children ? mapTree(node.children, id, patch) : undefined },
  );
}

function addChild(nodes: OrgNode[], parentId: string, child: OrgNode): OrgNode[] {
  return nodes.map((node) =>
    node.id === parentId
      ? { ...node, children: [...(node.children || []), child] }
      : { ...node, children: node.children ? addChild(node.children, parentId, child) : undefined },
  );
}

function removeNode(nodes: OrgNode[], id: string): OrgNode[] {
  return nodes
    .filter((node) => node.id !== id)
    .map((node) => ({ ...node, children: node.children ? removeNode(node.children, id) : undefined }));
}

function departmentPaths(node: OrgNode, prefix = ''): string[] {
  if (node.type !== 'department') return [];
  const path = prefix ? `${prefix} / ${node.name}` : node.name;
  const nested = (node.children || []).flatMap((child) => departmentPaths(child, path));
  return [path, ...nested];
}

function deriveCompanies(tree: OrgNode[]): CompanySetting[] {
  return tree
    .filter((node) => node.type === 'company')
    .map((company) => ({
      id: company.id,
      name: company.name,
      regions: company.regions || [],
      departments: (company.children || []).flatMap((child) => departmentPaths(child)),
    }));
}

function legacyTree(companies: CompanySetting[]): OrgNode[] {
  return companies.map((company) => ({
    id: company.id || uid('co'),
    name: company.name,
    type: 'company',
    regions: company.regions || [],
    children: company.departments.map((department) => ({
      id: uid('dept'),
      name: department,
      type: 'department',
    })),
  }));
}

export default function CompanyStructure() {
  const { org, isAdmin, toast } = useApp();
  const orgId = org?.orgId || '';
  const [tree, setTree] = useState<OrgNode[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!orgId) {
      setLoading(false);
      return;
    }
    let alive = true;
    setLoading(true);
    api.orgSettings(orgId)
      .then((settings) => {
        if (!alive) return;
        const config = settings.configJson || {};
        setTree(config.orgTree?.length ? config.orgTree : legacyTree(config.companies || []));
      })
      .catch((err) => {
        if (alive) setError((err as Error).message);
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => { alive = false; };
  }, [orgId]);

  const save = async () => {
    if (!orgId || saving) return;
    setSaving(true);
    try {
      await api.saveOrgSettings({
        orgId,
        configJson: { companies: deriveCompanies(tree), orgTree: tree },
      });
      toast('ok', '公司结构已保存');
    } catch (err) {
      toast('err', `保存失败：${(err as Error).message}`);
    } finally {
      setSaving(false);
    }
  };

  const addCompany = () => {
    setTree((rows) => [...rows, { id: uid('co'), name: '新公司', type: 'company', regions: [], children: [] }]);
  };

  const addDepartment = (parentId: string) => {
    setTree((rows) => addChild(rows, parentId, { id: uid('dept'), name: '新部门', type: 'department', children: [] }));
  };

  const addEmployee = (parentId: string) => {
    setTree((rows) => addChild(rows, parentId, { id: uid('emp'), name: '新员工', type: 'employee', title: '', email: '' }));
  };

  const patchNode = (id: string, patch: Partial<OrgNode>) => {
    setTree((rows) => mapTree(rows, id, (node) => ({ ...node, ...patch })));
  };

  const remove = (id: string) => {
    setTree((rows) => removeNode(rows, id));
  };

  const addRegion = (id: string, input: HTMLInputElement) => {
    const value = input.value.trim();
    if (!value) return;
    const node = findNode(tree, id);
    const regions = node?.regions || [];
    if (!regions.includes(value)) patchNode(id, { regions: [...regions, value] });
    input.value = '';
  };

  const renderNode = (node: OrgNode): React.ReactNode => (
    <div className="org-tree-node" key={node.id}>
      <div className="org-node-row">
        <span className={clsOrgType(node.type)}>{typeLabel(node.type)}</span>
        <Input
          className="org-node-name"
          value={node.name}
          disabled={!isAdmin}
          onChange={(event) => patchNode(node.id, { name: event.target.value })}
        />
        {node.type === 'employee' ? (
          <>
            <Input className="org-node-meta" value={node.title || ''} disabled={!isAdmin} placeholder="岗位" onChange={(event) => patchNode(node.id, { title: event.target.value })} />
            <Input className="org-node-meta" value={node.email || ''} disabled={!isAdmin} placeholder="邮箱" onChange={(event) => patchNode(node.id, { email: event.target.value })} />
          </>
        ) : null}
        {node.type === 'company' ? (
          <div className="org-regions">
            {(node.regions || []).map((region) => (
              <button type="button" key={region} disabled={!isAdmin} onClick={() => patchNode(node.id, { regions: (node.regions || []).filter((item) => item !== region) })}>{region} ×</button>
            ))}
            {isAdmin ? <input placeholder="+ 地区" onKeyDown={(event) => { if (event.key === 'Enter') { event.preventDefault(); addRegion(node.id, event.currentTarget); } }} /> : null}
          </div>
        ) : null}
        {isAdmin && node.type !== 'employee' ? (
          <>
            <Button size="sm" variant="ghost" onClick={() => addDepartment(node.id)}>+ 部门</Button>
            <Button size="sm" variant="ghost" onClick={() => addEmployee(node.id)}>+ 员工</Button>
          </>
        ) : null}
        {isAdmin ? <Button size="sm" variant="ghost" onClick={() => remove(node.id)}>删除</Button> : null}
      </div>
      {node.children?.length ? (
        <div className="org-node-children">{node.children.map(renderNode)}</div>
      ) : null}
    </div>
  );

  return (
    <Card>
      <CardHeader>
        <CardTitle>公司结构管理</CardTitle>
        <div className="talent-actions">
          {isAdmin ? <Button variant="soft" size="sm" onClick={addCompany}>+ 添加公司</Button> : null}
          {isAdmin ? <Button variant="default" size="sm" disabled={saving} onClick={() => void save()}>{saving ? '保存中…' : '保存结构'}</Button> : null}
        </div>
      </CardHeader>
      <div className="org-structure">
        {error ? <p className="form-msg err">{error}</p> : null}
        {loading ? <p className="talent-muted">载入公司结构…</p> : null}
        {!loading && !tree.length ? <div className="market-empty">暂无公司，点击「添加公司」开始搭建组织结构。</div> : null}
        {tree.map(renderNode)}
      </div>
    </Card>
  );
}

function findNode(nodes: OrgNode[], id: string): OrgNode | undefined {
  for (const node of nodes) {
    if (node.id === id) return node;
    const found = node.children ? findNode(node.children, id) : undefined;
    if (found) return found;
  }
  return undefined;
}

function typeLabel(type: OrgNode['type']): string {
  return type === 'company' ? '公司' : type === 'department' ? '部门' : '员工';
}

function clsOrgType(type: OrgNode['type']): string {
  return `org-type org-type-${type}`;
}
