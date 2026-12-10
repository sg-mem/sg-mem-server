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
- **检索**：关键词（中文二元组 + 英文单词）打分；可选向量层融合（OpenAI 兼容
  `/v1/embeddings`，默认关）。
- **决策记录**：`/api/decisions` 写 `decisions/<id>.md` 并重建总览，作为审计证据。
- **蒸馏**：`/api/distill` 把一段原文（对话、笔记、网页）用 LLM 抽成 1..N 条记忆。
- **MCP-HTTP**：`POST /mcp` 暴露 `memory_*` 工具给非 DSH 的 agent。
- **管理 GUI**：`GET /admin` 一页（令牌登录、概览、检索、Agent Bot、服务器决策、用户列表）。
- **鉴权**：可选 `token`；只监听回环地址。

### 2.2 DSH 客户端（仓库 `dsh-sg-mem-client`）

- 注册 **6 个常规记忆工具**：`memory_write / read / edit / search / list / forget`，
  实现就是调后端 REST（见 §6）。
- 注册 **2 个 DSH 特色工具**：`decision_ask / decision_answer` —— 它们不是简单代理，
  而是把问题交给一条**真正的 dsh 会话**（模型、工具、可插话、可打断），由那条会话
  先检索记忆、再分析、最后用 `decision_answer` 交付结论。
  （v0.2.x 追加 `memory_recall`：同样开一条会话，把「召回 + 总结」交给 agent，而不是
  只返回检索片段。）
- 设置页：记忆库目录、服务地址、令牌、会话参数、连通性测试。
- **不落盘任何记忆**：除「服务不可达时的决策记录兜底写盘」这一条降级路径（见 §10）。

> 客户端工具、可见性、会话生命周期、代理层、设置页与探针的完整说明见
> [`docs/client.md`](client.md)。本节只保留架构层面的约定。

### 2.3 其他 agent（MCP）

任何支持 MCP 的客户端把 `http://127.0.0.1:31799/mcp` 配成 Streamable HTTP 服务器即可，
工具名与入参和 REST 一一对应（§7）。DSH 自己**不**走 MCP，走 REST + 会话工具，
因为它需要「会话里可见性」「待答登记」「TTL 复用」这些 dsh 专有能力。

## 2.5 多用户（v0.3）

- 账号模型参考 OpenViking（account/user/API key）：`<data>/users.json` 存
  `id/name/role/tokenHash/createdAt`，令牌只存 SHA-256，创建/轮换时一次性返回明文。
- 隔离：`<data>/users/<id>/` 是完整的个人记忆库（MEMORY.md/memories/decisions/captures）。
- 认证：`Authorization: Bearer <用户令牌>`；`multiUser=true` 时缺令牌一律 401。
  静态 `adminToken` 只用于 `/api/users`；admin 角色的用户令牌也可管理用户。
- 首次启动自动建 admin（令牌只打印一次）；删除最后一个 admin 被拒。
- 单用户模式（默认）不启用以上任何限制，保持 v0.2 行为。

## 3. 存储布局

```
<data_dir>/
  MEMORY.md                 总览（服务每次变更后重建；人读）
  AGENTS.md                 记忆员/决策员作业规范（首次启动写入）
  memories/
    preferences/            偏好（如：回复用中文、不喜欢重复造轮子）
    entities/               实体事实（人 / 项目 / 工具 / 机制）
    events/                 事件与进展（带日期）
    experiences/            经验教训
  resources/                工作产出、资料、笔记
  decisions/                决策记录（插件经 REST 写；审计证据，不可删）
  .state/
    vectors.json            向量缓存（只在本机、可删、可重建）
    service.json            服务配置（可选；见 §8）
    legacy-INDEX.md         旧决策库 INDEX.md 的归档
```

类型 → 目录映射固定（`memory_store.TYPE_DIRS`）：

| type | 目录 | 谁写 |
| --- | --- | --- |
| preference | memories/preferences | 客户端 / MCP |
| entity | memories/entities | 客户端 / MCP |
| event | memories/events | 客户端 / MCP |
| experience | memories/experiences | 客户端 / MCP |
| note | resources | 客户端 / MCP |
| resource | resources | 客户端 / MCP |
| decision | decisions | 仅插件（`/api/decisions`） |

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

1. **关键词**：查询按空白切英文词；中文连续段取二元组 + 短整段（≤8 字）。
   标题命中 ×6、标签 ×4、uri ×2、正文 ×1；整句命中标题 +8 / 正文 +3；轻微时间偏好。
2. **向量（可选）**：`entry_hash(title, tags, body[:4000])` 变化才重算；查询向量与条目
   余弦相似度映射到 0..1；合并 `0.6 * 关键词归一化 + 0.4 * 向量`。
3. **降级**：向量端点不可用/报错/超时 → 纯关键词，结果里 `note` 说明原因。
4. 不建倒排索引：直接扫描 + 打分，几百条毫秒级，不会索引过期。

## 5. REST API（插件与 MCP 共用同一套实现）

所有 `POST /api/*` 请求体是 JSON 对象；响应统一 `{ok:true,...}` / `{ok:false,message|error}`。
若服务配置了 `token`，`/api/*` 要求 `Authorization: Bearer <token>`；`/health` 放行。

| 方法 | 路径 | 入参 | 返回 |
| --- | --- | --- | --- |
| GET | `/health` | — | `{ok, version, dataDir, counts, embedding:{enabled,ready,reason}}` |
| POST | `/api/memory/write` | `type,title,content,tags?,links?,confidence?,id?,overwrite?` | `{ok,uri,path,created,overwritten}` |
| POST | `/api/memory/read` | `uri` | `{ok,uri,type,title,tags,created,updated,source,confidence,links,content}` |
| POST | `/api/memory/edit` | `uri,old,new,replaceAll?` | `{ok,uri,replacements}` |
| POST | `/api/memory/search` | `query,type?,tags?,limit?` | `{ok,results[],mode:'keyword'|'hybrid',note?,total}` |
| POST | `/api/memory/list` | `type?,limit?,offset?` | `{ok,total,offset,entries[],counts,overview}` |
| POST | `/api/memory/forget` | `uri,confirm:true` | `{ok,uri}`（决策记录拒绝删除） |
| POST | `/api/memory/overview` | — | `{ok,path,entries,decisions}`（重建 MEMORY.md） |
| POST | `/api/decisions` | 决策记录（见 §3.2） | `{ok,id,uri,path}` |
| POST | `/api/distill` | `text,source?,max?` | `{ok,drafted[],written[],mode,note?}` |
| POST | `/mcp` | JSON-RPC 2.0 | MCP 响应（§7） |
| GET | `/admin` | — | 管理 GUI（HTML） |

### 5.1 检索结果条目

```json
{"ok":true,"mode":"keyword","total":3,"results":[{
  "uri":"memories/preferences/x.md","type":"preference","title":"…","tags":["…"],
  "score":0.87,"keywordScore":0.9,"vectorScore":0.78,"updated":"…","snippet":"…"}]}
```

## 6. DSH 客户端工具（概览）

客户端只注册两类工具，细节（入参/输出/错误映射/可见性/探针）见
[`docs/client.md`](client.md) §1–§7：

- **常规记忆工具**（全部会话可见）：`memory_write / read / edit / search / list / forget`，
  一一映射后端 REST，不在插件里改语义；返回前 `compactJson` 去掉 `undefined`。
- **dsh 特色工具**：`decision_ask`（除记忆库目录外可见，递归护栏）/
  `decision_answer`（仅记忆库目录内可见）。它们开一条普通 dsh 会话（cwd=记忆库），
  会话先查记忆再分析，结论经插件校验后 POST `/api/decisions` 落盘。

配置字段（全部 `.volatile()`）与设置页字段见 `docs/client.md` §8–§9；
`libraryPath` 为兼容旧配置保留，`memoryPath` 为空时才回落到它。

## 7. MCP-HTTP（给其他 agent，已实现）

- 端点：`POST /mcp`，JSON-RPC 2.0，`content-type: application/json`。
- 支持：`initialize`、`notifications/initialized`、`ping`、`tools/list`、`tools/call`；
  每次响应返回 `Mcp-Session-Id`（无状态实现，id 仅用于追踪）。
- 工具：`memory_write / read / edit / search / list / forget`，入参与 REST 完全一致；
  不暴露 `decision_ask`（决策需要 dsh 会话能力）。
- 示例（tools/call）：

```json
{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{
  "name":"memory_search","arguments":{"query":"插件架构偏好","limit":5}}}
```

- 其他 agent 的配置片段（以 DSH 的 `.mcp.json` 为例）：

```json
{"mcpServers":{"dsh-memory":{"type":"http","url":"http://127.0.0.1:31799/mcp"}}}

### 7.6 服务器 agent

`agent` 配置段（字段缺省回退 `llm` 段）：

```json
{"agent":{"enabled":true,"baseURL":"https://api.deepseek.com/v1","apiKeyEnv":"DEEPSEEK_API_KEY","model":"deepseek-chat","maxEvidence":6,"timeout":60}}
```

- `memory_query`：检索证据 → LLM 综合回答；未启用/失败时 `mode:"retrieval"` + `note`，不报 500。
- `decision_solve`：检索证据 → LLM 在候选项里选一个 → 写 `decisions/<id>.md`；agent 不可用时明确报错。
- `/health` 带 `agent: {enabled, model, reason}`；`/api/agent/chat`（多步工具循环）见 `docs/agent-bot.md` 规划，尚未实现。
```

## 7.5 对话自动捕获

DSH 客户端在 `turn/end` 把本轮 user/assistant 文本上报 `POST /api/capture`；服务端脱敏后落
`captures/YYYY-MM-DD.jsonl`，可选 LLM 蒸馏成记忆条目。详见 [`capture.md`](capture.md)。

## 8. 启动与配置

```bash
# 前台启（手动启动是默认形态；systemd 示例见 README）
python3 server/memory_server.py \
  --data-dir /data/ai/dsh/decision_library \
  --port 31799
```

配置优先级：命令行 > 环境变量 > 配置文件（`--config` 或 `<data-dir>/.state/service.json`）。

| 键 | 环境变量 | 说明 |
| --- | --- | --- |
| `dataDir` | `DSH_MEMORY_DATA` | 记忆库目录 |
| `host` | `DSH_MEMORY_HOST` | 默认 `127.0.0.1` |
| `port` | `DSH_MEMORY_PORT` | 默认 31799 |
| `token` | `DSH_MEMORY_TOKEN` | 可选鉴权 |
| `embedding.enabled/baseURL/model/apiKeyEnv/apiKey` | — | 向量层；`apiKeyEnv` 从服务进程环境变量取 |
| `llm.enabled/baseURL/model/apiKeyEnv` | — | 蒸馏用的 chat completions 路由 |

## 9. 决策：基于记忆的会话（概览）

宿主调 `decision_ask` → 插件按调用方 cwd 找到/新建一条普通 dsh 会话（cwd=记忆库，
会话里只有 `memory_*` 与 `decision_answer`）→ 投进去的消息要求**先查记忆**
（偏好/实体/事件/经验/历史决策），冲突时以本次 context 为准并在 rationale 说明，
信息不够走 `need_info` → 决策员调 `decision_answer` → 插件校验 → 服务落盘并重建
`MEMORY.md` → 结论作为 `decision_ask` 结果返回。

超时返回 `pending` 且不取消会话；迟到的回答仍落盘（`delivered:false`）。新建/恢复会话
必须显式带 `agentOptions.provider/model`（v0.1 真机故障回归）。

完整的会话生命周期、待答配对、兜底写盘与探针见 [`docs/client.md`](client.md) §3–§6、§10。

## 10. 降级与错误

| 场景 | 行为 |
| --- | --- |
| 服务未启动 / 连接失败 | `memory_*` 返回可读错误：`记忆服务不可达（<url>），先启动 dsh-memory 服务`；不抛宿主异常 |
| 服务 401 | 提示检查「设置 → 记忆库」令牌 |
| 向量端点失败 | 检索照常，`mode=keyword`，`note` 带原因 |
| 决策落盘时服务不可达 | 插件**兜底本地写** `decisions/<id>.md`（与 v0.1 同格式），返回 `note: 服务离线，已本地落盘`；服务恢复后扫描即可见 |
| `MEMORY.md` 被手改 | 服务下次变更时覆盖（生成物，文件头已注明） |

## 11. 迁移（旧决策库 → 记忆库）

- 默认继续用 `/data/ai/dsh/decision_library`（可迁移已有决策）。
- 首次启动服务：建全目录、写 `AGENTS.md`、归档 `INDEX.md` 到 `.state/legacy-INDEX.md`、
  重建 `MEMORY.md`（决策行来自既有 `decisions/*.md` 扫描）。
- 旧记录 front-matter 里的 `options: ["[object Object]"]`（v0.1 渲染缺陷）不再复现；
  历史记录不重写，只在总览里按 `selected/answer` 渲染。
- 插件 `libraryPath` 保留兼容：新配置 `memoryPath` 为空时回落到它。

## 12. 验证

- **后端**：`cd server && python3 -m unittest discover -s tests -v`
  （存储 / 编辑 / 删除 / 检索 / 向量降级 / 决策记录 / HTTP 鉴权）。
- **DSH 客户端**：探针与真机清单见 [`docs/client.md`](client.md) §10
  （`probe-core` / `probe-apply` / `probe-client` / `probe-session` / `probe-proxy`）。
- 端到端：`curl /health` → MCP `tools/list` 能看到 6 个工具 → DSH 侧 `memory_*` 闭环 →
  `decision_ask` 返回 `decided + recordPath` → 记忆库里只有 `decision_answer`。

## 13. 非目标

- 不做多用户 / 权限体系（复用 dsh 登录；服务只监听回环）。
- 不做云同步（OpenViking 云另有其道）。
- 不把记忆塞进 dsh 进程常驻（服务独立）。
- 不引入第三方 Python 依赖；不引入新的 npm 依赖。
