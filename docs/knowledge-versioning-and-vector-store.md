# 知识库版本管理与向量存储设计方案（最新版）

> 状态：已实施并持续验证，检索增强与多模态索引均支持可选降级。
> 最新约束：**MySQL / PostgreSQL 仅作为关系数据库存储，不承担向量库角色；向量库使用已部署的 Milvus（`82.157.61.238:19530`）。**

## 1. 背景与现状

### 1.1 已落地改造

- 统一分块模块 `app/knowledge_index.py`：父块保上下文、子块按句子边界切分并保留重叠、短段落不丢弃；图片/视频/表格登记为独立资产块。
- `plat_chunks` 已扩展 `status`、`chunk_type`、`parent_chunk_id`、`context_text`、`content_hash`、`version`、`embedding_model`、`asset_kind`、`asset_ref`，并新增 `plat_index_events`。
- HR 导入与平台 reindex 已改为 `pending → active → 清理 stale` 的按文档原子切换；检索回填父上下文，关键词与向量融合召回。
- 两套向量口径并存：HR 使用确定性 96 维哈希向量，平台 Markdown 使用配置的 embedding 模型，按 `doc_id` 前缀区分，互不混用。

### 1.2 现存差距

- `version` 是文档级：改一段会换掉整篇所有块版本，旧块虽被清理，但不是段落级精准失效，浪费 embedding。
- 状态切换由多条非事务 SQL 完成，存在中间态。
- 关键词检索会读 `pending`，更新窗口内新旧内容可能同时可见。
- 旧块物理删除，没有保留期、回滚和审计快照。
- 存储后端目前只有 PostgreSQL（pgvector）与 SQLite 兜底。

## 2. 设计目标与核心原则

1. **即时失效**：任一内容更新提交后，旧版本立刻不可被检索到。
2. **一段时间有效**：内容有明确生效与失效时间，可查询任意时间点的内容。
3. **保留 / 回滚 / 审计**：历史版本不立即删除；可回滚到任意版本；每次变更留不可变审计记录。
4. **关系库是唯一事实源**：MySQL / PostgreSQL 只存关系数据，有效性、版本、审计一律由关系库裁定。
5. **向量库是派生索引**：独立向量数据库只存向量与引用，随时可从关系库重建。
6. **增量索引**：未变化段落不重新 embedding。

## 3. 数据模型

### 3.1 关系库：`plat_chunks` 演进

| 字段 | 说明 |
| --- | --- |
| `chunk_uid` | 物理主键 UUID，全局唯一 |
| `org_id` / `doc_id` | 租户与文档隔离 |
| `chunk_key` | 段落稳定标识（标题路径 + 段内序号），跨版本定位「同一段」 |
| `version` | 同一 `chunk_key` 内单调递增（由文档级改为块级） |
| `content` | 段落原文 |
| `content_hash` | 规范化内容 SHA-256，用于判断段落是否变化 |
| `valid_from` / `valid_to` | 业务有效时间区间，`valid_to IS NULL` 表示当前有效 |
| `tx_from` / `tx_to` | 系统记录时间区间，用于审计追溯 |
| `status` | `current` / `superseded` / `expired` / `rolled_back` |
| `superseded_by` | 替代它的 `chunk_uid`，形成版本链 |
| `parent_chunk_uid` | 父块引用 |
| `context_text` | Contextual Retrieval 前缀 |
| `change_id` | 关联审计事件 |
| `embedding_ref` | 向量库中的 id |
| `embedding_model` / `embedding_dim` / `embedding_hash` | 向量口径，防止混用 |
| `asset_kind` / `asset_ref` | 多模态资产标记 |

保留现有 `chunk_type`、`tokens`、`source`、`embedding_json`（仅作降级路径）。

### 3.2 约束与索引

- 唯一约束 `(org_id, doc_id, chunk_key, version)`。
- 同一 `(org_id, doc_id, chunk_key)` 最多一条 `valid_to IS NULL`：PostgreSQL 用部分唯一索引，MySQL 用生成列 `active_flag` 建唯一索引。
- 索引 `(org_id, status, valid_from, valid_to)`、`(org_id, doc_id, chunk_key)`、`(org_id, change_id)`。

### 3.3 审计事件表

由现有 `plat_index_events` 演进，或新增 `plat_content_changes`：

- `change_id`、`org_id`、`doc_id`
- `event_type`：`upsert` / `expire` / `rollback` / `reindex` / `cleanup`
- `before_hash` / `after_hash`、`changed_chunk_keys`
- `doc_version`、`actor`、`reason`、`created_at`、`status`

### 3.4 文档快照表 `plat_doc_snapshots`

- `doc_version`、`org_id`、`doc_id`、`valid_from`、`valid_to`、`chunk_uids`、`change_id`
- 只存引用不复制全文，避免存储膨胀，用于快速回答「某文档在 T 时刻的完整内容」。

## 4. 更新机制

### 4.1 双时间轴

- **业务有效时间** `valid_from / valid_to`：内容在业务上何时有效，检索只看这个区间。
- **系统记录时间** `tx_from / tx_to`：系统何时写入、何时替代这条记录，用于回答「昨天我们认为上周三的内容是什么」。

只用 `valid_to` 无法同时支持 as-of 查询和审计追溯，双时间轴可以。

### 4.2 追加式增量更新

1. 新内容切块，计算 `chunk_key` 与 `content_hash`。
2. 与当前有效版本按 `chunk_key` 对比：
   - hash 相同 → 不产生新记录（不重新 embedding）；
   - hash 不同 → 插入新版本（`version+1`, `valid_from=now`, `valid_to=NULL`）；
   - 新 key → 插入版本 1；
   - 消失的 key → 关闭旧版本 `valid_to=now`，标记 `expired`。
3. **单事务内**完成「关闭旧版本 + 插入新版本 + 写审计事件 + 写快照」。
4. 事务提交后旧内容立刻失效，不依赖向量同步。
5. 旧版本不删除，进入保留期。

### 4.3 检索语义

- 当前检索：`valid_to IS NULL AND status='current'`
- as-of 查询：`valid_from <= T AND (valid_to IS NULL OR valid_to > T)`
- 审计查询：`tx_from <= T AND (tx_to IS NULL OR tx_to > T)`

### 4.4 回滚

采用**新建回滚版本**而非指针回退：

- 读取目标历史版本内容，插入 `version+1`，`valid_from=now`，关闭当前版本并标记 `rolled_back`。
- 新版本 `content_hash` 与目标历史版本相同，可直接复用历史向量，零 embedding 成本。
- 版本链保持单调，审计链清晰，且能表达「在某个时间点决定回滚」这一动作。

### 4.5 保留与清理

- 热：当前有效版本，参与检索。
- 温：近期过期版本，保留期内可回滚、可 as-of 查询。
- 冷：超保留期后物理删除内容，但审计记录永久保留（可脱敏）。
- 保留期长度可配置，需与回滚需求匹配。

## 5. 向量侧设计

### 5.1 角色划分

- 关系库存内容、版本、有效期、审计，是唯一事实源。
- 向量库只存向量 + `chunk_uid` 引用 + 最小过滤字段（`org_id`、`chunk_key`、`status`、`valid_from/to`、`content_hash`），不存原文。

### 5.2 多版本向量策略（混合）

- 当前版本向量常驻，历史版本向量保留到与关系库相同的保留期。
- 检索时按 `status='current'` 过滤，历史向量不参与召回。
- 回滚时若目标版本向量仍在保留期 → 复用；否则重新 embedding。
- 清理任务同步清理关系库与向量库的过期版本。

### 5.3 写入一致性（outbox）

1. 关系库事务提交：切换版本 + 写 `pending` 事件。**此刻旧内容已失效。**
2. Worker 消费事件：调 embedding（或按 `content_hash` 复用历史向量）→ upsert 向量库 → 事件标记 `done`。
3. 检索：向量库召回候选 `chunk_uid` → 回关系库过滤有效版本 → 返回正文与父上下文。
4. 向量库残留的旧 id 即使被召回，也会被关系库过滤掉。
5. 定时对账：补齐缺失向量，删除孤儿向量。

**核心原则：向量库过滤是加速，关系库过滤是保证。** 新内容稍后可见可接受，旧内容必须立刻不可见。

### 5.4 向量库：Milvus

已部署 Milvus（`82.157.61.238:19530`），作为唯一向量存储后端。

**Collection 设计**

- 按向量维度分 collection：`kb_vectors_96`（HR 哈希向量）、`kb_vectors_1024`（平台模型向量），避免维度混用。
- Schema：`chunk_uid` VARCHAR(64) 主键；`org_id` VARCHAR(64) 作为 **Partition Key** 实现租户隔离；`doc_id` / `chunk_key` VARCHAR；`version` INT64；`content_hash` VARCHAR(64)；`status` VARCHAR(16)；`valid_from` / `valid_to` INT64（毫秒，`valid_to <= 0` 表示当前有效）；`embedding` FLOAT_VECTOR(dim)。
- 索引：`embedding` 用 HNSW + COSINE；`status`、`content_hash` 建标量索引以支持过滤。

**检索与写入**

- 写入：`upsert` 按 `chunk_uid`，payload 携带 status 与时间区间。
- 检索：`search` 的 filter 用 `org_id == ... && status == 'current'`，向量库先筛掉过期版本。
- 回滚：把目标历史向量的 `status` 更新为 `current`，当前版本改为 `rolled_back`，无需重新 embedding。
- 清理：过期向量按保留期从 Milvus 删除，关系库审计记录保留。

**隔离与一致性**

- 租户隔离两层：Milvus Partition Key（`org_id`）+ 关系库过滤。
- 版本有效性最终由关系库裁定，Milvus 过滤只是加速；即使召回旧向量，也会被关系库 `valid_to IS NULL` 过滤掉。

## 6. 多数据库支持

### 6.1 关系库抽象

- `Database` 接口统一 `execute` / `fetch` / `transaction`，按 dialect 转换占位符（`?` → `$n` / `%s`）。
- UPSERT 方言化：PostgreSQL / SQLite 用 `ON CONFLICT`，MySQL 用 `ON DUPLICATE KEY UPDATE`。
- DDL 按方言拆分，迁移改为版本化 `schema_migrations` 表 + 方言迁移脚本，替代现有 `try/except ALTER` 方式。
- MySQL / PostgreSQL 只承担关系存储，不启用任何向量列类型。

### 6.2 `VectorStore` 接口

```python
class VectorStore(Protocol):
    async def upsert(org_id, items: list[VectorItem]) -> None: ...
    async def delete(org_id, ids: list[str]) -> None: ...
    async def search(org_id, vector, top_k, filters) -> list[VectorHit]: ...
    async def health() -> bool: ...
```

实现顺序：`MilvusStore`（生产，已部署）→ `LocalVectorStore`（开发/降级）。

### 6.3 配置

```
DB_BACKEND=postgres|mysql|sqlite
DB_DSN=...
VECTOR_BACKEND=milvus|local
MILVUS_URI=http://82.157.61.238:19530
MILVUS_USER=
MILVUS_PASSWORD=
MILVUS_TOKEN=
EMBEDDING_DIM=1024
```

## 7. 迁移路线

| 阶段 | 内容 |
| --- | --- |
| 0（已完成） | 统一分块、状态字段、父上下文、融合检索、索引事件表 |
| 1 | 引入事务与 chunk 级版本、双时间轴字段 |
| 2 | 审计事件表、文档快照表、保留与清理任务 |
| 3 | `VectorStore` 抽象 + Milvus 适配器 + outbox worker + 对账 |
| 4 | MySQL 关系库方言支持 |
| 5 | 设置页展示存储后端状态与索引事件 |
| 6 | rerank、LLM Contextual Retrieval、OCR / 视觉嵌入（均可降级） |
| 7 | HR 文档 ID 稳定性、API 鉴权测试、前端多模态上传入口 |

## 8. 风险与权衡

- 向量同步是异步的，新内容在 worker 完成前不可被向量召回；但旧内容在事务提交时已失效，不影响核心保证。可让关键词检索走关系库作为即时兜底。
- 版本链与历史向量会膨胀，清理策略必须配套。
- as-of 查询性能依赖 `(org_id, valid_from, valid_to)` 索引。
- 回滚零成本依赖历史向量仍在保留期内。
- HR 的 96 维哈希向量与平台模型向量必须在 `embedding_hash` / `embedding_dim` 上严格区分，避免混用导致打分失真。

## 9. 完整流程

> 切块算指纹 → 关系库单事务「关旧开新」并写审计与快照 → 旧内容即时失效 → Worker 异步 embedding 并 upsert 向量库 → 检索时向量召回、关系库裁定有效性 → 对账与定期清理。

这套设计同时满足：**即时失效、可保留、可回滚、可审计、可 as-of 查询**，且向量库随时可从关系库重建。

## 10. 实施进度

- 已完成：
  - `VectorStore` 抽象层（`app/vector_stores.py`）、Milvus 与本地降级实现、账号密码 / token 鉴权配置。
  - 关系库双时间轴、chunk 级版本、审计事件与文档快照表（`app/store/db.py`）。
  - 段落级增量 diff、单事务原子切换、旧版本即时失效（`app/knowledge_versioning.py`）。
  - as-of 快照、版本历史、零成本回滚 API（平台与 HR 知识库）。
  - 保留期清理与向量对账任务（`app/knowledge_maintenance.py`）及维护 API。
  - 专项测试覆盖增量、失效、回滚、清理与对账，全量测试通过。
- 当前状态：Milvus 地址 `82.157.61.238:19530` 已连通，SDK 直连与适配层健康检查均通过；默认 `VECTOR_BACKEND=local`，设置 `VECTOR_BACKEND=milvus` 即可启用。当前连接无需鉴权，如需账号密码可配置 `MILVUS_USER` / `MILVUS_PASSWORD`，或配置 `MILVUS_TOKEN`。
- MySQL 关系库方言已实现并在本地 MySQL 8.4.7 验证：建表、读写、事务、版本化索引均正常；通过 `DB_BACKEND=mysql` 启用，连接串见 `MYSQL_DSN`。
- 后台定时调度与 outbox worker 已实现（`app/background_workers.py`），随应用生命周期启停；索引事件按 `pending → done/failed` 流转并自动重试，MySQL 方言已在本地 8.4.7 验证。
- 前端已接入版本历史、回滚、as-of 快照、索引事件与维护入口（`KnowledgeVersions.tsx`、知识库设置页）。
- 检索增强已接入且均可降级：rerank 模型（`app/rerank.py`，Cohere `/rerank` 与 `/score` 端点，失败保留启发式排序）；LLM Contextual Retrieval 前缀（`app/contextual.py`，仅对变更块生成，失败保留父块摘要）；OCR 与视觉嵌入（`app/multimodal.py`，OCR 文字进入资产块，视觉向量按维度对齐后融合）。
- HR 文档 ID 稳定性已实现：`hr_doc_titles` 记录历史标题到稳定 ID 的映射，显式 `documentId` 或旧标题均可复用原 ID；界面重命名走 `/hr/documents/{id}/rename`，版本链不会断裂。标题变化导致上下文前缀变化时也会生成新版本。
- 前端支持视频与表格上传入口，详情弹窗展示视频、表格资产与 OCR 文本；超过 25MB 的资产会跳过并提示。
- API 层测试已补充（`tests/test_knowledge_api.py`）：覆盖未登录 401、成员 403、跨租户隔离、维护参数 422、非法回滚版本 400、重命名校验与越权 documentId 拒绝。
- 全量验证：Python 专项与全量测试、前端 TypeScript 构建均通过。
