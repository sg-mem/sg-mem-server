# sg-mem vs dsh-prime-memory 对比梳理

- 梳理时间：2026-12-12
- **本项目**：sg-mem（`sg-mem-server` v0.3.0 @ `f8a7456`；配套 `dsh-sg-mem-client`、`sg-mem-cli`）
- **对比对象**：dsh-prime-memory v0.31.5（`/data/ai/dsh/dsh-prime-memory`；DSH 进程内分层蒸馏记忆插件）
- 口径：按「同一块能力在两种架构里怎么实现」对齐；不按功能清单打分。
- 关联：[sg-mem vs OpenViking Server](</data/ai/sg-mem/sg-mem-server/AiWork/sg-mem-vs-openviking-server.md>)

## 0. 结论（先看 5 条）

1. **两种记忆架构**：dsh-prime-memory 是「**库内检索 + 自动注入 + 分层蒸馏**」的进程内插件；sg-mem 是「**文件即库 + 跨进程服务 + 工具式召回**」的 C/S 服务。前者把记忆做成 DSH 的产品能力，后者把记忆做成可复用的基础设施。
2. **三方定位**：按「耦合度 / 部署重量 / 能力面」排，sg-mem（3.6k 行、轻量依赖、独立进程）< dsh-prime-memory（8.6 万行、SQLite+FTS+向量、进程内）< OpenViking（40 万行、平台化）。三者不是互相替代，而是三种取舍。
3. **最大产品差距是「召回方式」**：dsh-prime-memory 在 `agent/pre-step` **自动注入**记忆（带预算/超时/去重/时效衰减），用户能看见「记忆生效」；sg-mem 依赖模型**主动调工具**，召回率取决于模型自觉。这是 sg-mem 最值得补的一块。
4. **最大结构差异是「事实源」**：dsh-prime-memory 以 JSONL + SQLite 为事实源，Markdown 只是**可双向对账的投射**；sg-mem 直接以 Markdown 为事实源，可读可改但检索靠扫描。两者对「人可读」的取舍相反。
5. **互为镜像的优势**：sg-mem 的独立进程、原生多租户、REST/MCP/CLI 是 dsh-prime-memory 没有的；dsh-prime-memory 的注入、分层、生命周期治理、可观测是 sg-mem 没有的。**不建议谁取代谁**。

## 1. 体量对比

| 指标 | sg-mem | dsh-prime-memory |
|---|---|---|
| 形态 | 独立 Python 服务 + DSH 薄客户端 + Node CLI | DSH 插件（host + client 两个 bundle），进程内运行 |
| 代码量 | 3,645 行 Python + 806 行单页 HTML；客户端/CLI 另计 | 86,030 行 TS/TSX（src + client + bench） |
| 运行时依赖 | **0**（Python 标准库） | 5 个（`sqlite-vec`、`@node-rs/jieba` 原生模块、undici、schemastery、DRSC 采集插件）+ 10 个 DSH peer |
| 测试 | 6 文件 / 953 行 unittest + 5 个客户端探针 | 263 文件 / 50,816 行 vitest + bench harness |
| 存储引擎 | Markdown 文件 + `vectors.json` 缓存 | L1 JSONL 事实源 + SQLite（FTS5 BM25 + `sqlite-vec` 向量）+ Markdown 投射 |
| 检索策略 | 关键词扫描（+可选远程向量，线性 0.6/0.4） | keyword（BM25）/ embedding / hybrid（RRF k=60），三策略可切 |
| 自动注入 | 无（工具调用） | 有（`agent/pre-step` 消息侧 + 系统提示稳定区） |
| 蒸馏 | `/api/distill` 单次抽取（可选 LLM） | L0→L1→L2→L3 全自动分层管线 |
| UI | `/admin` 单页 6 区 + DSH 设置页 | 13 个 Tab 的设置面板 + 记忆库 Explorer（2D/3D 图）+ 输入栏 Pill |
| 接入 | REST + MCP 8 + CLI + DSH 工具 | DSH 工具 5 + 内部 RPC；无 REST/MCP |
| 多租户 | 原生多租户（用户 API token + 用户目录） | 按 workspace/repo/family 分作用域（非租户） |
| 基准 | 无 | DSH-MemBench：对话 95.2%（400/420）、工作流 A/B 对照、检索 recall@5 73.3% |
| 许可 | MIT | MIT |
| 运行要求 | Python 3，任意目录 | Node ≥22.16、DSH 0.1~0.2、配套 DRSC 插件 |

> 量级差约 24 倍代码。dsh-prime-memory 的复杂度主要花在「注入质量、分层蒸馏、生命周期治理、UI 观测」上，而不是基础设施。

## 2. 定位与形态

| 维度 | sg-mem | dsh-prime-memory |
|---|---|---|
| 记忆生命周期 | 服务进程持有，DSH 重启/升级不影响 | 与 DSH 进程同生共死（数据在磁盘，能力在进程内） |
| 数据边界 | 目录即事实，可拷走、可 git、可手改 | JSONL 是事实源，SQLite 是检索库，Markdown 是投射 |
| 跨客户端 | 任何 MCP/HTTP 客户端（DSH/CLI/其他 agent） | 只服务 DSH（插件工具 + 内部 RPC） |
| 多租户 | 原生服务端隔离（users.json + 每用户目录） | 用 workspace/repo/family/room 做**作用域**而非租户 |
| 安装升级 | systemd / Docker / 单文件 | npm 包 + profile 依赖 + 重启 DSH |
| 失败影响 | 服务挂 → 工具报错，DSH 正常 | 插件挂 → 降级 no-op（`degrade-don't-crash`），不影响宿主启动 |
| 体验上限 | 依赖模型主动用工具 | 自动注入 + Pill + Explorer，体验闭环 |

## 3. 架构分层

**sg-mem**：

```text
DSH 插件(9 工具) / CLI(stdio MCP) / 其他 agent(MCP-HTTP)
                    │ REST / JSON-RPC
        ThreadingHTTPServer（路由/鉴权/配置）
          ├─ memory_store  Markdown + MEMORY.md（单写者、原子替换）
          ├─ search_store  关键词扫描（+可选远程向量）
          ├─ capture/distill  每轮捕获 JSONL；LLM 抽记忆（可选）
          ├─ agent          memory_reflect / decision_solve
          └─ webui          /admin 单页
                    │
             <data>/ 目录（人可读）
```

**dsh-prime-memory**：

```text
DSH 会话事件（session/event）
        │
   capture hook（清洗/脱敏/水位）──► 蒸馏 Runner（复用宿主 ctx.llm）
        │                              ├─ L1 抽取 → 去重合并（版本+1）
        │                              ├─ L2 场景整合
        │                              └─ L3 画像蒸馏
        │
   L0 原文：由配套 DRSC 插件（dsh-reference-session-collector）经 HTTP 提供
        │
   L1 事实源：records/*.jsonl（只增） ──► SQLite（l1_records + FTS5 + vec0）
        │                                      │
        │                                      ├─ memory_search / conversation_search
        │                                      └─ recall（agent/pre-step 注入）
        │
   Markdown 投射（.memory.md，可双向对账 + .disable 退场标记）
   UI：client bundle（13 Tab / Explorer / Pill）经内部 RPC 取数
```

**模块映射**：

| 能力 | sg-mem | dsh-prime-memory |
|---|---|---|
| 捕获 | `capture.py`（JSONL，服务端脱敏） | `hooks/capture.ts`（清洗/脱敏/水位；L0 正文交 DRSC） |
| 蒸馏 | `distill.py`（一次 LLM 抽取） | `pipeline/`（runner/l1/l2/l3/dedupe/rebuild/ruminate） |
| 存储 | `memory_store.py`（Markdown） | `store/l1.ts` + `store/sqlite.ts` + `store/memory-md*.ts` |
| 检索 | `search_store.py`（扫描打分） | `store/bm25.ts` + FTS5 + `sqlite-vec` + `search-utils`（RRF/衰减） |
| 召回 | 工具 `memory_search/query` | `hooks/recall.ts`（pre-step 注入）+ `systemPrompt.context` |
| 治理 | `forget`（决策拒删） | `supersede`/`validity`/`retire`/`conflicts`/`snapshot`/`rooms` |
| UI | `webui.py` | `client/src/`（panel/tabs/explorer/pill） |
| 权限 | `users.py`（原生多租户） | DSH `live.memoryMutate` 高权限门控 + 档位（无租户体系） |
| 可观测 | `/health` + 日志 | 成本账本 + trace JSONL + 日志 Tab + 人格泄露审计 |

## 4. 记忆模型

| 维度 | sg-mem | dsh-prime-memory |
|---|---|---|
| 层级 | **扁平**：一条记忆 = 一个 Markdown 条目 | **四层**：L0 原文 → L1 原子记忆 → L2 场景块 → L3 画像 |
| 类型 | 7 类（preference/entity/event/experience/note/resource/decision） | 36 个可赋值类型（宿主 29 + 旧 7）+ external_fact 共 37 个词表项，按 chat/work 两族分区 |
| 关系 | `links` 字段 + 决策关联 | 场景归属、room/hall 分类、图谱边（确定性投影）、取代/冲突 |
| 时间语义 | created/updated | `valid_from/valid_to` 有效期、退场标记、取代链、usage/rating/maturity |
| 可读性 | 人直接读写（事实源） | 人可读投射（导出 + 回灌对账；冲突时挂账不自动合并） |
| 决策 | 一等公民（decisions + 决策会话） | 无决策档案（只有 `important_decision_experience` 类型） |
| 多租户 | 原生每用户一套目录 | 同一库按 workspace/repo/family 过滤 |

**一句话**：sg-mem 的记忆是「笔记」，dsh-prime-memory 的记忆是「经过压缩和版本管理的知识库」。

## 5. 存储与检索

| 维度 | sg-mem | dsh-prime-memory |
|---|---|---|
| 事实源 | Markdown 文件（唯一） | L1 `records/*.jsonl`（只增）+ SQLite |
| 检索索引 | 无（全量扫描 + 打分） | FTS5 BM25（jieba 分词 + CJK 二元组并集）+ `sqlite-vec` 余弦 |
| 分词 | 中文二元组 + 英文词 | jieba 词元 + 二元组；jieba 加载失败回退纯二元组，按分词器版本戳重建 |
| 向量 | 可选远程 embedding；`vectors.json` 全库校验 | 关闭 / 远程 / 本地三态；本地 ONNX 模型目录（transformers.js 装到数据目录，worker 线程推理） |
| 融合 | `0.6*关键词归一 + 0.4*向量` | keyword / embedding / hybrid（RRF k=60）；`scoreThreshold` 可调 |
| 时效 | 关键词打分里 +最多 1.5 分的时间项 | 召回排序 `相关度 × max(0.5, 0.5^(天数/半衰期))`，半衰期 30 天可调 |
| 去重 | 无（写入时可 overwrite） | 同会话注入去重；L1 去重合并（版本递增）；批内自去重 |
| 话题范围 | type/tags 过滤 | family/room/hall/workspace/repo 多维过滤 |
| 降级 | 向量失败 → 纯关键词 | sqlite-vec/FTS 失败 → 能力位关闭；初始化失败 → 安全 no-op（storageOk=false） |
| 规模假设 | 几百~几千条 | 万级 L1 + 数万 L0（真机 2.4k 记录 + 3 万消息审计 <2s） |

**评价**：sg-mem 的检索是「简单可解释」，dsh-prime-memory 的检索是「工程化的混合召回」。前者在个人库够用，后者在长会话/大量记忆下才显出价值。

## 6. 召回方式（最关键的体验差异）

| 维度 | sg-mem | dsh-prime-memory |
|---|---|---|
| 触发 | 模型主动调用 `memory_search` / `memory_search` 类工具 | 每条新用户消息前 `agent/pre-step` 自动召回 |
| 载体 | 工具结果（回合内可见） | 合成消息（会话流显示「上下文注入 · memory」）+ 系统提示稳定区（画像/场景导航） |
| 预算 | 工具入参 limit | 单条 500 字 / 整轮 2000 字 / 5s 超时（超限截断、超时跳过） |
| 去重 | 无 | 同会话已注入不再注入；`/compact` 后重置；被更新的记忆换新 id 可再注入 |
| 时效 | 打分含时间项 | 半衰期软加权（地板 0.5，长期事实不沉底） |
| 可控性 | 无 | 会话档位开关（捕获/蒸馏/召回独立开关）+ Pill 入口 |
| 失败 | 返回错误文本 | 超时/失败静默跳过，不阻塞对话 |

> 这是 sg-mem 与 dsh-prime-memory 产品差距最大的一处。sg-mem 的「工具式召回」把是否记忆交给模型；dsh-prime-memory 的「自动注入」把记忆变成默认行为。实测中自动注入召回率 78.1%，其余靠工具兜底补到 95.2%——说明两条通道是互补的，不是二选一。

## 7. 蒸馏管线

| 维度 | sg-mem | dsh-prime-memory |
|---|---|---|
| 触发 | 手动 `/api/distill` 或 `capture.autoDistill` 后处理 | 阈值触发（起步 1 条、逐次翻倍到稳态 6 条）+ 闲置兜底（300s）+ 重建 |
| 输入 | 一段原文（对话/笔记/网页） | L0 会话切片（不跨会话、不跨档位） |
| 输出 | 1..N 条扁平记忆（type/title/tags） | L1 原子记忆 + L2 场景 + L3 画像，三层派生 |
| 去重合并 | 无（可 overwrite） | L1 候选池 + LLM 去重 + 合并取代（版本+1） |
| 成本控制 | LLM 可关 | 输入/输出预算、思考档倍率、路由回退链、按层成本账本 |
| 重建 | `MEMORY.md` 重建（索引） | 从 L0 重导全部派生层（L0 不动，旧层归档） |
| 蒸馏失败 | 返回错误 | 进入未蒸馏缓冲重试；不影响捕获 |

## 8. 生命周期与治理

| 能力 | sg-mem | dsh-prime-memory |
|---|---|---|
| 删除 | `forget`（硬删，决策记录拒删） | 默认**软删退场**（闭合 valid_to + 取代标记，只撤索引），可恢复 |
| 恢复 | 无 | `records-restore` 清标记重建索引 |
| 物理清理 | 无 | `cleanup-retired` 唯一不可逆动作，默认干跑 + 全库快照 + 内容哈希校验 |
| 快照 | 无 | 快照清单 / 从快照回灌（默认干跑） |
| 冲突 | 无 | 冲突队列（冻结待裁决）+ 人工裁决 + 拒绝记录 |
| 版本/取代 | 无 | 取代链、有效期、延迟失效三档 |
| 归档 | 无 | 投影 `.disable` 后缀、重建归档、孤儿对账 |

## 9. 隔离、权限与多租户

| 维度 | sg-mem | dsh-prime-memory |
|---|---|---|
| 租户模型 | 原生多租户（users.json + 双凭证 SHA-256 + 每用户目录） | 按工作区作用域，无租户体系 |
| 作用域 | 用户目录 / 工作区配置 | workspace_id / repo_identity / family（chat/work）/ room / hall |
| 写权限 | admin/user 角色 + 高权限接口 | `live.memoryMutate` 高权限门控（`memory_add`/`memory_delete` 默认关） |
| 会话级开关 | 无 | 四态档位（auto/chat/work/off）+ 三个分项开关 + 部署上限 |
| 读取隔离 | token 隔离 | family 分族可见性 + workspace 过滤 |
| 审计 | 无访问审计 | 成本账本、trace、人格泄露审计、接收回执（receipts） |

## 10. UI 与交互

| 维度 | sg-mem | dsh-prime-memory |
|---|---|---|
| 载体 | 服务内置 `/admin` 单页（零构建） | DSH 设置页 Tab + 侧栏 Explorer + 输入栏 Pill |
| 信息架构 | 概览/检索/Agent Bot/决策/用户/设置 | 13 Tab：概览/记忆/冲突/场景/Hall/Room/图谱/画像/成本/日志/来源/外部记忆/技能 |
| 记忆浏览 | 检索结果 + 文本详情 | 列表/筛选/分页/详情/关联面板 + 2D/3D 图谱 + 深链 |
| 会话内控制 | 无 | Pill（档位切换、注入覆盖、域锁定、已召回列表） |
| 运维可视 | health + 设置 | 成本趋势、蒸馏/召回 trace、重建/反刍/回填进度、快照 |
| 主题/i18n | 无（中文单语） | 浅/深/跟随 + 10 语 locale |

## 11. 接入面与互操作

| 维度 | sg-mem | dsh-prime-memory |
|---|---|---|
| DSH 工具 | 9（7 记忆 + 2 决策） | 5（memory_search/conversation_search/memory_read_scene/memory_add/memory_delete） |
| 外部协议 | REST 26 + MCP 7 + stdio MCP（CLI） | 无 REST/MCP；UI 走内部 RPC |
| 外部记忆源 | 无 | 9 个 driver：mem0/hindsight/**openviking**/honcho/retaindb/supermemory/holographic/byterover/mnemon |
| 导入 | 无 | memport（md/JSON 扫描）+ `memory_import` |
| 被别的系统读取 | 任何 HTTP/MCP 客户端 | 只能被 DSH 读取（数据可导出 md/JSON） |

> 值得注意：dsh-prime-memory 已把 **OpenViking 作为外部记忆源**支持，但没有 sg-mem driver。sg-mem 有 REST，理论上加一个 driver 即可被它读取——这是比「互相替代」更现实的集成路径。

## 12. 可靠性、性能与质量

| 维度 | sg-mem | dsh-prime-memory |
|---|---|---|
| 故障隔离 | 独立进程，服务挂不影响 DSH | 同进程，靠降级 no-op 保证不拖垮宿主 |
| 启动成本 | 秒级 | 随 DSH 启动加载；首次用本地嵌入要装运行时（100~200MB） |
| 性能证据 | 无基准 | DSH-MemBench：注入占输入 10.3%，注入轮反而快 210ms，蒸馏摊到每条消息 ≈2727 in / 240 out token |
| 测试 | 953 行单测 + 探针 | 263 个 vitest 文件 / 50.8k 行 + bench 回归对比 |
| 迁移/兼容 | 简单（目录） | 磁盘 DDL 是契约；版本戳/迁移脚本/legacy 类型长期保留 |

## 13. 许可

两者都是 **MIT**，无授权障碍。

## 14. sg-mem 应保留的差异化优势

1. **进程解耦**：记忆不随 DSH 重启/升级/换 profile 消失；服务可单独部署、单独备份。
2. **轻量依赖**：NAS/容器里 `python3` + 5 个纯 Python 包就能跑；不引入 sqlite-vec / jieba / ONNX runtime 这类原生依赖，数据层仍只用标准库。
3. **文件即事实**：可 grep、可 git、可手改；出问题能人肉修，不需要 SQL 工具。
4. **原生多租户 + 多入口**：用户 API token 隔离、REST/MCP/CLI，任何 agent 可接；这是 dsh-prime-memory 的空白。
5. **决策档案**：客户端 `decision_answer` + `decisions/` 是独有语义。
6. **体量可读完**：3.6k 行 vs 8.6 万行。

## 15. 结构性差距（短期不建议照搬）

| 差距 | 为什么不该照搬 |
|---|---|
| 自动召回注入 | 值得做，但要用「客户端调用服务 + 超时/预算/去重」实现，不能把检索搬进 DSH 进程 |
| L0→L3 分层蒸馏 | 需要 LLM 反复调用、成本账本、重建/回滚；sg-mem 保持「单次 distill + 人可读」更稳 |
| SQLite + FTS5 + sqlite-vec | 与「文件即库」冲突，且引入原生依赖；个人库扫描足够 |
| 37 项类型词表 | 词表是宿主历史包袱；sg-mem 的 7 类更可维护 |
| 13 Tab + Explorer + 图谱 | UI 复杂度远超个人项目维护能力；按需做 3~4 个页面即可 |
| 冲突裁决 / Room/Hall / 外部 driver | 依赖数据模型与团队流程，个人场景收益低 |

## 16. 可借鉴清单（按性价比）

**P0（低成本、直接提升体验）**
1. **自动召回注入（客户端侧）**：`dsh-sg-mem-client` 订阅 `agent/pre-step`，调 `/api/memory/search`，带 2s 超时、单条 300 字/整轮 1000 字预算、同会话去重、失败静默；注入为一条「上下文注入 · memory」合成消息。这是差距最大、改动最小的一项。
2. **检索可解释**：管理台展示 `keywordScore/vectorScore/snippet` 与命中字段（接口已有）。
3. **软删与恢复**：`forget` 增加 `retire` 语义（写 `.retired` 标记 + 保留文件），提供 `restore`；硬删需显式确认。对齐 dsh-prime-memory 的「可逆是默认」。
4. **访问日志**：JSONL 记录 method/path/耗时/状态/用户；后台「最近活动」读它。

**P1（中等成本、对齐核心能力）**
5. **触发式蒸馏**：capture 累积 N 条或闲置 M 分钟自动蒸馏（配置项，默认关），替代「手动 /api/distill」。
6. **派生层最小版**：把「场景/画像」实现为 `resources/` 下的派生 Markdown（带 `derived: true`），由 LLM 定期整合；检索先给摘要。不需要 L0/L1/L2/L3 全套。
7. **生命周期治理**：失效时间（`valid_until`）、取代链（同主题新条目自动 supersede）、快照导出。
8. **成本/调用记录**：`/api/distill` 与 `memory_reflect` 记录 token 用量，后台出简单趋势。

**P2（高成本、谨慎）**
9. **本地 embedding**：可接本机 Ollama（HTTP，不引入原生依赖），而不是插件内 ONNX。
10. **作为 dsh-prime-memory 的外部源**：推动上游加 `sg-mem` driver（REST 已具备），或自己提供导出格式供其 memport 导入。

**明确不做**：进程内存储引擎、FTS5/sqlite-vec、37 项类型词表、13 Tab、图谱、冲突裁决、Room/Hall、9 个外部 driver。

## 17. 一页速查

| 维度 | sg-mem | dsh-prime-memory |
|---|---|---|
| 形态 | 独立服务 + 薄客户端 | DSH 进程内插件 |
| 代码 | 3.6k 行 Python | 8.6 万行 TS/TSX |
| 依赖 | 0 | 5 运行时（含 2 个原生）+ 10 peer |
| 事实源 | Markdown | JSONL + SQLite（Markdown 为投射） |
| 索引 | 无（扫描） | FTS5 BM25 + sqlite-vec |
| 检索 | 关键词 + 可选向量线性融合 | keyword/embedding/hybrid RRF |
| 召回 | 工具调用 | 自动注入 + 工具双通道 |
| 记忆模型 | 扁平 7 类 | L0-L3 四层 + 37 项词表 |
| 蒸馏 | 单次可选 | 自动分层管线 + 重建/反刍 |
| 生命周期 | 硬删（决策拒删） | 软删/恢复/快照/冲突裁决 |
| 多租户 | 原生多租户 | 按工作区作用域，无租户体系 |
| 接入 | REST + MCP + CLI | DSH 工具 + RPC |
| UI | /admin 单页 | 13 Tab + Explorer + Pill |
| 基准 | 无 | DSH-MemBench 95.2% |
| 许可 | MIT | MIT |

## 附录 A：事实出处

- sg-mem
  - [README.md](/data/ai/sg-mem/sg-mem-server/README.md)、[docs/design.md](/data/ai/sg-mem/sg-mem-server/docs/design.md)
  - [server/memory_server.py](/data/ai/sg-mem/sg-mem-server/server/memory_server.py)、[server/memory_store.py](/data/ai/sg-mem/sg-mem-server/server/memory_store.py)、[server/search_store.py](/data/ai/sg-mem/sg-mem-server/server/search_store.py)
  - [server/capture.py](/data/ai/sg-mem/sg-mem-server/server/capture.py)、[server/distill.py](/data/ai/sg-mem/sg-mem-server/server/distill.py)、[server/users.py](/data/ai/sg-mem/sg-mem-server/server/users.py)、[server/webui.py](/data/ai/sg-mem/sg-mem-server/server/webui.py)
  - 客户端：[dsh-sg-mem-client/lib/memory-tools.js](/data/ai/sg-mem/dsh-sg-mem-client/lib/memory-tools.js)、[lib/capture.js](/data/ai/sg-mem/dsh-sg-mem-client/lib/capture.js)
- dsh-prime-memory
  - [README.md](/data/ai/dsh/dsh-prime-memory/README.md)（运行时数据流 / 分层记忆 / 存储布局 / 语义检索 / 实测对比 / 与 MemoryCore 差异）
  - [CONTEXT.md](/data/ai/dsh/dsh-prime-memory/CONTEXT.md)（L0-L3、档位、嵌入源、记忆浏览器术语）
  - [package.json](/data/ai/dsh/dsh-prime-memory/package.json)（v0.31.5；5 运行时依赖；Node ≥22.16；peer DSH 0.1~0.2）
  - [src/store/sqlite.ts](/data/ai/dsh/dsh-prime-memory/src/store/sqlite.ts)（FTS5/vec0、降级规则）
  - [src/store/l1.ts](/data/ai/dsh/dsh-prime-memory/src/store/l1.ts)（JSONL + SQLite 双写、三策略检索）
  - [src/store/memory-md-sync.ts](/data/ai/dsh/dsh-prime-memory/src/store/memory-md-sync.ts)、[src/pipeline/md-sync.ts](/data/ai/dsh/dsh-prime-memory/src/pipeline/md-sync.ts)（md 双向对账）
  - [src/hooks/capture.ts](/data/ai/dsh/dsh-prime-memory/src/hooks/capture.ts)、[src/clients/drsc.ts](/data/ai/dsh/dsh-prime-memory/src/clients/drsc.ts)（L0 外置到 DRSC）
  - [src/memory-types.ts](/data/ai/dsh/dsh-prime-memory/src/memory-types.ts)（36 个可赋值类型 + external_fact）
  - [src/ext-memory/drivers/](/data/ai/dsh/dsh-prime-memory/src/ext-memory/drivers)（9 个外部记忆 driver）
  - [client/src/panel.tsx](/data/ai/dsh/dsh-prime-memory/client/src/panel.tsx)（13 Tab）
  - [bench/](/data/ai/dsh/dsh-prime-memory/bench)（DSH-MemBench）
- 代码量：`src + client/src + bench` 共 86,030 行；`tests` 263 文件 / 50,816 行（本地 `wc -l`）

## 附录 B：口径与局限

1. 代码量按本地 checkout 统计，含测试/基准之外的全部 TS/TSX；仅用于量级对比。
2. dsh-prime-memory 处于持续演进（v0.31.5），部分 README 描述与最新代码有代际差（最明显的是 L0 正文已交给配套 DRSC 插件，本地 JSONL 捕获已写停）；本文以代码注释与现有实现为准。
3. 基准数字来自项目自建 DSH-MemBench，作者自建场景库、单机环境，存在偏向记忆优势场景的可能；本文只引用其量级，不当作独立评测。
4. 两者定位不同（C/S 基础设施 vs DSH 产品插件），本文目的是**取舍与借鉴**，不是打分排名。
