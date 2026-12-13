# OpenViking 虚拟文件系统（VFS）梳理

> 梳理对象：`/data/ai/dsh/OpenViking`（本地源码，2026-12-13 读取）
>
> 重点源码：`openviking/service/fs_service.py`、`openviking/server/routers/filesystem.py`、
> `openviking/pyagfs/async_client.py`、`openviking/pyagfs/protocols.py`、
> `openviking/core/namespace.py`、`openviking/storage/*`
>
> 重点文档：`docs/en/concepts/01-architecture.md`、`04-viking-uri.md`、`05-storage.md`

## 1. 一句话定位

OpenViking 把 Memory / Resource / Skill 统一成**目录 + 文件**语义，给 Agent 暴露一套
虚拟文件系统（VFS）。用户/Agent 看到的是 `viking://` URI 空间；实际内容落在 AGFS（RAGFS）
真实存储里，检索索引落在 Vector Index 里。

它不是“把本地磁盘原样挂出来”，而是：**面向 Agent 的虚拟命名空间 + 真实内容存储 + 语义索引**。

## 2. 对外抽象：`viking://` URI

URI 规范（`core/namespace.py` / `core/uri_validation.py` / 文档 04）：

```text
viking://{scope}/{path}
```

- `scope`（公开）：`resources`、`user`、`agent`，以及根 `viking://`。
- 内部 scope：`temp`、`queue`、`upload`（公共 API 不接受）。
- `~` 别名：`viking://~` 在服务端按请求身份展开为 `viking://user/{user_id}`；
  响应/持久化始终回显展开后的规范 URI，不保存 `~`。
- 会话数据位于：`viking://user/{user_id}/sessions/{session_id}/...`。

典型布局（文档）：

```text
viking://
├── resources/{project}/...                 # 账户共享资源（可 ACL）
├── user/{user_id}/memories/                 # 用户记忆
├── user/{user_id}/resources/                # 用户私有资源
├── user/{user_id}/skills/                   # 用户技能
├── user/{user_id}/peers/{peer_id}/...       # peer 相关记忆/资源
├── user/{user_id}/sessions/{session_id}/... # 会话归档
└── agent/skills/...                         # 账户共享 agent 能力/配置
```

关键语义：

- URI 是统一寻址键（也是向量记录关联键）。
- 文件有稳定 `id`：`md5(f"{account_id}:{uri}")`（level 2 文件记录），`stat()` 可返回。
- 目录不暴露单一 `id`（目录可能对应 L0/L1 多条语义记录）。
- 路径变量可在服务端渲染（如 `{calendar:today}`）。

## 3. 服务入口：FSService + HTTP Router

### 3.1 HTTP 层（`server/routers/filesystem.py`）

`/api/v1/fs` 暴露：

| 接口 | 作用 |
| --- | --- |
| `GET /ls` | 列目录（分页/排序/递归/hidden/tags/extra_fields） |
| `GET /tree` | 树形列举（level_limit/directories_only） |
| `GET /stat` | 元信息（支持 URI 或 32 位 vector record id） |
| `GET /attrs` | 逻辑扩展属性 |
| `POST /attrs/set_tags` | 给文件/目录打 k=v 标签 |
| `POST /mkdir` | 建目录（可带 description/acl） |
| `DELETE` (`rm`) | 删除（recursive/wait，返回语义刷新状态） |
| `POST /mv` | 移动/重命名（代码中后续还有 copy/write/read/grep/glob 等能力） |

Router 职责：解析路径变量、校验 URI、注入 `RequestContext`、把 AGFS/领域异常映射成 HTTP 错误、
附加 TTL 等响应字段。它不直接操作底层存储。

### 3.2 业务层（`service/fs_service.py`）

`FSService` 是 VFS 的核心编排层，依赖：

- `VikingFS`：URI 级文件操作与 URI↔AGFS 路径映射。
- `VikingDBManager`：向量索引读写/过滤。
- `PrivacyConfigService` / `PrivacySanitizer`：读取时按隐私配置恢复内容。
- `WatchManager`：监控任务占用判断。
- `ResourceMemoryLinkService` / `CompileLifecycle`：资源-记忆链接、Compile 输出版本。

它不只是“文件 CRUD”，还负责：

- URI/record-id 解析（`_resolve_uri` 支持 32 位 hex 向量记录 id）。
- 访问控制与 scope 规则（`RequestContext`、ACL、namespace policy）。
- 路径锁/并发控制（PathLock、Watch scope 持锁等待、busy 冲突）。
- 目录/文件语义副作用（semantic queue、abstract/overview 刷新、索引可见性等待）。
- 隐私内容恢复（session/skill/memory 场景下的可见内容过滤）。
- tags/搜索字段附着与过滤。

## 4. 底层模型：VikingFS + AGFS + Vector Index

### 4.1 VikingFS（URI 抽象层）

`VikingFS`（`storage/viking_fs.py`，架构文档 05）负责把 URI 操作映射到底层：

```text
viking://resources/docs/auth  -> /local/{account_id}/resources/docs/auth
viking://~/memories           -> /local/{account_id}/user/{user_id}/memories
```

核心 API（文档）：`read/write/mkdir/rm/mv/abstract/overview/find` 等。
实际服务层还围绕它实现 `ls/tree/stat/grep/glob`。

### 4.2 AGFS / RAGFS（内容真实落盘）

AGFS 是实际内容存储后端（Rust RAGFS 绑定，通过 `pyagfs` 适配为 async 客户端）：

- `AsyncAGFSClient` 把阻塞 binding 方法 offload 到线程；PathLock/leader/revision 等原生 async。
- 自动注入 `fs_ctx`（从 `/local/{account_id}/...` 推导 account），用于隔离与加密域。
- 写/删默认自动 PathLock；可显式关闭（调用方自担冲突风险）。
- 支持 `mv/copy` 的同加密账户约束（跨账户拒绝）。
- 后端类型：`localfs` / `s3fs` / `memory`；支持主备多写（primary + backups）。

AGFS 保存的是“真实内容”：

```text
viking://resources/docs/auth/
├── .abstract.md          # L0 摘要
├── .overview.md          # L1 概览
└── *.md / 多媒体文件      # L2 细节
```

### 4.3 Vector Index（检索索引）

向量索引存检索所需数据：URI、向量、元数据、摘要/检索文本等（不是内容唯一真源）。

Context collection 典型字段（文档）：`id, uri, parent_uri, context_type, is_leaf,
vector, sparse_vector, abstract, name, description, created_at, active_count ...`

后端：`local` / `http` / `volcengine`（以及其他适配器）。索引可与 AGFS 分开配置。

## 5. 双层存储与一致性

OpenViking 的核心设计是**内容与索引分离**：

| 层 | 真正存什么 | 作用 |
| --- | --- | --- |
| AGFS/RAGFS | L0/L1/L2 文件内容、目录结构、多媒体 | 内容真源、文件 API 读取 |
| Vector Index | URI/向量/元数据/检索文本 | 语义检索、过滤、快速定位 |

读写特征：

- 文件 API 直接读 AGFS。
- 检索可直接返回索引中的文本（避免每次回读源文件）。
- 写入后会产生语义处理（L0/L1 生成、向量入库）异步链路；`rm`/`mv` 会同步向量删除/URI 更新。
- 一致性是“协调后最终一致”而非单事务强一致：失败可能留下部分变更（文档明确提示）。

## 6. 关键 VFS 行为

### 6.1 写入链路（资源/内容）

```text
输入 -> Parser/TreeBuilder -> 落 AGFS -> SemanticQueue -> 生成 L0/L1 -> Vector Index
```

要点：

- 内容先进入 AGFS（文件真实存在）。
- 语义摘要/向量索引异步补齐。
- 写路径带 PathLock，避免并发冲突。

### 6.2 读取链路

```text
URI -> VikingFS/AGFS 读内容
URI/Query -> Vector Index 检索 -> 返回候选/索引文本 -> 必要时回读 AGFS
```

### 6.3 删除/移动

- `rm`：删 AGFS 对象；同步删向量记录（按 URI 前缀等）；可等待语义刷新。
- `mv`：移动 AGFS 对象；同步更新向量 URI/parent_uri；Compile 相关目标可能随之迁移。

### 6.4 检索与列举

- `ls/tree` 支持分页、排序、hidden、tags 过滤、附带 abstract/overview。
- `find/grep/glob` 结合文件系统与索引能力。
- `stat` 可按 URI 或 vector record id 查询。

## 7. 权限与隔离

- `RequestContext`（account/user/role）贯穿 router/service/fs。
- `~` 只能按当前认证身份展开；匿名/无身份上下文不能猜用户。
- `resources` 可做 ACL 共享；`user/{uid}` 私有；`agent` 为账户共享能力目录。
- managed MCP tools 目录禁止通过普通 fs mkdir/rm 操作。
- 内部 scope（temp/queue/upload）不对公共 URI 开放。

## 8. 对 sg-mem 的启发（与现状差异）

| 维度 | OpenViking | sg-mem 当前 |
| --- | --- | --- |
| 命名空间 | `viking://` 虚拟 URI，scope 丰富 | 空间内相对路径（`user/<uid>/...`、`public/...`） |
| 内容真源 | AGFS/RAGFS 真实文件 | 空间目录真实 Markdown 文件 |
| 索引 | 独立 Vector Index（向量+元数据+检索文本） | 无内容 DB 表；扫描文件打分，向量缓存在 `.state/vectors.json` |
| 读性能 | 可直接用索引文本/元数据 | list/search 常需扫盘+解析 frontmatter |
| 写副作用 | PathLock + 语义队列 + 向量同步 | 文件锁 + 原子写 + MEMORY.md 重建 |
| 权限 | account/user/role/ACL/namespace policy | space 成员角色 + memory_access + 层规则 |
| 一致性 | 文件与索引协调，允许异步/部分失败场景 | 文件即真源，向量缓存可降级重算 |

可直接借鉴到 sg-mem 的点：

1. **虚拟路径规范稳定**：对外 URI/路径不等于物理磁盘布局细节。
2. **文件真源 + 索引加速**：真实文件保留可读可备份；DB/索引负责快读与检索。
3. **统一 VFS 服务层**：把路径解析、权限、双写、缓存失效、审计收口。
4. **显式一致性策略**：双写失败可检测、可重建（reconcile）。
