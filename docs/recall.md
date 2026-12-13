# 会话开始召回（recall）规划

> 定位：客户端在**会话开始**时拉一包「可直接注入上下文」的记忆，不依赖模型主动调工具。
> 接口契约见 [client-api.md](client-api.md) §3.9；本文讲机制、作用域与路线图。
> 参考实现：`/data/ai/dsh/OpenViking`、`/data/ai/dsh/dsh-prime-memory`、`/data/ai/hindsight`。

## 1. 目标与边界

- **目标**：会话第一轮之前，用一次只读请求拿到「与当前项目/工作区相关」的少量记忆，
  由客户端注入为一条合成消息；召回失败不阻塞对话。
- **不做**：不在服务端起 agent 会话、不调 LLM、不写任何记忆文件、不替代 `memory_search`。
- **不变量**：召回只在 key 可见的空间/层内取数；作用域（server/pwd/project_id）只是
  **过滤与排序维度**，不是授权边界。

## 2. 三个参考项目的召回机制

### 2.1 OpenViking（peer + 类型配额 + 字符预算）

| 维度 | 机制 |
| --- | --- |
| 隔离单位 | `viking://user/<uid>/peers/<peer_id>/memories`；`actor_peer_id` 把 peers 过滤到单个 peer，`peer_scope=all\|actor` 控制是否跨 peer |
| 作用域来源 | 运行时身份（channel/agent 的 `peer_id`、`peer_prefix`）；workspace ID 由 sandbox 模式（shared/per-session/per-channel）决定，只做工作区区分，不替代认证 |
| 触发时机 | 每条用户消息、首次调模型前构建上下文；Experience 在 Skill 读取/写工具前追加；可配 `recall_exp_first_round_only` |
| 查询构造 | 当前用户消息 + Profile 独立读取（不占搜索候选） |
| 类型配额 | events 10 / entities 10 / preferences 3，按类型分别取再合并 |
| 预算与降级 | `memory_recall_max_chars` 控制注入总字符；去重、排序后按「完整内容 → 摘要 → URI」逐级降级，预算紧也不整条丢弃 |
| 失败策略 | 未配置/召回失败记日志并继续模型调用；Profile 读取 5s 超时回落本地 |

可借鉴：**类型配额**（避免事件类挤掉偏好）、**逐级降级**（预算不足时保留引用而不是消失）、
**Profile 独立通道**（画像不占候选名额）。

### 2.2 dsh-prime-memory（canonical cwd + pre-step 注入）

| 维度 | 机制 |
| --- | --- |
| 隔离单位 | 记录上的 `workspace_id`；`scope=workspace` 时按会话 cwd 过滤，`global` 不过滤 |
| 作用域来源 | `session.header.cwd` 的纯字符串归一（`path.resolve` + Windows 小写），可选 `git-common` 归到仓库根；**不用宿主 WorkspaceId**（async、未注册目录会静默失效） |
| 作用域失败 | 取不到 cwd → `undefined` = 不过滤（fail-open），不阻断写入/召回 |
| 触发时机 | `agent/pre-step`：有新用户消息的步骤才召回；纯工具步透传 |
| 查询构造 | 会话末尾 8 条消息、总长 ≤2000 字符（避免全史拼 MATCH 的二次方成本） |
| 注入形态 | 合成一条 `<relevant-memories>` 用户消息，来源标记 `form:'recall'`，对用户可见、随历史持久；capture 只收真实用户消息，天然排除注入 |
| 预算/去重 | 单条/整轮字符预算，超限截断并提示用记忆工具查全文；同会话按 uri+hash 去重，压缩后重置 |
| 超时/失败 | `recall.timeoutMs` 总预算，超时跳过本轮，绝不阻塞对话 |
| 其他 | 压缩后一次性增强召回；repoKey=basename(cwd)（不调 git）；`applicability=this-repo/cross-project` 控制跨项目复用 |

可借鉴：**pre-step 时机与「只在新用户消息时召回」**、**消息侧注入而非系统提示**（可审计、
可回显、可去重）、**超时预算**、**fail-open**、**压缩后增强**。

### 2.3 Hindsight（bank 硬隔离 + tags 软过滤 + 四路融合）

| 维度 | 机制 |
| --- | --- |
| 隔离单位 | memory bank：一个项目/用户一个 bank；bank_id 固定或按模板动态生成 |
| 软过滤 | `tags` + `tags_match`（any/any_strict/all/all_strict/exact）；项目内可再按标签切子集 |
| 触发时机 | 客户端/集成显式 `recall()`；也有集成在会话结束 retain、工具内 recall |
| 查询 | `query` 必填；`types`（world/experience/observation）、`budget`（low/mid/high）、`max_tokens`、`query_timestamp`、`temporal_window`、`include.chunks/entities`、`rerank.prune/dedup` |
| 检索 | 语义 + BM25 + 图遍历 + 时间四路并行，RRF 融合后 cross-encoder 重排 |
| 预算 | 按 token 而非 top-k：按相关性顺序装入 `max_tokens`；匹配到内容时至少返回一条，不返回空 |
| 一致性 | observations 由多条事实合并；`prefer_observations` 避免同一信息重复；`rerank.dedup` 去重 |

可借鉴：**token/字符预算而非固定条数**、**bank 与 tags 两层隔离**（硬边界 + 软子集）、
**匹配到就至少返回一条**、**时间锚点**（`query_timestamp`）。

### 2.4 对比小结

| 维度 | OpenViking | dsh-prime-memory | Hindsight |
| --- | --- | --- | --- |
| 硬隔离 | peer 路径 | workspace_id 列 | bank |
| 软过滤 | peer_scope / 类型 | applicability | tags |
| 作用域键 | actor_peer_id | canonical cwd / git-common | bank_id |
| 召回时机 | 每条消息前 | pre-step（新用户消息） | 显式 recall |
| 注入 | 上下文/系统提示 | 消息侧 `<relevant-memories>` | 工具结果 |
| 预算 | 字符 + 类型配额 | 单条/整轮字符 | token |
| 降级 | 完整→摘要→URI | 截断 + 工具兜底 | 至少一条 / chunks |
| 失败 | 跳过继续 | 超时跳过 | 调用方处理 |

## 3. sg-mem 现状

- 已有 `memory/search`（关键词 + 可选向量）、`memory/reflect`（LLM 综合回答）、
  `memory/overview`（总览）、`memory/list`。
- 新增 `memory/recall`：有 query 走检索，没有 query 按类型优先级 + 最近更新；返回条目与
  可直接注入的 Markdown，受 `maxChars` 预算约束。
- 缺口：没有项目维度；条目 front-matter 没有 `server/pwd/projectId`；没有注入时机、
  去重、配额与观测；客户端还没接。

## 4. 作用域模型（server / pwd / project_id）

### 4.1 参数语义

| 参数 | 语义 | 归一 |
| --- | --- | --- |
| `server` | 记忆来源机器/服务实例的逻辑标识（如 `linux-dev`、`win-work`） | 去空白 |
| `pwd` | 会话工作目录 | `\`→`/`、Windows 路径整体小写、去尾斜杠、折叠重复 `/` |
| `project_id` | 显式项目标识（推荐） | 去空白 |
| `scopeMode` | 找回组织策略：`workspace` 只本工作区 / `mixed` 本工作区+少量本机与用户级（默认）/ `full` 三层取满 | 枚举 |

优先级：`project_id` > `pwd` > `server` > 全局。只按一个维度过滤，避免「项目对但机器不同」
被误杀。

### 4.2 归一原则（对齐 dsh-prime-memory ADR-0009）

- **纯字符串**：不碰文件系统、不调 git、不抛；`pwd` 归一失败就按空处理。
- **按档组织**：`workspace` 只本工作区（没有可用作用域时返回空 + note，不偷偷给全局）；
  `mixed` 本工作区优先、本机与用户级各一小份兜底；`full` 三层按层拼接取满。
  三档都不含其他工作区/其他机器的条目。
- **不解析符号链接**：同一目录两种拼写可能过度隔离，但不会串项目。
- **写入侧也归一**：`memory/write` 收到 `pwd` 后按同一规则归一，避免「写得进、召不回」。

### 4.3 存储

当前（P0）：作用域写在条目 front-matter：

```yaml
server: linux-dev
pwd: /data/ai/sg-mem
projectId: sg-mem
```

- `memory/write` 接受 `server`、`pwd`、`project_id`，服务端归一后落盘；
- `memory/read` 返回这三个字段；
- `recall` 按条目字段过滤；未标注的条目是「全局记忆」，只参与兜底。

P1 再引入项目注册表（`runtime.db`）：

```sql
projects(
  id TEXT PRIMARY KEY,          -- project_id
  server TEXT,                  -- 来源机器/实例
  pwd TEXT,                     -- 归一后的工作目录（唯一索引 server+pwd）
  repo_key TEXT,                -- basename 或 git remote 派生
  name TEXT,
  created_at TEXT, last_seen_at TEXT
)
```

写入/召回时 `pwd + server` 查表得到 `project_id`；查不到就按 `pwd` 直接匹配（P0 行为）。
这样客户端只需传 `pwd`，不必自己维护项目 id。

## 5. recall 算法

1. **解析作用域**：按优先级得到 `{server,pwd,projectId,source}`。
2. **取候选**：
   - 有 `query/context`：`search_store.search`，候选数 `min(50, limit*3)`；
   - 无 query：`scan_entries`，按 `类型优先级 + updatedAt` 排序。
3. **作用域分层 + 组织策略**：`scope.tier_of` 先分层（workspace/machine/user），再由
   `scope.STRATEGIES[mode]` 取条（`workspace`/`mixed`/`full`，默认 `mixed`）。
4. **排序**（P1）：
   - 相关性（关键词/向量）+ 时间衰减 `max(0.5, 0.5^(天数/30))`；
   - 类型配额：preferences 3、entities 5、events 5、experiences 3、decisions 2、其余补位；
   - 层权重：`self` 与 `space` 同权，空间共享条目在跨项目时可降权。
5. **预算**：单条 snippet ≤200 字；总 `text` ≤ `maxChars`；先保证第一条，再逐条装；
   预算不足时降级为标题 + URI，不整条丢弃。
6. **渲染**：`## 记忆召回（N 条）` + `- <title>（<uri>）· type · 个人/共享 · snippet`；
   客户端可直接作为一条合成消息注入。
7. **观测**（P1）：`.state/recall-log.jsonl` 记录 `scope/候选数/命中数/耗时/truncated`，
   供后台「检索与召回调试」页使用。

### 5.1 人物画像（soul）召回

soul 是**静态的人物画像/性格**——性格、价值观、语气、默认行为偏好；它**不是具体记忆**，
不参与检索、蒸馏、捕获、`MEMORY.md`，也不按类型/标签切分。

参考实现：

- **OpenViking**：`viking://~/memories/soul.md` 是静态 Agent 指令文件，每轮读取后注入系统提示；
  远端读取 5s 超时，失败/为空回退本地 `SOUL.md`；每轮只注入一个来源。`soul.md` 不参与
  session commit 的自动提取/合并（见 `docs/zh/concepts/02-context-types.md`）。
- **dsh-prime-memory**：L3 画像存 `persona-<family>.md`（chat=用户画像 / work=团队准则），
  与 L1 记忆分库；`agent/created` 注册动态上下文 provider 注入系统提示稳定区，带 TTL 缓存；
  场景导航单独一段，读写时保留。

sg-mem 的设计：

| 维度 | 做法 |
| --- | --- |
| 存储 | 每层一个文件：`user/<uid>/SOUL.md`（个人）、`public/SOUL.md`（团队）；纯 Markdown，不写 front-matter |
| 接口 | `POST /api/v1/memory/soul` 读；`POST /api/v1/memory/soul/write` 提交，服务器 agent 合并进 `SOUL.md` |
| 召回 | `memory/recall` 返回独立的 `soul` 字段（默认 `self`，可 `soulLayer:"space"`）；不与记忆 `text` 混合 |
| 权限 | 读：空间成员；写：`write` 权限，`space` 层需 `writer+`；写入记审计 `soul.update` |
| 预算 | 画像上限 20000 字符；客户端注入时自己再做 token 预算 |
| 失败 | 文件不存在/为空返回 `exists:false`，不报错；不阻塞记忆召回 |
| 生成 | 只读/手写；不做自动蒸馏（画像应稳定、可审计，不能每轮被模型改写） |

注入建议：客户端把 `soul.content` 放进系统提示或「画像」段落；`text` 仍是记忆片段，
两者分开渲染。这样「人设」和「事实」不会互相污染，也便于用户单独编辑画像。
完整说明见 [`soul.md`](soul.md)。

## 6. 与三个项目的取舍

| 借鉴点 | 来源 | sg-mem 做法 |
| --- | --- | --- |
| 类型配额 | OpenViking | P1 加 preferences/entities/events/experiences/decisions 配额 |
| 完整→摘要→URI 降级 | OpenViking | P0 已做「至少一条 + 截断」；P1 补 URI 降级 |
| canonical cwd / fail-open | dsh-prime-memory | P0 已做纯字符串归一 + 全局兜底 |
| pre-step 注入 | dsh-prime-memory | 客户端侧实现；服务端只提供 recall |
| 消息侧注入、可审计 | dsh-prime-memory | 返回 `text`，客户端注入为合成消息并带来源标记 |
| bank 硬隔离 | Hindsight | 用 space 做硬隔离；project 做软过滤（不新建 bank） |
| tags 软过滤 | Hindsight | P1 支持 `tags` + `tags_match` |
| token 预算 | Hindsight | 当前字符预算；P1 可加 `maxTokens` 近似 |
| 匹配到至少一条 | Hindsight | P0 已做（预算再小也保留第一条） |

**不照搬**：

- 不在服务端做四路检索/图遍历/rerank（成本与依赖不匹配个人库规模）；
- 不引入 bank 级物理隔离（space 已经是硬边界，project 只是子集）；
- 不在服务端跑 agent 会话（DSH 的决策会话是客户端能力）。

## 7. 路线图

| 阶段 | 内容 | 验收 |
| --- | --- | --- |
| P0（已完成） | `memory/recall` + `server/pwd/project_id/scopeMode`；写入落 front-matter；分层组织策略；`maxChars` 预算；只读可用 | 单测：三档策略/分层/空库；本地延迟 <50ms |
| P1 | 项目注册表（pwd→project_id）；类型配额；URI 降级；`tags/tags_match`；`maxTokens`；recall 日志与 explain | 同项目召回率提升；跨项目 0 泄漏；日志可回放 |
| P2 | git-common 身份（读 `.git`，不调子进程）；压缩后增强召回；客户端 pre-step 注入 + 去重 + 超时；管理台召回调试页 | 端到端：会话开始自动注入；关闭开关行为不变 |

## 8. 未决问题

1. `server` 是否应由服务端从 key/配置推导，而不是客户端传？（多机共享一个空间时，
   客户端传更灵活，但可伪造；当前只做过滤，不承担授权。）
2. `pwd` 归一是否要接 `realpath`？（接了就 async + 可能抛；P0 保持纯字符串。）
3. 项目注册表由谁创建：首次 `recall` 自动登记，还是后台显式建项目？
4. 类型配额是否按空间配置（不同团队偏好不同）？
5. 客户端注入形态：合成用户消息（dsh-prime-memory）还是系统提示（OpenViking）？
   建议合成消息，便于审计与去重。

---

相关：[client-api.md](client-api.md)（接口）、[design.md](design.md)（架构）、
[AiWork/检索与RAG-落地规划.md](../AiWork/检索与RAG-落地规划.md)（检索路线）。
