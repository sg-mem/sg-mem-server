# sg-mem vs OpenViking Server 对比梳理

- 梳理时间：2026-12-12
- **本项目**：sg-mem（`sg-mem-server` v0.3.0，提交 `f8a7456`；配套 `dsh-sg-mem-client`、`sg-mem-cli`）
- **对比对象**：OpenViking **服务端**（`/data/ai/dsh/OpenViking`，提交 `ed88d1e8`；FastAPI Server + RAGFS/索引引擎，不含 web-studio 前端的实现细节）
- 口径：不按功能清单逐条打勾，而是按「同一块能力在各自系统里怎么实现、为什么这么选」对齐。

## 0. 结论（先看 5 条）

1. **不是替代关系**：sg-mem 是「陪伴 DSH 的本地记忆后端」；OpenViking 是「面向多 Agent / 多租户的上下文数据库平台」。前者是工具，后者是基础设施。
2. **概念同源、实现取子集**：sg-mem 的目录分类（preferences/entities/events/experiences、resources、decisions）、`account/user/API key` 分层，设计文档里明确参考 OpenViking。可把它理解为 OpenViking 上下文模型的「最小可读子集」：**只有 memory + resource + decision，没有 skill / L0-L1 / 多租户 / 索引**。
3. **差距的本质是四个工程选择**：全量扫描 vs 向量索引 + 意图分析 + rerank；原文即数据 vs 分层摘要（L0/L1/L2）；单写者 + 原子替换 vs 路径锁 + 事务 + 索引一致性修复；同步 REST vs 解析/语义/任务队列的异步流水线。
4. **sg-mem 的不可替代点**：轻量依赖、人可读可改、离线可用、秒级部署、DSH 原生（决策会话 + 每轮捕获）、MIT 许可。这些恰是 OpenViking 为平台化主动牺牲的部分。
5. **演进建议（2026-12-12 修订）**：先做 M0 工程底座——用 FastAPI + Uvicorn + MCP 官方 SDK 替换手写路由层，借鉴 OpenViking 的分层边界、统一错误模型与 `RequestContext`；仍不做双层存储 / 多后端 / account 级多租户，语义能力保持「可选、可降级」。

## 1. 体量对比（先建立量级感）

| 指标 | sg-mem | OpenViking Server |
|---|---|---|
| 服务端代码 | 3,645 行 Python（`server/*.py`）+ 806 行单文件管理台 | Python ≈ 255,536 行；C++ 索引/存储引擎 ≈ 14,533 行；Rust crates ≈ 137,377 行 |
| 第三方依赖 | 当前 **0**（Python 标准库；前端仅本地 Bootstrap）；M0 计划 5 个轻量包：`fastapi` / `uvicorn[standard]` / `pydantic-settings` / `httpx` / `mcp` | 61 个基础依赖 + 20 个可选组（bot 组 33 个、test 13 个） |
| 测试 | 6 个文件 / 953 行 unittest + 5 个客户端探针脚本 | 915 个测试文件 + benchmark（LoCoMo / tau2-bench）+ eval |
| HTTP 端点 | 26 个 JSON 端点（含 5 条 setup 兼容路由）+ 4 个页面路由 | ≈ 204 个路由装饰器，27 个 router 模块（另有 WebDAV 的 `api_route`） |
| MCP 工具 | 7 个（`memory_*`） | 30 个（fs/find/search/remember/write/edit/add_resource/add_skill/watches/ACL/privacy…） |
| 运行时 | 单进程 `ThreadingHTTPServer` | FastAPI + uvicorn（可多 worker），后台任务/调度/队列 |
| 默认端口 | 31799 | 1933 |
| 版本 / 许可 | v0.3.0 / MIT | 0.3.x / AGPL-3.0 |

> 代码量差约 100 倍、接口数差约 10 倍。这不是完成度问题，而是「平台 vs 工具」的定位差；用同一把尺子比功能数量没有意义。

## 2. 定位

| 维度 | sg-mem | OpenViking Server |
|---|---|---|
| 解决的核心问题 | agent 跨会话「记住你」：偏好、实体、事件、经验、决策 | 把所有上下文（知识/记忆/技能）变成可检索、可治理的资产 |
| 目标用户 | 单个开发者 / 小团队 / 一台机器 | 多团队、多租户、多 Agent 接入的产品与平台 |
| 成功标准 | 写入可读、召回够用、随时能改 | 召回准确率、token 成本、租户隔离与可运维性（官方基准：LoCoMo 80–83%，输入 token 降 34–91%） |
| 数据形态 | 目录里的 Markdown（可直接 grep/git/手改） | `viking://` 虚拟文件系统 + 向量索引（内容与索引分离） |
| 失败模式 | 检索不准 → 人工翻文件 | 索引/存储/模型服务故障 → 影响所有租户 |
| 部署成本 | `python3 server/memory_server.py`，秒级；systemd / Docker | uv 安装、需 embedding + VLM 模型、FastAPI 服务、可接 MySQL/Redis/S3 |
| 数据主权 | 数据就是你的目录 | 数据在服务端，内容与索引都要备份 |

## 3. 架构分层

**sg-mem**（三层，全同步）：

```text
DSH 插件(9 工具) / sg-mem-cli(stdio MCP) / 其他 agent(MCP-HTTP)
                    │ REST / JSON-RPC
        ThreadingHTTPServer（memory_server.py：路由/鉴权/配置/重启）
          ├─ memory_store    Markdown + front-matter + MEMORY.md 重建
          ├─ search_store    关键词打分（+可选向量融合，失败降级）
          ├─ capture/distill 每轮捕获 JSONL；LLM 抽记忆（可选）
          ├─ agent           memory_reflect / decision_solve（LLM 可选）
          ├─ users           原生多租户目录 + 双凭证 SHA-256
          └─ webui           服务端渲染单页 /admin
                    │
             <data>/ 目录（人可读、可拷走）
```

**OpenViking**（多层，异步流水线）：

```text
CLI / SDK(Go/Py/TS) / Web Studio / MCP 客户端
                    │ HTTP（204 路由，API Key / OIDC / LDAP / trusted）
        FastAPI Server（routers + 中间件：request-id/timing/profile/body-dump）
                    │
        Service 层（FSService/SearchService/SessionService/ResourceService/
                    PackService/Compile/Task/Observer…）
          ├─ Retrieve  意图分析（LLM）→ 分层检索 → rerank
          ├─ Session   归档 / 记忆提取（MemoryType Schema）/ 保留策略 / 自动提交
          ├─ Ingest    解析（PDF/office/代码/VLM）→ TreeBuilder → 语义队列（L0/L1）
          └─ 治理      ACL / 隐私 / 加密 / 指标 / 用量审计 / 任务与 watch
                    │
        VikingFS ── RAGFS（Rust；localfs/s3fs）+ 向量库/标量位图索引（C++）
```

**模块映射**（同一块能力的两侧实现）：

| 能力 | sg-mem | OpenViking |
|---|---|---|
| 存储 | `memory_store.py`（Markdown 目录） | VikingFS + RAGFS（内容）+ 向量库（索引） |
| 检索 | `search_store.py`（扫描打分） | `retrieve/`（IntentAnalyzer + HierarchicalRetriever + rerank） |
| 写入入口 | `memory_write` → 直接落盘 | `add_resource`（解析/入队）与 `write`（FS 语义）两条 |
| 记忆形成 | `distill.py`（LLM 抽 1..N 条） | `session/memory/`（ExtractLoop + MemoryUpdater + patch 合并） |
| 会话 | 无会话对象；`capture.py` 落每轮 JSONL | `session/`（归档、checkpoint、保留、自动提交、working memory） |
| 权限 | `users.py`（用户目录 + token hash） | account/user/peer + API Key + ACL + 隐私策略 |
| 管理台 | `webui.py`（单页 6 区） | web-studio（独立 React 产品） |
| 外部接入 | `mcp_http.py`（7 工具） | `mcp_endpoint.py`（30 工具）+ 3 语言 SDK |
| 可观测 | `/health` + 日志 | `/metrics`（Prometheus/OTel）+ usage audit + request logs + tasks |

## 4. 数据模型

| 维度 | sg-mem | OpenViking |
|---|---|---|
| 顶层抽象 | 记忆条目（Markdown 文件） | 上下文对象：RESOURCE / MEMORY / SKILL，统一在 `viking://` |
| 标识 | 库内相对路径 URI（`memories/preferences/x.md`） | `viking://{account}/...`、`viking://~`（用户空间）、`peers/` |
| 类型 | preference / entity / event / experience / note / resource / decision（type→目录固定映射） | ContextType + MemoryType Schema（preferences/entities/events/experiences…，字段模板化） |
| 元数据 | front-matter：id/type/title/tags/created/updated/source/confidence/links | 服务端字段 + 可检索文本 + 摘要 + ACL + 版本（URI 写保护） |
| 层级 | 无：读到正文即全文 | **L0 摘要 / L1 概览 / L2 全文**，目录带 `.abstract.md`、`.overview.md` |
| 关系 | `links` 字段 + 决策关联 | 目录树、URI 引用、graph_view、资源-记忆关联服务 |
| 删除语义 | `forget`（决策记录拒删） | 删除同步删向量；快照/回收/恢复策略 |
| 迁移 | 拷目录 | ovpack 导入导出、备份恢复、快照 |

**同构之处**：sg-mem 的四类记忆目录与 OpenViking 的 `memories/{preferences,entities,events,experiences}` 一一对应（`account_templates.py` 里也是这几个类型）；两者都坚持「记忆是 Markdown，人能看能改」。
**关键缺失**：sg-mem 没有目录摘要层，检索结果只能回读全文；也没有 skill 这一上下文类型。

## 5. 存储与索引

| 维度 | sg-mem | OpenViking |
|---|---|---|
| 内容存储 | 本地目录 Markdown | RAGFS（Rust 重写；localfs / s3fs / memory） |
| 索引 | **无倒排索引、无 ANN**；`vectors.json` 只是向量缓存 | 向量库（URI/向量/元数据/摘要文本）+ 标量位图索引（C++ 引擎，含量化/暴力/稀疏检索） |
| 索引后端 | — | vikingdb / cuvs / pgvector / opengauss / custom |
| 账号/会话存储 | `users.json` 文件 | 文件 / MySQL / Postgres / Redis+MySQL 可选 |
| 写入一致性 | 单进程 `RLock` 串行 + 临时文件 `os.replace` | 路径锁、写事务、写计划执行、索引一致性校验、重索引执行器、崩溃恢复 |
| 并发模型 | 单写者、多读；**明确不支持多实例** | 并发多写；主备存储（primary + 异步 backup） |
| 规模假设 | 几百~几千条，全量扫描毫秒级 | 多租户、大库、需增量索引与分页/过滤 |
| 备份 | 拷目录 | ovpack / snapshot / 多后端备份 |

> sg-mem 的取舍写在 `memory_store.py` 顶部注释里：「只有本进程写库，写操作串行」。这是有意的简化，不是遗漏；它换来的是没有锁文件、没有崩溃恢复、没有索引漂移。

## 6. 检索链路

| 维度 | sg-mem | OpenViking |
|---|---|---|
| 入口 | `memory_search`（REST `/api/memory/search`） | `find`（单查询）/ `search`（带会话上下文） |
| 查询处理 | 英文按词、中文按二元组 + ≤8 字整段 | 意图分析（LLM）→ 0..N 个 TypedQuery（类型/意图/优先级） |
| 召回 | 全量扫描 + 关键词加权（标题 ×6、标签 ×4、uri ×2、正文 ×1；整句命中标题 +8/正文 +3；时间衰减 ≤1.5） | 每条查询在权限范围内做向量检索（可限定 `target_uri` 子树） |
| 精排 | 无；仅 `0.6*关键词归一 + 0.4*向量` 线性融合 | 可选统一 rerank（精排模型） |
| 结果 | uri/type/title/tags/score/keywordScore/vectorScore/snippet | 命中 URI + 摘要/概览 + 相关度，支持按需读 L2、媒体内联 |
| 权限过滤 | 用户目录天然隔离 | 检索时按 ACL 过滤（资源可跨用户共享） |
| 降级 | 向量失败 → 纯关键词 + `note`（不报错） | 模型不可用时检索能力受限（部署即依赖 embedding） |
| 质量手段 | LLM 侧补语义：`memory_recall` / `agent.memory_reflect` | 服务端内置：意图改写、分层摘要、rerank、检索统计 |

**评价**：sg-mem 做到「找得到」，OpenViking 做到「排得准」。sg-mem 把语义理解推给调用方（DSH 会话/agent），因此服务端可以零模型运行；OpenViking 把语义放在服务端，代价是必须配模型。

## 7. 写入、提取与会话

| 环节 | sg-mem | OpenViking |
|---|---|---|
| 直接写入 | `memory_write`（结构化字段）同步落盘，立即重建 `MEMORY.md` | `write`/`edit`（FS 语义）；`remember`（消息→记忆） |
| 资源导入 | 仅文本 `note/resource` | `add_resource`：PDF/Office/HTML/代码（tree-sitter）/图片（VLM），解析→建树→语义队列 |
| 异步 | 无任务队列；distill 同步执行（可配置超时） | 语义生成、索引、记忆提取均为后台任务，有任务状态与分页 |
| 会话 | 无会话对象；插件在 `turn/end` 上报，落 `captures/YYYY-MM-DD.jsonl`（脱敏） | 完整 Session：消息、归档边界、commit、checkpoint、保留策略、自动提交、working memory |
| 记忆形成 | `/api/distill`：LLM 从原文抽 1..N 条候选 → 写库（可自动，失败不影响捕获） | commit 时 ExtractLoop 按 MemoryType Schema 抽取 → LLM 合并去重 → patch 回写 |
| 增量同步 | 无 | watches：飞书/Git 源、cursor、poller、replay |
| 上下文压缩 | 无 | 会话压缩（CompressorV3）、工具结果外置、token 估算 |
| 决策记录 | **独有**：`decisions/` + `dsh_decision_ask/answer`（真 DSH 会话先查记忆再决策，结论落盘） | 无对应概念（VikingBot 是通用 agent，不产出决策档案） |

> 这是两侧差异最大的一段：OpenViking 把「会话 → 归档 → 记忆」做成产品闭环；sg-mem 只做「捕获原文 + 可选蒸馏」，把「怎么想」留给 DSH 会话。决策记录是 sg-mem 的差异化能力，不是 OpenViking 的子集。

## 8. 身份、权限与隔离

| 维度 | sg-mem | OpenViking |
|---|---|---|
| 身份层级 | 原生多租户（admin / user），无模式开关 | account / user / peer 三层；ROOT / ADMIN / USER |
| 认证 | client API 全部要求 `Authorization: Bearer <用户 API token>`，缺令牌 401 | root key / user key、trusted header、OIDC、LDAP 插件 |
| 密钥存储 | 登录密码与 API token 分别存 SHA-256，创建/轮换一次性返回 | API Key 管理（hash/轮换/吊销），账号存储可落 MySQL/Redis |
| 资源授权 | 无 ACL；用户目录级隔离 | URI ACL：直授 / 继承 / 有效权限，目录与文件粒度 |
| 隐私 | 捕获时脱敏（`redact.py`） | 隐私版本管理、扫描/恢复/规则、Skill/Session 隐私配置 |
| 审计 | 决策记录可追溯；无访问审计 | usage audit、请求日志、任务历史、指标维度 |

## 9. 一致性与并发

- **sg-mem**：单进程单写入者（`_LOCK` + `os.replace`），`MEMORY.md` 是生成物、可重建；多实例部署会互相覆盖，没有文件锁/租约。检索是只读扫描，不加锁。
- **OpenViking**：有独立的事务文档（636 行）与实现（`storage/transaction/`、`pathlock_*`、`index_consistency`、`reindex_executor`）：路径锁、写计划、补丁应用、索引一致性修复、崩溃后重索引；支持主备多写。
- 结论：个人规模下 sg-mem 的模型更简单可靠；一旦要多实例/多租户，就必须引入 OpenViking 那一层复杂度。

## 10. 可观测、运维与部署

| 维度 | sg-mem | OpenViking |
|---|---|---|
| 健康检查 | `/health`：版本、条目统计、embedding/agent 状态 | `/health` + `/metrics`（Prometheus/OTel）+ stats/observer/debug 路由 |
| 日志 | 服务日志（stdout）+ 捕获 JSONL | 请求日志、usage audit、trace 关联、body dump（可配） |
| 任务视图 | 无 | tasks / watches / schedules / snapshot / compile 均有状态 |
| 部署 | 单文件 + systemd / Docker（python:3.12-slim）+ GHCR CI | uv / Docker Compose / Caddy；依赖模型服务与可选 MySQL/Redis/S3 |
| 自愈 | `Restart=on-failure`；开发期代码变更自动重启 | 任务重试、队列、重索引、崩溃恢复 |
| 配置 | 命令行 > 环境变量 > `service.json`；后台可视化 | `ov.conf` + 账号级覆盖 + 后台管理 API |

## 11. 接入面与生态

| 接入方式 | sg-mem | OpenViking |
|---|---|---|
| REST | 26 个 JSON 端点（记忆 8 + 决策 4 + 捕获/蒸馏 2 + 管理/引导 4 + 用户/健康/MCP 3 + setup 5） | ≈204 个端点，27 组 router（fs/search/sessions/resources/skills/tasks/watches/ACL/pack/compile/metrics…） |
| MCP | `POST /mcp`，7 个 `memory_*` 工具（HTTP JSON-RPC） | `POST /mcp`，30 个工具（fs 浏览/检索/写入/资源与技能安装/watch/ACL/隐私/工具发现） |
| SDK | 无（HTTP 简单到不需要） | Go / Python / TypeScript |
| CLI | `sg-mem`（Node，零依赖，stdio MCP） | `openviking` CLI + `openviking-server` |
| 前端 | `/admin` 单页（服务端渲染，零构建） | Web Studio（React SPA，独立产品） |
| 宿主集成 | DSH 插件：7 记忆工具 + 2 决策工具 + 自动捕获 + 设置页 | Agent 插件 / VikingBot 网关 / WebDAV / OAuth |
| 扩展机制 | 无插件体系（改代码） | 解析器注册表、MCP 工具目录、网关协议适配、规则引擎 |

## 12. 质量保证

- sg-mem：953 行单测覆盖存储/编辑/删除/检索降级/决策/HTTP 鉴权/用户/MCP；客户端 5 个探针（core/apply/client/session/proxy）。**无基准、无性能测试、无混沌测试**。
- OpenViking：915 个测试文件、CI、LoCoMo/tau2 基准、RAG eval（ragas）、可复现脚本。质量体系与其平台定位匹配，但也带来重依赖与版本锁定（如 tree-sitter 全家桶精确 pin）。

## 13. 许可差异（工程上很实际）

- sg-mem：**MIT**，可自由嵌入闭源产品。
- OpenViking：**AGPL-3.0**，作为网络服务对外提供时需开源修改；内部自用无影响，商业二次分发需评估。

## 14. sg-mem 应保留的差异化优势

1. **轻量依赖**：群晖/NAS/容器里装 5 个纯 Python 包即可跑，不装 torch、不连数据库；数据层仍只用标准库。
2. **数据即文件**：可 grep、可 git、可手改、可整目录拷走；出问题能人肉修。
3. **模型可选、可降级**：没有 embedding/LLM 依然可用（关键词检索 + 捕获原文），成本为零。
4. **DSH 原生语义**：每轮自动捕获、决策会话（真会话先查记忆再给结论、结论落盘）——OpenViking 没有决策档案。
5. **体量可读完**：3.6k 行服务端，一个人能理解、能改、能审计。
6. **MIT**。

## 15. 结构性差距（短期不建议追）

| 差距 | 为什么不该照搬 |
|---|---|
| 意图分析 / rerank / 分层摘要 | 需要 embedding + 额外 LLM 调用，与「离线可用、无外部服务」直接冲突；个人库规模收益有限 |
| 多模态解析（PDF/Office/图片/代码） | 依赖重（pdfplumber、tree-sitter、VLM），维护成本高 |
| account 级多租户 + ACL | 单机个人场景收益低，复杂度却实打实 |
| 事务 / 多写 / 主备存储 | 单写者模型在个人规模更简单可靠；引入后要配套崩溃恢复与索引修复 |
| 平台生态（Web Studio / Bot / 3 SDK） | 超出个人项目可维护范围 |

## 16. 可借鉴清单（按性价比排序）

**P0（低成本，直接做）**
1. **记忆浏览器**：`list/read/edit` 接口已具备，补前端列表 → 详情 → 编辑 → 删除确认（对应《后台功能规划》4.3）。
2. **检索可解释**：`keywordScore/vectorScore/snippet` 已在返回里，管理台展示即可；再加「命中字段」说明。
3. **最小访问日志**：JSONL 记录 method/path/耗时/状态/用户；后台「最近活动」直接读它。
4. **`/health` 增补**：最近写入时间、capture/distill 最近一次结果、向量缓存条目数与命中率。

**P1（中等成本，对齐 OpenViking 的「可导航」体验）**
5. **路径范围检索**：`search` 增加 `path_prefix`（如 `resources/`），对应 OpenViking 的 `target_uri` 子树检索；实现只需在 `scan_entries` 后加过滤。
6. **轻量摘要层**：给 `resources/` 下每个工作产出生成一行 `abstract`（可存 front-matter 或同名 `.abstract.md`），检索结果先给摘要、点开再读全文。这是 L0 的最小版本，不需要 L1/L2 全套。
7. **捕获 → 蒸馏闭环**：捕获列表、时间范围手动蒸馏、diff 展示新增/更新/跳过（对应规划 4.5）。
8. **导出/备份**：整库 zip 或 `ovpack-lite`（manifest + 文件），先文档化再工具化。

**P2（高成本，谨慎评估）**
9. **向量缓存增量更新**：当前 `vectors.json` 按全库校验，条目上千后每次检索都要 hash 全扫；先做「按 mtime/uri 增量」，再考虑 ANN 索引。
10. **组/共享库**：如果真出现多人共享需求，做「组 + 共享目录」，而不是 account 级多租户。

**明确不做**：L0/L1/L2 + 双层存储、MySQL/Redis 账号存储、OIDC/LDAP、意图分析前置、Compile/VikingBot。这些属于 OpenViking 的定位，不属于 sg-mem。

## 16.1 工程底座借鉴（M0 决策补充，2026-12-12）

结论：OpenViking 值得移植的是**工程结构**，不是平台能力。M0 只取下列左列，右列明确不追。

| OpenViking 实现（可借鉴） | 代码位置 | sg-mem M0 落地 | 不照搬 |
|---|---|---|---|
| `create_app()` 工厂 + lifespan + 分组 router | `openviking/server/app.py:304-321,681-709`；`openviking/server/routers/__init__.py:5-32` | `server/app.py` + `server/routers/client/` 与 `routers/admin/`；client `/api/v1/*`、admin `/admin/api/*`；不做旧路径兼容 | 27 组 router / 204 端点 |
| 统一 `Response(status/result/error)` + `ErrorInfo` + 错误码→HTTP 映射 + 统一异常处理器 | `openviking/server/models.py:10-72`；`app.py:560-656` | `server/errors.py`；保留 `ok/error/message` 字段兼容 | status/error 信封直接替换（会破坏现有客户端） |
| `RequestContext` 贯穿 router → service → storage | `openviking/server/identity.py:294-333` | `RequestContext(kind/user_id/role/data_dir)` 替代 `context["dir"]` 层层传参 | account/user/peer 三层 + ACL + 隐私策略 |
| Pydantic 配置模型 + 四级配置路径 + `$VAR` 展开 | `openviking/server/config.py:390-441`；`openviking_cli/utils/config/config_loader.py:71-112` | `pydantic-settings` 承载校验与 env 覆盖，保留 CLI > env > JSON + legacy 路径 | 主服务配置不用 pydantic-settings（OpenViking 自身也是 `BaseModel` + 自定义加载器） |
| MCP 官方 SDK + `/mcp` ASGI scoped route | `pyproject.toml:87` (`mcp>=1.27,<2`)；`app.py:874-881` | `FastMCP` 注册 9 工具 + `streamable_http_app()`；旧 JSON-RPC 客户端兼容 | 30 工具 / Gateway 代理 |
| `X-Request-ID` + `X-Process-Time` + 结构化访问日志 | `openviking/server/request_id.py:18-98`；`timing_middleware.py:15-41` | M0 埋 middleware 骨架，M2 落 `.state/requests.jsonl` | OTel / Prometheus / 用量审计全量接入 |
| MemoryType YAML 模板 + 注册表 | `openviking/system_assets/memory/memory_templates/builtin/*.yaml`；`session/memory/memory_type_registry.py:34-97` | 后置：把类型/目录/merge 策略抽成 schema 文件 | commit 时 Schema 化抽取 + patch 合并闭环 |
| L0 `.abstract.md` / L1 `.overview.md` / L2 正文 | `README.md:89-107`；`docs/en/concepts/01-architecture.md:63-70` | 后置：P1 只做一行 abstract + 路径范围检索 | 双层存储（RAGFS + 向量库）与自动摘要队列 |

实施顺序、验收与约束见 [`后端架构更新规划`](后端架构更新规划.md)、[`sg-mem-六大方向`](</data/ai/sg-mem/AiWork/sg-mem-六大方向-对齐OpenViking-落地规划.md>) §0.1 / §8，以及 [`后台功能规划`](后台功能规划.md) §4.12。

## 17. 一页速查

| 维度 | sg-mem | OpenViking Server |
|---|---|---|
| 定位 | 本地记忆后端（工具） | Agent 上下文数据库（平台） |
| 语言/栈 | 当前 Python 标准库 + 原生 JS；M0 → Python(FastAPI/Uvicorn) + 原生 JS | Python(FastAPI) + C++ 引擎 + Rust RAGFS |
| 依赖 | 当前 0；M0 → 5 个轻量包（数据层仍 0） | 61 + 20 可选组 |
| 存储 | Markdown 目录 | VikingFS/RAGFS + 向量库 |
| 索引 | 无（扫描） | 向量 + 标量位图 |
| 检索 | 关键词（+可选向量），无精排 | 意图分析 + 向量召回 + rerank |
| 摘要层 | 无 | L0/L1/L2 |
| 会话 | 无对象，捕获 JSONL | 归档/提交/checkpoint/保留策略 |
| 记忆提取 | LLM 蒸馏（可选） | commit 时 Schema 化抽取 + 合并去重 |
| 多租户 | 原生按用户目录隔离 + 双凭证 hash | account/user/peer + 角色 |
| 权限 | 目录隔离 | ACL + 隐私策略 |
| 并发 | 单写者 | 路径锁 + 事务 + 多写 |
| 可观测 | /health + 日志 | /metrics + 审计 + 任务 |
| 接入 | REST + 8 MCP + DSH 插件 | REST + 30 MCP + 3 SDK + Web Studio |
| 部署 | 单文件，秒起 | 模型 + 服务 + 可选数据库 |
| 代码量 | 3.6k 行 | ≈40 万行 |
| 许可 | MIT | AGPL-3.0 |
| 独有能力 | 决策记录 / 每轮捕获 / 零模型可用 | 分层上下文 / 技能 / 多租户 / 基准验证 |

## 附录 A：事实出处

- sg-mem
  - [README.md](/data/ai/sg-mem/sg-mem-server/README.md)
  - [docs/design.md](/data/ai/sg-mem/sg-mem-server/docs/design.md)（§1 明确参考 OpenViking 形态；§2.5 参考 account/user/API key）
  - [server/memory_server.py](/data/ai/sg-mem/sg-mem-server/server/memory_server.py)（路由 479 行起；鉴权 174–230 行；`ThreadingHTTPServer` 627 行）
  - [server/memory_store.py](/data/ai/sg-mem/sg-mem-server/server/memory_store.py)（单写者/原子替换：33、100、340 行）
  - [server/search_store.py](/data/ai/sg-mem/sg-mem-server/server/search_store.py)（打分 40–65 行；融合 153–157 行；扫描 96 行）
  - [server/capture.py](/data/ai/sg-mem/sg-mem-server/server/capture.py)、[server/distill.py](/data/ai/sg-mem/sg-mem-server/server/distill.py)、[server/agent.py](/data/ai/sg-mem/sg-mem-server/server/agent.py)
  - [server/users.py](/data/ai/sg-mem/sg-mem-server/server/users.py)（token SHA-256；目录隔离）
  - [server/mcp_http.py](/data/ai/sg-mem/sg-mem-server/server/mcp_http.py)（7 个 memory_* 工具）
  - [server/webui.py](/data/ai/sg-mem/sg-mem-server/server/webui.py)、[docs/agent-bot.md](/data/ai/sg-mem/sg-mem-server/docs/agent-bot.md)
  - 客户端：[README.md](/data/ai/sg-mem/dsh-sg-mem-client/README.md)、[docs/client.md](/data/ai/sg-mem/dsh-sg-mem-client/docs/client.md)
- OpenViking
  - [README.md](/data/ai/dsh/OpenViking/README.md)
  - [docs/zh/concepts/01-architecture.md](/data/ai/dsh/OpenViking/docs/zh/concepts/01-architecture.md)
  - [05-storage.md](/data/ai/dsh/OpenViking/docs/zh/concepts/05-storage.md)、[07-retrieval.md](/data/ai/dsh/OpenViking/docs/zh/concepts/07-retrieval.md)、[08-session.md](/data/ai/dsh/OpenViking/docs/zh/concepts/08-session.md)、[09-transaction.md](/data/ai/dsh/OpenViking/docs/zh/concepts/09-transaction.md)、[11-multi-tenant.md](/data/ai/dsh/OpenViking/docs/zh/concepts/11-multi-tenant.md)、[15-acl.md](/data/ai/dsh/OpenViking/docs/zh/concepts/15-acl.md)
  - [openviking/server/app.py](/data/ai/dsh/OpenViking/openviking/server/app.py)、[routers/](/data/ai/dsh/OpenViking/openviking/server/routers)、[mcp_endpoint.py](/data/ai/dsh/OpenViking/openviking/server/mcp_endpoint.py)
  - [openviking/config/vector.py](/data/ai/dsh/OpenViking/openviking/config/vector.py)、[openviking/storage/](/data/ai/dsh/OpenViking/openviking/storage)、[openviking/retrieve/](/data/ai/dsh/OpenViking/openviking/retrieve)
  - [pyproject.toml](/data/ai/dsh/OpenViking/pyproject.toml)（61 基础依赖；Python ≥3.10）
  - 代码量：`openviking/**/*.py` 255,536 行；`src/**` 14,533 行；`crates/**/*.rs` 137,377 行（本地 `wc -l`）

## 附录 B：口径与局限

1. 代码量按本地 checkout 的 `find | wc -l` 统计，未剔除第三方 vendored 代码与生成代码；仅用于量级对比。
2. OpenViking 的部分能力（意图分析、L0/L1 生成、事务恢复）来自官方文档与模块结构，未逐条运行验证；sg-mem 数据则来自当前可运行代码。
3. 两个项目版本与目标不同（sg-mem v0.3.0 个人项目；OpenViking 0.3.x 字节跳动开源平台），本文的比较目的是**借鉴与取舍**，不是打分排名。
