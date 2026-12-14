# sg-mem 虚拟文件系统（VFS）方案

> 状态：方案稿（2026-12-13）
>
> 目标读者：sg-mem-server 后端开发者
>
> 关联现状：`server/repositories/storage.py`、`server/repositories/memory_store/`、`server/domain/access.py`、
> `server/repositories/search_store.py`、`server/repositories/db.py`、`server/api/client.py`

## 1. 目标与边界

### 1.1 目标

把 sg-mem 的存储从“直接扫目录文件”演进为**面向用户的虚拟文件系统**：

- 对外：稳定的虚拟路径/URI 语义（用户、Agent、MCP 看到的是同一套逻辑文件系统）。
- 对内：内容**落真实文件**（保留“文件即记忆”），同时**双写 DB 索引/缓存**加速读取。
- 权限：沿用现有 space/member/layer 模型，在 VFS 层统一裁决。
- 可恢复：DB 只是加速层，可从真实文件重建。

### 1.2 非目标（本方案不做）

- 不做跨机分布式文件系统。
- 不引入外部对象存储/向量数据库依赖（保持本地优先、可离线）。
- 不兼容旧目录布局（当前处于封闭开发，按现行空间布局演进）。
- 不把大二进制对象全文塞进 sqlite（大文件只存元数据/摘要索引）。

## 2. 现状（作为改造基线）

当前模型已经有 VFS 雏形：

| 层 | 现状 | 问题 |
| --- | --- | --- |
| 命名空间 | 空间内相对 URI：`user/<uid>/...`、`public/...` | 规则分散在 `memory_store.parse_uri` / `storage` / `access` |
| 权限 | `access.py` 按 role/memory_access/layer 判断 | 权限与文件操作耦合在各路由里 |
| 真实存储 | Markdown 文件（front-matter + body）原子写入 | 文件是唯一真源，但读要扫盘 |
| 元数据 | front-matter + 文件 stat | list/search/overview 需要反复读文件解析 |
| 检索 | `search_store` 扫描全部条目打分；向量缓存 `.state/vectors.json` | 条目多时扫盘/解析成本线性增长 |
| 运行数据 | `runtime.db`（用户/空间/key/审计/llm调用） | 记忆内容没有 DB 索引 |

现状优点要保留：**文件可读、可备份、可人工修、可 git 管理**。

## 3. 核心设计

### 3.1 一句话

```text
虚拟路径（用户看到） -> VFS 服务（鉴权/解析/策略） -> 真实文件（真源） + SQLite 索引缓存（加速）
```

### 3.2 三层模型

```text
┌─────────────────────────────────────────────────────┐
│                 Logical VFS（对外）                  │
│  URI/路径: user/<uid>/memories/...  public/...      │
│  API: read/write/edit/list/stat/tree/search/forget  │
└──────────────────────┬──────────────────────────────┘
                       │
┌──────────────────────▼──────────────────────────────┐
│               VFS Service（内核）                    │
│  路径规范化 · 权限裁决 · 类型识别 · 双写编排 · 缓存  │
│  一致性校验 · 审计钩子 · reconcile                  │
└───────────┬───────────────────────────┬─────────────┘
            │                           │
┌───────────▼───────────┐   ┌───────────▼─────────────┐
│   File Store（真源）   │   │  SQLite Index/Cache     │
│ space 目录真实文件      │   │ vfs_nodes / vfs_blobs   │
│ Markdown/资源/附件      │   │ 元数据+正文缓存+检索字段 │
└───────────────────────┘   └─────────────────────────┘
```

原则：**文件是 source of truth，DB 是 materialized index/cache**。

## 4. 虚拟命名空间设计

### 4.1 规范路径（Canonical Path）

继续使用“空间内相对路径”作为 canonical VFS path（与现有 URI 兼容语义）：

```text
user/<user_id>/memories/preferences/<id>.md
user/<user_id>/memories/entities/<id>.md
user/<user_id>/resources/notes/<id>.md
user/<user_id>/decisions/<id>.md
user/<user_id>/SOUL.md
public/memories/experiences/<id>.md
public/resources/wiki/<page>.md
public/decisions/<id>.md
rules/experience.md
```

约束：

- 必须相对路径；禁止 `..`、绝对路径、空段、`\0`。
- 统一 `/` 分隔，存储时规范化。
- 路径必须落在当前 space 的允许根内（复用 `storage.normalize_rel/resolve_space_dir` 思路）。
- `user/<uid>/...` 中 `<uid>` 是逻辑层身份段，不信任客户端伪造权限。

### 4.2 逻辑 URI（可选展示）

对外展示可增加协议前缀（不改变落盘）：

```text
sgm://spaces/<space_id>/user/<uid>/memories/...
sgm://spaces/<space_id>/public/...
```

API 内部仍以 space + canonical path 为主；`sgm://` 仅作为解析/展示格式，后续可加。

### 4.3 节点类型

| kind | 说明 | 示例 |
| --- | --- | --- |
| `dir` | 虚拟目录/真实目录 | `public/memories/preferences` |
| `file` | 普通文件 | `public/resources/wiki/xxx.md` |
| `memory` | 带 front-matter 的记忆条目（file 子类） | `user/u1/memories/events/a.md` |
| `decision` | 决策记录（受保护） | `*/decisions/*.md` |
| `rule` | 空间规则 | `rules/*.md` |
| `soul` | 画像文件 | `*/SOUL.md` |

## 5. 真实落盘布局（Source of Truth）

保持现有空间目录布局（AGENTS/现有代码已采用）：

```text
<data_root>/spaces/<space_id>/
  README.md
  AGENTS.md
  RESOURCE_POLICY.md
  rules/
  user/<user_id>/
    MEMORY.md  SOUL.md
    memories/{preferences,entities,events,experiences}/
    resources/{notes,inbox,...}/
    decisions/ captures/ skills/
  public/
    MEMORY.md  SOUL.md
    memories/{preferences,entities,events,experiences}/
    resources/{notes,inbox,docs,wiki,...}/
    decisions/ skills/
```

落盘规则：

- 文本记忆：Markdown（front-matter + body），原子写（tmp + fsync + rename）。
- 非 Markdown 资源：原样落文件（后续资源上传）。
- `.state/` 仍可放本地派生缓存；但核心索引进入 `runtime.db`（或独立 sqlite，不放脏在空间内容树里）。
- 禁止把 DB/WAL/临时文件写入 `public/`、`user/<uid>/` 内容目录。

## 6. DB 双写与缓存

### 6.1 新增表（runtime.db 扩展）

```sql
CREATE TABLE IF NOT EXISTS vfs_nodes (
  space_id      TEXT NOT NULL,
  uri           TEXT NOT NULL,          -- canonical path
  parent_uri    TEXT NOT NULL,
  name          TEXT NOT NULL,
  kind          TEXT NOT NULL,          -- dir/file/memory/decision/rule/soul
  layer         TEXT,                   -- self/space/null
  author        TEXT,
  entry_type    TEXT,                   -- preference/entity/.../decision/note/resource/wiki
  title         TEXT,
  tags_json     TEXT,
  meta_json     TEXT,                   -- front-matter/扩展属性
  content_hash  TEXT,                   -- sha256 (文件内容)
  size_bytes    INTEGER NOT NULL DEFAULT 0,
  mtime_ns      INTEGER NOT NULL DEFAULT 0,
  is_deleted    INTEGER NOT NULL DEFAULT 0,
  content_text  TEXT,                   -- 文本缓存（md/txt，小文件）
  content_ref   TEXT,                   -- 大文件/二进制可空
  indexed_at    TEXT,
  updated_at    TEXT NOT NULL,
  PRIMARY KEY (space_id, uri)
);
CREATE INDEX IF NOT EXISTS idx_vfs_nodes_space_parent
  ON vfs_nodes(space_id, parent_uri, is_deleted, name);
CREATE INDEX IF NOT EXISTS idx_vfs_nodes_space_type
  ON vfs_nodes(space_id, entry_type, is_deleted, updated_at);
CREATE INDEX IF NOT EXISTS idx_vfs_nodes_space_author
  ON vfs_nodes(space_id, author, is_deleted, updated_at);
```

可选后续表：

- `vfs_fts(uri, title, body, tags)`：SQLite FTS5 加速关键词检索。
- `vfs_vectors`：向量元数据（或继续文件缓存，但 key/状态纳入 DB）。

### 6.2 写入流程（双写）

以 `write/edit/share/mv/rm` 为例：

```text
1. VFS.resolve(path)          -> 规范化路径、定位 space/layer/author
2. access.authorize(...)      -> 权限检查（不可见统一 404）
3. FileStore.write(tmp+rename)-> 真实文件落盘（真源先成功）
4. DB.upsert(vfs_nodes)       -> 写元数据/正文缓存/mtime/hash（事务）
5. post hooks                 -> MEMORY.md 重建、向量缓存失效/更新、审计
```

失败处理：

- 第 3 步失败：DB 不写，直接报错。
- 第 3 步成功、第 4 步失败：文件已是真源；返回可重试错误并标记 `needs_reconcile=1`，
  后台/下次读取可按文件修复 DB。
- 删除：先删/移走文件（或移回收站），再 DB 标记删除（或真删行）；以回收站记录可追溯。

> “双写”这里定义为：**一次逻辑写操作同时维护文件与 DB 索引**；文件优先保证不丢内容，
> DB 保证可重建。

### 6.3 读取流程（缓存加速）

```text
read(uri):
  1. resolve + authorize
  2. DB 查 vfs_nodes
  3. 若命中且 fresh（mtime_ns/size/hash 与文件一致） -> 直接返回缓存元数据/正文
  4. 若缺失或 stale -> 读真实文件 -> 解析 front-matter -> 回填 DB -> 返回
  5. 文件不存在但 DB 存在 -> 清理脏索引 -> 404
```

`fresh` 判定（由轻到重）：

1. `mtime_ns + size` 命中：认为 fresh（默认）。
2. 对敏感操作（导出/审计/手工修复后）可启用 hash 校验。

### 6.4 列举/检索流程

- `list/stat/tree`：优先查 DB（按 `parent_uri/type/layer/author` 过滤），不扫盘。
- `search`：先走 DB/FTS 候选（标题、标签、正文缓存、元数据）；向量召回作为第二路信号。
- `overview`：直接 SQL 聚合（count/group by type/layer/author），避免全量扫描。
- DB miss（冷启动/重建后）：触发按目录惰性回填或后台全量 reconcile。

## 7. VFS 服务接口（内部）

建议新增 `server/vfs.py`（或 `server/vfs/` 包），收口路径和双写：

```python
class VfsService:
    def stat(self, space_dir, identity, uri) -> Node: ...
    def read(self, space_dir, identity, uri) -> NodeWithContent: ...
    def list(self, space_dir, identity, parent, **opts) -> list[Node]: ...
    def write_text(self, space_dir, identity, uri, content, **meta) -> Node: ...
    def write_memory(self, space_dir, identity, payload) -> Node: ...
    def mkdir(self, space_dir, identity, uri) -> Node: ...
    def mv(self, space_dir, identity, src, dst) -> Node: ...
    def rm(self, space_dir, identity, uri) -> dict: ...
    def reconcile(self, space_dir, scope=None) -> Report: ...
```

分层职责：

- `storage.py`：继续负责物理路径安全（data_root 边界、回收站）。
- `access.py`：继续负责权限裁决（只补“节点级”动作）。
- `memory_store.py`：逐步下沉为“Markdown 记忆编码/解码器”（front-matter/body/模板）。
- `vfs.py`：唯一允许同时触碰“文件 + vfs_nodes”的编排层。
- `routers/*`：只做参数校验和调用 VFS，不直接 `os.walk/read/write`。

## 8. API 演进

### 8.1 原则：扩展现有 `memory/*`，不新开 `fs/*` 平行面

VFS 是 memory 存储的内核实现，不单独再造一套 `/api/v1/fs/*` 对外面。
对外继续以 `memory/*`（及既有 admin 接口）为主，通过**增加 `uri` 支持**把现有 API
从“记忆条目接口”平滑扩展为“可寻址的虚拟文件接口”。

这样客户端/MCP 不需要理解两套并行协议；已有 `memory/read|edit|forget|share` 本来就以
`uri` 为主键，继续沿用。

### 8.2 给 `memory/*` 增加 URI/VFS 支持

| API | 现状 | 增加的 URI/VFS 能力 |
| --- | --- | --- |
| `POST /api/v1/memory/write` | 按 type/title/content 生成条目 | 支持可选 `uri`（或 `path`）定点写入虚拟路径；无 `uri` 时保持自动生成；支持 `mode`（create/replace）与文本资源写入 |
| `POST /api/v1/memory/read` | 按 `uri` 读条目 | 保持 `uri` 必填；返回节点元信息（kind/layer/author/mtime/hash/size）+ 内容，统一覆盖 memory/rule/soul/文本资源 |
| `POST /api/v1/memory/edit` | 按 `uri` 改条目 | 保持 `uri`；支持普通文本文件的局部编辑（受 kind/权限约束） |
| `POST /api/v1/memory/list` | 按 type/layer/tags 过滤 | 支持 `uri`/`parent` 作为目录作用域（列某个虚拟目录下节点）；支持 `recursive`/`limit`/`offset`/`sort` |
| `POST /api/v1/memory/search` | 全空间检索 | 支持 `uri`/`parent` 限定检索范围；结果返回 canonical `uri` |
| `POST /api/v1/memory/forget` | 按 `uri` 删除条目 | 保持 `uri`；补充目录/资源删除语义（`recursive`）与回收站策略，决策记录仍禁止删除 |
| `POST /api/v1/memory/overview` | 空间概览 | 支持 `uri`/`parent` 查看子树概览（按 kind/type/layer 聚合） |
| `POST /api/v1/memory/share` | self -> public | 保持 `uri`；后续可扩展为通用 `mv/copy` 语义（受权限限制） |

按需补充的 memory/* 原生动作（仍在 memory 命名空间内，不另起 fs/*）：

```text
POST /api/v1/memory/stat      {uri}                 # 只看元信息，不取正文
POST /api/v1/memory/mkdir     {uri}                 # 创建虚拟目录/资源容器
POST /api/v1/memory/mv        {from_uri, to_uri}    # 移动/重命名（后续）
POST /api/v1/memory/tree      {uri, depth?, limit?} # 树形浏览
POST /api/v1/memory/reconcile {uri?/scope?}         # 管理/owner 触发索引重建
```

说明：

- `uri` 一律使用空间内 canonical path（如 `user/<uid>/memories/preferences/x.md`、`public/resources/wiki/a.md`）。
- 不引入新的 `/api/v1/fs/*` 路由；如未来确有独立文件域，再评估，但不作为本次 VFS 方案的主接口。
- MCP 侧对应扩展现有 memory 工具的 `uri` 参数；如需补工具，也优先命名为 memory 语义（例如 `memory_stat/memory_tree`），避免再造一套 fs 协议。

## 9. 一致性、恢复与观测

### 9.1 一致性策略

- 文件是真源：任何冲突以文件内容为准。
- DB 是索引：允许短暂缺失，通过 reconcile 修复。
- 写入采用“文件成功优先”。
- `vfs_nodes` 记录 `content_hash/mtime_ns/size_bytes/indexed_at`，支持快速判 stale。

### 9.2 Reconcile（重建）

触发方式：

- 管理端手动触发（全量/单 space/单前缀）。
- 启动后后台惰性检查（发现 DB 空或版本不匹配时）。
- 读到 stale/miss 时惰性回填。

重建算法（单 space）：

```text
walk space_dir -> 生成文件清单(uri, stat, hash?)
upsert 到 vfs_nodes
将 DB 中存在但文件不存在的行标记 deleted/orphan
输出 report: scanned, upserted, deleted, errors
```

### 9.3 观测

- 审计：沿用 `audit_events`，补 `vfs.write/read/rm/mv/reconcile`。
- 指标：`vfs_read_db_hit/miss`、`vfs_write_latency`、`vfs_reconcile_errors`。
- 调试：`/admin/api/spaces/:id/vfs/health` 返回索引条数、孤儿行、最近 reconcile。

## 10. 安全与权限

- 所有路径先 `normalize_rel`，再做 space 边界 realpath 检查。
- 所有节点访问先过 `access.authorize_entry/action`；不可见资源返回 404（不泄露存在）。
- 写操作限制在自己的 self 层与 public 层；owner/admin 仅按规则允许代删。
- `rules/` 仅 owner/admin 可写（沿用现有规则）。
- 回收站路径单独校验，禁止指向 spaces/backups/state。
- DB 缓存不得绕过权限过滤（先鉴权再查/再返回）。

## 11. 分阶段落地

### Phase 0：收口（不改行为）

- 新增 `vfs.py`，把现有 `memory_store` + `storage` + `access` 调用收口。
- 路由不再直接拼路径/扫目录。
- 输出 VFS 节点模型（Node/NodeContent）。

### Phase 1：DB 索引双写

- `runtime.db` 加 `vfs_nodes`（届时新增 schema 版本）。
- `write/edit/rm/share` 双写文件+DB。
- `read/list/stat/overview` 优先读 DB，miss 回填。

### Phase 2：检索切换

- `search_store` 改为基于 DB 候选集（或 FTS5）+ 向量融合。
- 关键词/标签/类型/层/作者过滤下沉到 SQL。
- 保留文件重建能力。

### Phase 3：memory/* URI 化与 MCP 对齐

- 给现有 `memory/*` 补齐 `uri`/`parent`/目录语义（stat/list/tree/mkdir/mv/reconcile 等按需落在 memory 命名空间）。
- MCP 对齐扩展现有 memory 工具的 `uri` 参数；如需新增工具，优先 `memory_stat/memory_tree` 一类命名，不新开 fs 协议。
- 管理台增加 VFS 浏览器（目录树 + 文件预览 + 索引健康）。

### Phase 4：资源与大文件

- 支持二进制资源节点（content_ref，不入 content_text）。
- 抽取文本/摘要异步入索引。
- 可选对象存储后端（仍保持 VFS 抽象不变）。

## 12. 验收标准

- 写入后：真实文件存在，DB 有对应节点，`read/list/search` 可见。
- 删 DB 重建后：`reconcile` 能恢复索引，读结果与文件一致。
- 人工修改文件后：下次读取能识别 stale 并刷新缓存。
- 权限不回归：self/all、owner/admin 代删、404 防泄露、决策不可删。
- 性能：`list/overview/search` 不再全量扫盘（以 DB 命中为主）。

## 13. 风险与对策

| 风险 | 说明 | 对策 |
| --- | --- | --- |
| 文件/DB 双写不一致 | 进程崩溃或中途异常 | 文件真源 + reconcile + stale 检测 |
| 人工改文件绕过 DB | 用户手工编辑空间目录 | 读时 stale 检测 + 定期 reconcile |
| 大文件撑大 DB | 正文缓存导致 runtime.db 膨胀 | 只缓存文本小文件；大文件存 ref/hash |
| 路径穿越/越权 | 错误拼接路径 | 统一 normalize + realpath + access |
| 搜索语义变化 | 从扫盘切到 DB 索引 | 保留重建与回归测试（关键词/向量/权限） |

## 14. 与 OpenViking 的对照结论

可借鉴：

- 虚拟 URI/命名空间作为稳定对外契约。
- 内容真源与索引分离。
- VFS 服务层统一处理权限、锁/并发、副作用。

sg-mem 不照搬：

- 不引入 OpenViking 那套重型 AGFS/队列/多后端向量系统作为前置条件。
- 保持本地文件 + sqlite 的轻量实现，优先服务当前单机场景。
- 先把“文件真源 + DB 双写缓存 + 可重建”做扎实，再考虑更重的索引后端。
