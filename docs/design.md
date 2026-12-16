# sg-mem（简单记忆）设计（v0.2）

> 状态：设计定稿中。后端核心（存储 / 检索 / 向量预留 / 决策记录）已实现并有单测；
> MCP-HTTP、蒸馏、管理 GUI 按本文实现。DSH 客户端在 v0.2 里只保留「薄客户端」职责。

## 0. 一句话

**sg-mem（简单记忆）**：Memory 存进一个独立后台服务（Python，C/S 的 S），
DSH 侧插件只做客户端（工具注册 + 决策会话 + 设置页）；其他 agent 用 MCP 接同一个服务。

```
                    ┌──────────────────────────────┐
   DSH 宿主会话 ──► │ dsh-decision 插件（薄客户端） │
                    │  · 6 个 memory_* 工具（代理） │
                    │  · decision_ask / answer 会话 │
                    │  · 设置页（路径/服务地址/令牌）│
                    └──────────────┬───────────────┘
                                   │ REST（127.0.0.1:31799）
                    ┌──────────────▼───────────────┐
  其他 agent ─────► │ dsh-memory 服务（独立进程）   │
  （MCP-HTTP）      │  · 存储 / 关键词+向量检索      │
                    │  · 蒸馏（LLM 抽取记忆）        │
                    │  · 决策记录落盘 + MEMORY.md   │
                    │  · MCP-HTTP（/mcp）           │
                    │  · 管理 GUI（/admin）         │
                    └──────────────┬───────────────┘
                                   │
                    记忆库目录（Markdown，人可读可改）
```

## 1. 为什么改 C/S

| 方案 | 问题 |
| --- | --- |
| 全在插件进程里（v0.1、dsh-prime-memory 的形态） | 记忆的生命周期被绑在 dsh 进程上；dsh 重启、升级、换 profile 都会影响记忆；别的 agent 接不进来 |
| 独立服务 + 薄客户端（本方案） | 记忆与 dsh 解耦；任何支持 MCP 的 agent 都能接；服务可单独部署、单独升级；dsh 侧代码少、故障面小 |

参考：OpenViking 的形态（服务端持有记忆，客户端只接工具）。dsh-prime-memory 的
分层蒸馏/召回思路作为服务端「蒸馏」的参考实现，不在 dsh 进程里做。

## 2. 职责划分

### 2.1 后端服务（`server/`，Python 3 标准库，独立进程）

- **存储**：Markdown 条目 + `MEMORY.md` 总览；单进程单写入者，写操作串行、原子替换。
- **检索**：关键词（中文二元组 + 拉丁/天城文等按词切分 + 拉丁重音折叠）打分；可选向量层融合（OpenAI 兼容
  `/v1/embeddings`，默认关）。
- **会话开始召回**：`/api/v1/memory/recall` 返回预算内的条目 + 可直接注入的 Markdown
  （有 query 走检索，没有 query 按类型优先级 + 最近更新；不调 LLM、不写入）。
  支持 `server/pwd/project_id` 作用域；机制对比与路线图见 [`recall.md`](recall.md)。
- **人物画像（soul）**：每层一个 `SOUL.md`（`user/<username>/` 个人、`public/` 团队），
  存性格、价值观、语气与默认行为偏好；`memory/soul` 读写，`recall` 随包返回。
  **不参与检索/蒸馏/捕获/MEMORY.md**，与具体记忆严格分开。详见 [`soul.md`](soul.md)。
- **决策记录**：后台 `POST /admin/api/decision/solve`（或内部流程）写 `decisions/<id>.md`
  并重建总览，作为审计证据；client 的 `decision/solve` 只返回结论、不落库。
- **蒸馏**：`capture.autoDistill` 自动把对话蒸馏成 self 条目；共享层走后台空间蒸馏
  （产出待审批草稿）。client 域不开放 `/api/v1/distill`。
- **MCP-HTTP**：`POST /mcp` 暴露 `memory_*` 工具给非 DSH 的 agent。
- **管理 GUI**：`GET /admin` 是 Vue SPA（源码 `web/`，由本进程同源托管；管理员密码登录、
  概览含完善信息清单、检索、Agent Bot、服务器决策、用户、设置，页面为真路由可刷新/深链）。
  配置统一在后台完成，`/setup` 已废弃（302 跳 `/admin`）。
  方案与实施记录见 [`frontend.md`](frontend.md)。
- **鉴权**：可选 `token`；只监听回环地址。

### 2.2 DSH 客户端（仓库 `dsh-sg-mem-client`）

- 注册 **6 个常规记忆工具**：`memory_write / read / edit / search / list / forget`，
  实现就是调后端 REST（见 §6）。
- 注册 **2 个 DSH 特色工具**：`decision_ask / decision_answer` —— 它们不是简单代理，
  而是把问题交给一条**真正的 dsh 会话**（模型、工具、可插话、可打断），由那条会话
  先检索记忆、再分析、最后用 `decision_answer` 交付结论。
  （v0.2.x 曾规划 `memory_recall`：开一条会话把「召回 + 总结」交给 agent。）
- **会话开始召回**：客户端直接调服务端 `POST /api/v1/memory/recall`（不调 LLM），
  把返回的 `text` 注入为合成消息；开 agent 会话的 `memory_recall` 不再是必需项。
- 设置页：记忆库目录、服务地址、令牌、会话参数、连通性测试。
- **不落盘任何记忆**：除「服务不可达时的决策记录兜底写盘」这一条降级路径（见 §10）。

> 客户端工具、可见性、会话生命周期、代理层、设置页与探针的完整说明见
> [`../../dsh-sg-mem-client/docs/client.md`](../../dsh-sg-mem-client/docs/client.md)；
> 客户端与服务之间的 REST 字段级契约（请求/响应/错误码/降级）见 [`client-api.md`](client-api.md)，
> MCP-HTTP 契约见 [`mcp-http.md`](mcp-http.md)，管理台契约见 [`admin-api.md`](admin-api.md)。
> 本节只保留架构层面的约定。

### 2.3 其他 agent（MCP）

任何支持 MCP 的客户端把 `http://127.0.0.1:31799/mcp` 配成 Streamable HTTP 服务器即可，
常用记忆工具与 REST 同名同参；写工具没有 `layer`、只能写 self，详见 [`mcp-http.md`](mcp-http.md)。
DSH 自己**不**走 MCP，走 REST + 会话工具，
因为它需要「会话里可见性」「待答登记」「TTL 复用」这些 dsh 专有能力。

## 2.5 空间模型（用户 / 空间 / 成员 / key）

- 运行数据在 `<data>/runtime.db`（sqlite）：`users / spaces / space_members / api_keys /
  api_key_grants / audit_events`；记忆正文仍是 Markdown。
- **用户**是全局身份；**空间**是记忆容器（目录 + 设置 + 成员 + key 授权范围）。一个用户可属于
  多个空间；每个空间恰好一个 owner。建号自动创建初始空间，但没有「默认空间」字段。
- **用户标识规则（全局）**：`name` 是用户名，全局唯一（查重忽略大小写）、创建后任何接口都不可修改，
  同时就是用户 ID，用于登录、稳定身份与 `user/<username>/` 存储路径；`nickname` 是昵称，可随时由本人或
  系统管理员修改，留空回退为用户名，仅用于展示，不参与路径。用户 ID 与空间目录的旧 slug-hex 值由
  `server/tools/migrate_usernames.py` 一次性迁移。
- **成员** = 用户 × 空间：`role`（owner/admin/writer/reader）+ `memory_access`（`self`/`all`）。
  新成员默认 `self`；owner/admin 强制 `all`。
- **记忆两层**：`self` = `user/<username>/`，`space` = `public/`。
  `self` 读自己的 self + public；`all` 额外读其他成员 self（只读）；写只写自己的 self + public；
  owner/admin 可代删他人 self（写审计），但不代写/代改；决策记录不可删。
- **API key**：属于用户本人，创建时必须授权 ≥1 个空间（read/write）；创建后 grants/过期时间不可改，
  只能轮换/撤销/新建。key 继承 owner 的 `memory_access`，不单独配层。key 管理严格按 owner 隔离：
  列表、查看明文、轮换、撤销、改名/改授权都只允许本人，系统管理员也不能代管或代建他人 key。
- 空间选择：请求头 `X-SG-MEM-Space` → URL `?space=` → 单关联 key 自动推导；多关联缺空间 400。
- 认证：client 只认 key；后台只认账号密码 session（任意 active 用户可登录，系统接口再校验
  `role=admin`）。两域凭证互不通用。密码用 PBKDF2-HMAC-SHA256（旧 SHA-256 登录时升级）；登录失败按
  (客户端地址, 用户名) 限流；后台 Cookie 写请求校验 Origin；初始化管理员只允许严格回环地址。
- 旧数据必须先跑 `server/tools/migrate_legacy.py`（users.json + users/<id>/ → runtime.db +
  spaces/<sid>/），服务启动时发现未迁移会拒绝启动。

## 3. 存储布局

```
<data_root>/
  runtime.db                 注册表/空间/成员/key/审计
  spaces/<space_id>/
    README.md AGENTS.md RESOURCE_POLICY.md rules/
    user/<username>/              self 层：MEMORY.md SOUL.md memories/ resources/ decisions/ captures/ skills/
    public/                  space 层：MEMORY.md SOUL.md memories/ resources/ decisions/ skills/
  trash/spaces/<id>-<ts>/    回收站
  state/vectors/<space_id>.json
  state/rule_history/<space_id>/
```

空间内每一层都是一个「库」：`MEMORY.md` + `memories/{preferences,entities,events,experiences}/`
+ `resources/{notes,inbox,...}/` + `decisions/`；`captures/` 只在个人层。
旧的单库目录（`<data>/MEMORY.md`、`<data>/users/<id>/`）由迁移工具并入所属空间。

类型 → 目录映射固定（`memory_store.TYPE_DIRS`）：

| type | 目录 | 谁写 |
| --- | --- | --- |
| preference | memories/preferences | 客户端 / MCP |
| entity | memories/entities | 客户端 / MCP |
| event | memories/events | 客户端 / MCP |
| experience | memories/experiences | 客户端 / MCP |
| note | resources | 客户端 / MCP |
| resource | resources | 客户端 / MCP |
| decision | decisions | 后台 solve / 内部流程（client `decision/solve` 不落库） |

**技能不是记忆类型**：它以 `public/skills/` 与 `user/<username>/skills/` 独立存放（`meta.json` + `versions/vN.md`），
有独立的版本/审核状态与只读 API；不参与记忆检索、蒸馏与 `MEMORY.md`。详见 [`skill.md`](skill.md)。

### 3.1 一条记忆

```markdown
---
id: 2026-12-10-dsh-memory-architecture
type: preference
title: "dsh 插件架构设计偏好"
tags: ["架构", "dsh"]
created: 2026-12-10T21:00:00+08:00
updated: 2026-12-10T21:00:00+08:00
source: "session:xxx"
confidence: 0.9
---

# dsh 插件架构设计偏好

观点、证据、边界……
```

- front-matter 用本模块自产自销的 JSON 风格值（字符串带引号、数组是 JSON 数组），
  人工手写的 `title: 中文`、`tags: [a, b]` 也能读（解析器容忍）。
- 标题、正文、标签参与检索；`id` 缺省由标题+日期生成，中文标题退化为 `q<sha1 前6位>`。

### 3.2 决策记录

```markdown
---
id: 2026-12-10-decision-xxx
type: decision
title: "问题摘要"
created: ...
updated: ...
question: "完整问题"
options: ["通过", "驳回"]
selected: ["通过"]
answer: []
status: decided
confidence: 0.85
source: "session:<决策会话 id>"
---

# 完整问题

## 结论
- 通过

## 理由
……

## 被否选项
- `驳回`：……
```

### 3.3 总览 MEMORY.md

服务按扫描结果重建，含：类型统计、决策区（`<!-- decisions -->`）、记忆区
（`<!-- memories -->`，最多 50 条）。旧 `INDEX.md` 在首次启动时归档到
`.state/legacy-INDEX.md`，决策行统一进 `MEMORY.md`。

## 4. 检索

1. **关键词**：中文连续段取二元组 + 短整段（≤8 字）；拉丁/天城文等按词切分（NFKC + 拉丁重音折叠，如 café→cafe）；印地语按词精确匹配。
   标题命中 ×6、标签 ×4、uri ×2、正文 ×1；整句命中标题 +8 / 正文 +3；轻微时间偏好。
2. **向量（可选）**：`entry_hash(title, tags, body[:4000])` 变化才重算；查询向量与条目
   余弦相似度映射到 0..1；合并 `0.6 * 关键词归一化 + 0.4 * 向量`。
3. **降级**：向量端点不可用/报错/超时 → 纯关键词，结果里 `note` 说明原因。
4. 不建倒排索引：直接扫描 + 打分，几百条毫秒级，不会索引过期。

## 5. REST API（插件与 MCP 共用同一套实现）

所有 `POST /api/v1/*` 请求体是 JSON 对象；响应统一 `{ok:true,...}` / `{ok:false,message|error}`。
所有 client 请求都要求 `Authorization: Bearer <API key>`；空间由请求头/URL 选择（鉴权见 §2.5）。
`/health` 放行。**字段级契约、状态码、错误与降级以 [`client-api.md`](client-api.md) 为准**
（MCP-HTTP 见 [`mcp-http.md`](mcp-http.md)），
下表只列端点与主要出入参。

| 方法 | 路径 | 入参 | 返回 |
| --- | --- | --- | --- |
| GET | `/health` | — | `{ok,version}`（公开轻量） |
| POST | `/api/v1/memory/write` | `type,title,content,tags?,links?,source?,confidence?,id?,overwrite?` | `{ok,uri,path,created,overwritten}` |
| POST | `/api/v1/memory/read` | `uri` | `{ok,uri,type,title,tags,created,updated,source,confidence,links,content}` |
| POST | `/api/v1/memory/edit` | `uri,old,new,replaceAll?` | `{ok,uri,replacements}` |
| POST | `/api/v1/memory/search` | `query,type?,tags?,limit?` | `{ok,results[],mode:'keyword'\|'hybrid',note?,total}` |
| POST | `/api/v1/memory/list` | `type?,layer?,author?,limit?,offset?` | `{ok,spaceId,total,offset,entries[],counts}` |
| POST | `/api/v1/memory/share` | `uri` | 复制到 `public/`，返回副本 `uri` |
| GET | `/api/v1/spaces`、`/api/v1/space` | — | key 可访问的空间 / 当前空间 |
| POST | `/api/v1/memory/forget` | `uri,confirm:true` | `{ok,uri}`（决策记录拒绝删除） |
| POST | `/api/v1/memory/overview` | — | `{ok,content,spaceId}`（按可见范围合成总览） |
| POST | `/api/v1/memory/reflect` | `question,limit?,type?,history?` | `{ok,mode,answer,evidence[],note?,model?,searchMode}` |
| POST | `/api/v1/agent/chat` | `message,history?,maxSteps?` | `{ok,mode,answer,citations[],steps[],usage,note?}`（工具循环） |
| POST | `/api/v1/agent/chat/stream` | 同上 | SSE：`reasoning/content/step_start/step/reset_content/done`（逐字 + 思考 + 工具步骤） |
| POST | `/api/v1/memory/recall` | `query?,context?,server?,pwd?,project_id?,strict?,soulLayer?,includeSoul?,includeSkills?,skillsLimit?,skillsBudgetChars?,limit?,maxChars?,type?,layer?` | `{ok,mode,query,total,count,entries[],text,truncated,fallback,scope,soul,skills[],skillText,skillsTruncated,note?}` |
| POST | `/api/v1/skills/search`、`/read`、`/list` | 见 [`skill.md`](skill.md) | 已发布技能的检索/读取/列表 |
| POST | `/api/v1/memory/soul` | `layer?` | `{ok,soul:{exists,content,updated,charCount,layer}}` |
| POST | `/api/v1/memory/soul/write` | `content,layer?` | `{ok,merged,exists,charCount,updated,model}`（服务器 agent 合并） |
| POST | `/api/v1/decision/solve` | `question,options,context?,limit?,timeout?` | `{ok,selected,answer,rationale,confidence,evidence[],model,searchMode}`（不落库） |
| POST | `/admin/api/decision/solve` | `question,options,context?,limit?,timeout?` | `{ok,id,uri,selected,answer,rationale,confidence,evidence[],model}`（仅 admin，服务端 agent 决策） |
| POST | `/api/v1/capture` | `sessionId,messages[],turn?,cwd?,title?,source?` | `{ok,stored,path,redacted[],note?,distilled?}` |
| GET/POST/PATCH/DELETE | `/admin/api/users…` | 用户管理 | 见 `admin-api.md`（仅系统管理员） |
| GET/POST/PATCH/DELETE | `/admin/api/spaces…` | 空间/成员/迁移 | 见 `admin-api.md` |
| GET/POST/PATCH | `/admin/api/keys…` | key 创建/改名/轮换/撤销 | 见 `admin-api.md` |
| GET/POST | `/admin/api/bootstrap/status`、`/admin/api/bootstrap/init-admin` | 初始化判定 / `{name?,password}` | `{hasAdmin,…}` / `{ok,message}` |
| POST | `/admin/api/config`、`/admin/api/restart` | 配置体 / — | `{ok,…,restartRequired}`（仅 admin） |
| POST | `/mcp` | JSON-RPC 2.0 | MCP 响应（见 [mcp-http.md](mcp-http.md)） |
| GET | `/admin`、`/` | — | 管理 GUI / 项目首页（HTML） |

### 5.1 检索结果条目

```json
{"ok":true,"mode":"keyword","total":3,"results":[{
  "uri":"user/u-123/memories/preferences/x.md","type":"preference","title":"…","tags":["…"],
  "score":0.87,"keywordScore":0.9,"vectorScore":0.78,"updated":"…","snippet":"…"}]}
```

## 6. DSH 客户端工具（概览）

客户端只注册两类工具，字段级契约见 [`client-api.md`](client-api.md)，可见性与探针见
[`../../dsh-sg-mem-client/docs/client.md`](../../dsh-sg-mem-client/docs/client.md) §2、§10：

- **常规记忆工具**（全部会话可见）：`memory_write / read / edit / search / list / forget`，
  一一映射后端 REST，不在插件里改语义；返回前 `compactJson` 去掉 `undefined`。
- **dsh 特色工具**：`decision_ask`（除记忆库目录外可见，递归护栏）/
  `decision_answer`（仅记忆库目录内可见）。它们开一条普通 dsh 会话（cwd=记忆库），
  会话先查记忆再分析，结论经插件校验后落盘。

> 变更（2026-12-12）：client 域已撤下 `decisions`、`decision/answer`、`distill`；
> DSH 决策会话的落库路径需随插件改造重新设计（当前只有后台 `/admin/api/decision/solve` 会写决策记录）。

配置字段（全部 `.volatile()`）与设置页字段见 `../../dsh-sg-mem-client/docs/client.md` §8–§9；
`libraryPath` 为兼容旧配置保留，`memoryPath` 为空时才回落到它。

## 7. MCP-HTTP（给其他 agent，已实现）

官方 SDK `FastMCP` 的 Streamable HTTP：`POST /mcp`，client 域 Bearer API key 鉴权，
无状态（不返回 `Mcp-Session-Id`，通知返回 202），JSON 响应。工具 7 个：
`memory_search / read / list / write / edit / forget / reflect`；
**不含决策/蒸馏工具**（`decision_ask`、`decision_answer` 均已撤下，决策走服务端内部/后台）。
MCP 写工具没有 `layer` 参数、返回不带 `spaceId`，与 REST 的差异见
[`mcp-http.md`](mcp-http.md) §5；完整工具参数、错误语义、接入示例与已知缺口见该文。

### 7.6 服务器 agent

`agent` 配置段（字段缺省回退 `llm` 段）：

```json
{"agent":{"enabled":true,"baseURL":"https://api.deepseek.com/v1","apiKeyEnv":"DEEPSEEK_API_KEY","model":"deepseek-chat","maxEvidence":6,"timeout":60}}
```

- `memory_reflect`：检索证据 → LLM 综合回答；未启用/失败时 `mode:"retrieval"` + `note`，不报 500。
- `decision_solve`：检索证据 → LLM 在候选项里选一个 → 写 `decisions/<id>.md`；agent 不可用时明确报错。
- 完整状态在 `/admin/api/health`；`/api/agent/chat`（多步工具循环）见 `docs/agent-bot.md`（已实现）。

## 7.5 对话自动捕获

DSH 客户端在 `turn/end` 把本轮 user/assistant 文本上报 `POST /api/v1/capture`；服务端脱敏后落
`captures/YYYY-MM-DD.jsonl`，可选 LLM 蒸馏成记忆条目。详见 [`capture.md`](capture.md)。

## 8. 启动与配置

```bash
# 前台启（手动启动是默认形态；systemd 示例见 README）
python3 -m server serve \
  --data-dir /home/dongasai/sg-mem \
  --port 31799
```

配置优先级：命令行 > 环境变量 > 配置文件（`--config` 或 `<data-dir>/.state/service.json`）。

| 键 | 环境变量 | 说明 |
| --- | --- | --- |
| `dataDir` | `DSH_MEMORY_DATA` | 记忆库目录 |
| `host` | `DSH_MEMORY_HOST` | 默认 `127.0.0.1` |
| `port` | `DSH_MEMORY_PORT` | 默认 31799 |
| `embedding.enabled/baseURL/model/apiKeyEnv/apiKey` | — | 向量层；`apiKeyEnv` 从服务进程环境变量取 |
| `llm.enabled/baseURL/model/apiKeyEnv` | — | 蒸馏用的 chat completions 路由 |

## 9. 决策：基于记忆的会话（概览）

宿主调 `decision_ask` → 插件按调用方 cwd 找到/新建一条普通 dsh 会话（cwd=记忆库，
会话里只有 `memory_*` 与 `decision_answer`）→ 投进去的消息要求**先查记忆**
（偏好/实体/事件/经验/历史决策），冲突时以本次 context 为准并在 rationale 说明，
信息不够走 `need_info` → 决策员调 `decision_answer` → 插件校验 → 服务端落库并重建
`MEMORY.md` → 结论作为 `decision_ask` 结果返回。

> 注意：client 域的 `decisions` / `decision/answer` 已撤下（见 §6 变更），
> 当前只有后台 `/admin/api/decision/solve` 会写决策记录；插件侧落库通道需随改造重新接。

超时返回 `pending` 且不取消会话；迟到的回答仍落盘（`delivered:false`）。新建/恢复会话
必须显式带 `agentOptions.provider/model`（v0.1 真机故障回归）。

完整的会话生命周期、待答配对、兜底写盘与探针见 [`../../dsh-sg-mem-client/docs/client.md`](../../dsh-sg-mem-client/docs/client.md) §3–§6、§10。

## 10. 降级与错误

| 场景 | 行为 |
| --- | --- |
| 服务未启动 / 连接失败 | `memory_*` 返回可读错误：`记忆服务不可达（<url>），先启动 dsh-memory 服务`；不抛宿主异常 |
| 服务 401 | 提示检查「设置 → 记忆库」令牌 |
| 向量端点失败 | 检索照常，`mode=keyword`，`note` 带原因 |
| 决策落盘时服务不可达 | 插件**兜底本地写** `decisions/<id>.md`（与 v0.1 同格式），返回 `note: 服务离线，已本地落盘`；服务恢复后扫描即可见 |
| `MEMORY.md` 被手改 | 服务下次变更时覆盖（生成物，文件头已注明） |

## 11. 迁移（旧决策库 → 记忆库）

- 默认用 `/home/dongasai/sg-mem`（本机既定记忆数据目录；`--data-dir` 可覆盖）。
- 首次启动服务：建全目录、写 `AGENTS.md`、归档 `INDEX.md` 到 `.state/legacy-INDEX.md`、
  重建 `MEMORY.md`（决策行来自既有 `decisions/*.md` 扫描）。
- 旧记录 front-matter 里的 `options: ["[object Object]"]`（v0.1 渲染缺陷）不再复现；
  历史记录不重写，只在总览里按 `selected/answer` 渲染。
- 插件 `libraryPath` 保留兼容：新配置 `memoryPath` 为空时回落到它。

## 12. 验证

- **后端**：`cd server && python3 -m unittest discover -s tests -v`
  （存储 / 编辑 / 删除 / 检索 / 向量降级 / 决策记录 / HTTP 鉴权）。
- **DSH 客户端**：探针与真机清单见 [`../../dsh-sg-mem-client/docs/client.md`](../../dsh-sg-mem-client/docs/client.md) §10
  （`probe-core` / `probe-apply` / `probe-client` / `probe-session` / `probe-proxy`）。
- 端到端：`curl /health` → MCP `tools/list` 能看到 8 个工具（无决策工具）→ DSH 侧 `memory_*` 闭环 →
  `dsh_decision_ask` 返回 `decided + recordPath` → 记忆库里只有 `decision_answer`。

## 13. 非目标

- 不做额外租户开关或免鉴权模式；原生多租户是唯一运行形态。
- 不做云同步（OpenViking 云另有其道）。
- 不把记忆塞进 dsh 进程常驻（服务独立）。
- 不引入第三方 Python 依赖；不引入新的 npm 依赖。
