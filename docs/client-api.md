# sg-mem 客户端 API（REST）

> 面向客户端实现者（DSH 插件、CLI、自建集成）。
> 契约版本：`0.6.0`（`GET /health` 的 `version`）。
> 本文只覆盖 REST：`/health` 与 `/api/v1/*`。
> **MCP-HTTP（`POST /mcp`）单独成文，见 [mcp-http.md](mcp-http.md)**；
> 管理台 API 见 [admin-api.md](admin-api.md)；服务端布局见 [server.md](server.md)；
> 空间模型见 [design.md](design.md)。

## 0. 一分钟接入

```bash
BASE=http://127.0.0.1:31799
KEY=sgm_xxx_xxx          # 后台「我的密钥」创建，创建时已授权空间
SPACE=sp_xxx             # 多空间 key 必填；单空间 key 可省略

curl -s -H "authorization: Bearer $KEY" -H "x-sg-mem-space: $SPACE" \
  -H 'content-type: application/json' \
  -d '{"type":"preference","title":"回复用中文","content":"用户要求用中文沟通。","tags":["沟通"]}' \
  $BASE/api/v1/memory/write
```

- 除 `GET /health`、`GET /api/v1/spaces`、`GET /api/v1/space` 外，client 接口都是
  **`POST` + JSON 对象**（`memory/overview` 是唯一不读 body 的 POST）；请求体上限 1 MiB，
  除 overview 外，空 body / 非 JSON / 非对象一律 `400 invalid_argument`。
- 统一响应信封：成功 `{"ok":true,...}`；失败 `{"ok":false,"error":"code","message":"..."}`。
  部分业务拒绝只带 `ok:false` + `message`，没有 `error`（见 §5）。
- 记忆类成功响应都带 `spaceId`，表示这次操作实际落在哪个空间；客户端应断言它符合预期
  （例外：`GET /api/v1/spaces` 的列表元素用 `id` 字段）。
- 所有响应均为 `application/json`；CORS 允许任意来源。

## 1. 鉴权与空间解析

### 1.1 key

- client REST 只认 **API key**：`Authorization: Bearer sgm_...`（格式 `sgm_<key_id>_<secret>`）。
- key 属于某个用户；创建时必须显式授权一个或多个空间（`read` / `write`）。
- grants 创建后可由 owner 修改（服务端按当前角色重新校验）；过期时间不可改；轮换只换 secret，保留 grants。
- key 继承其 owner 在该空间的角色与 `memoryAccess`；key 自身不配层/范围。
- 登录 session（Cookie 或 session token）**不能**调用 client API；key 也不能调用后台 API。
- 以下情况统一 `401 unauthorized`：缺 key、key 无效/过期/撤销、owner 被禁用、
  成员被移除导致 grants 被级联清空。

### 1.2 选择空间（只读请求头 / URL）

按顺序取第一个非空值：

1. 请求头 `X-SG-MEM-Space: sp_...`（兼容旧名 `X-SG-MEM-Space-Id`）；
2. URL 查询参数 `?space=sp_...`；
3. 两者都没有时：
   - key 只关联 **1 个**空间 → 直接用该空间（唯一目标推导，不是默认空间）；
   - key 关联 **多个**空间 → `400 space_required`。

其他解析结果：

- 显式指定的空间不在 key 的 grants 里、或空间不存在/已进回收站 → `404 space_not_found`；
- key 的 permission 是 `write`，但空间当前不是 `active`（归档/迁移中）→ `409 space_not_writable`
  （**该 key 的所有请求**都会如此，包括只读接口；只读 key 不受影响）；
- key 的 permission 是 `write`，但 owner 在该空间的角色是 `reader` → `403 forbidden`。

**不接受请求体指定空间**；服务端只信 key 的 grants，头/参数只做选择。

### 1.3 记忆分层

| 层 | 目录 | 读 | 写 |
| --- | --- | --- | --- |
| `self` | `user/<user_id>/` | 本人；`memoryAccess=all` 可读其他成员（只读） | 仅本人 |
| `space` | `public/` | 空间内所有成员 | `writer+` |

- 写请求参数 `layer: "self" | "space"`，默认 `self`；`layer` 非法 → `400 invalid_argument`；
  `space` 层对只读凭证 → `403 forbidden`。写入时服务端注入 `author/authorName`，客户端不能伪造。
- URI 相对空间根：`user/<uid>/memories/...`、`public/resources/notes/...`。
- 不可见条目统一 `entry_not_found`（HTTP 状态见 §5）；已知空间权限不足返回 403。
- `reviewStatus` 为 `draft / pending / rejected` 的空间条目默认不进 list/search/overview，
  仅 owner/admin（含其 key）可见。

## 2. 端点速查

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/health` | 公开轻量健康检查：`{ok,version}` |
| GET | `/api/v1/spaces` | 当前 key 可访问的空间（`{ok,spaces:[{id,name,permission,role,memoryAccess,isCurrent}]}`） |
| GET | `/api/v1/space` | 当前解析到的空间（调试/自检） |
| POST | `/api/v1/memory/write` | 写一条记忆（`layer` 可选） |
| POST | `/api/v1/memory/read` | 按 uri 读全文 |
| POST | `/api/v1/memory/edit` | 精确字符串替换 |
| POST | `/api/v1/memory/search` | 关键词 + 可选向量融合 |
| POST | `/api/v1/memory/list` | 列表（不含正文） |
| POST | `/api/v1/memory/forget` | 删除（`confirm:true`；决策不可删） |
| POST | `/api/v1/memory/overview` | 按可见范围合成总览文本 |
| POST | `/api/v1/memory/share` | 把 self 条目**复制**到 public |
| POST | `/api/v1/memory/reflect` | 服务器端检索 +（可选）LLM 综合回答；`history` 传多轮上下文 |
| POST | `/api/v1/agent/chat` | 服务器端 agent 工具循环：LLM 自行检索/读记忆后回答，返回 `steps/citations` |
| POST | `/api/v1/agent/chat/stream` | 同上，SSE 流式：`reasoning/content/step/done` 事件 |
| GET/POST/PATCH/DELETE | `/api/v1/agent/sessions…` | agent 会话列表（`q/limit/offset`）/新建/改名/删除（按空间+用户隔离） |
| GET | `/api/v1/agent/sessions/{id}/messages` | 会话消息（含 steps/citations/interrupted） |
| POST | `/api/v1/agent/sessions/{id}/truncate` | 回滚尾部消息（编辑/重新生成前用） |
| POST | `/api/v1/memory/recall` | 会话开始召回：预算内条目 + 可注入文本 + 人物画像 +（可选）技能摘要 |
| POST | `/api/v1/skills/search` | 检索已发布技能（团队 + 本人个人技能） |
| POST | `/api/v1/skills/read` | 读取一条已发布技能（摘要 + 正文 + 证据） |
| POST | `/api/v1/skills/list` | 列出已发布技能 |
| POST | `/api/v1/memory/soul` | 读人物画像（self/space） |
| POST | `/api/v1/memory/soul/write` | 追加画像信息，服务器 agent 合并进 `SOUL.md` |
| POST | `/api/v1/decision/solve` | 服务器端决策：检索记忆 + LLM 选择（只返回结论） |
| POST | `/api/v1/capture` | 对话捕获上报（落到 `user/<uid>/captures/`） |
| POST | `/api/v1/scope` | **只解析作用域**并回显（不读记忆、不写盘）；客户端用它在设置页显示"落在哪个项目/机器" |

### 2.0 POST /api/v1/scope

把请求体的作用域解析结果原样回显，供客户端显示"这条记忆会在哪个项目/机器、怎么算出来的"。
与 `write`/`recall`/`capture` 用**同一份** `scope.from_payload`（`project_id` 显式优先，
留空按 `project_hint` 推导），不读记忆、不写盘。

```json
{"project_hint":{"git_remote":"git@github.com:sg-mem/dsh-sg-mem-client.git"},"pwd":"/data/ai/sg-mem/dsh-sg-mem-client","server":"laptop"}
```

```json
{"ok":true,"spaceId":"sp_...",
 "scope":{"server":"laptop","pwd":"/data/ai/sg-mem/dsh-sg-mem-client",
          "projectId":"github.com-sg-mem-dsh-sg-mem-client","source":"project_id",
          "projectVia":"hint:git_remote"}}
```

### 2.1 GET /health

公开的轻量健康检查，**不需要 key、不选空间、不读数据库**：

```http
GET /health
→ 200 {"ok":true,"version":"0.6.0"}
```

| 字段 | 说明 |
| --- | --- |
| `ok` | 恒为 `true`（进程能响应即健康） |
| `version` | 服务契约版本（当前 `0.6.0`），客户端可据此做兼容判断 |

- 用途：连通性探测、版本探测；管理台前端未构建、数据库尚无数据时也返回 200。
- 不返回运行指标/配置/空间信息；完整状态在后台 `/admin/api/health`。
- 无鉴权、无 CORS 限制差异；不要把它当业务接口的鉴权探针。

### 2.2 GET /api/v1/spaces

列出**当前 key 可访问的空间**（按 key 的 grants，不是用户全部空间）：

```http
GET /api/v1/spaces
Authorization: Bearer sgm_...
X-SG-MEM-Space: sp_...        # 多空间 key 必填；单空间 key 可省略
→ 200 {"ok":true,"spaces":[{"id":"sp_...","name":"研发空间",
   "permission":"write","role":"owner","memoryAccess":"all","isCurrent":true}]}
```

| 字段 | 说明 |
| --- | --- |
| `id` | 空间 id（`sp_...`） |
| `name` | 空间名 |
| `permission` | 这把 key 在该空间的 grant：`read` / `write` |
| `role` | key owner 在该空间的角色：`owner / admin / writer / reader`；成员关系缺失时为 `null` |
| `memoryAccess` | `self` / `all`；owner/admin 强制为 `all` |
| `isCurrent` | 是否等于本次请求解析到的空间 |

- **只列 grants 内的空间**；已进回收站的空间被跳过，顺序不保证。
- **多空间 key 即使只是“列空间”也必须先选一个空间**：空间解析发生在端点之前，
  不带 `X-SG-MEM-Space` / `?space=` 会直接 `400 space_required`。建议客户端始终带空间头。
- 错误：`401 unauthorized`（缺/无效 key）、`400 space_required`（多空间 key 未选）、
  `404 space_not_found`（指定的空间不在 grants/已回收站）、
  `409 space_not_writable`（write 权限 key 选中的空间不是 `active`，读/写请求都如此）。

### 2.3 GET /api/v1/space

返回**本次请求实际解析到的空间**与当前身份，用于自检/调试：

```http
GET /api/v1/space
Authorization: Bearer sgm_...
→ 200 {"ok":true,
 "space":{"userId":"u-123","name":"dongasai","spaceId":"sp_...","spaceName":"研发空间",
   "role":"owner","memoryAccess":"all","canWrite":true,"isSystemAdmin":false,"kind":"key"},
 "spaceId":"sp_..."}
```

| 字段 | 说明 |
| --- | --- |
| `userId` | key owner 的用户 id |
| `name` | key owner 的显示名 |
| `spaceId` / `spaceName` | 解析到的空间 |
| `role` | 在该空间的角色 |
| `memoryAccess` | `self` / `all` |
| `canWrite` | 当前凭证能否写该空间（permission=write 且角色可写） |
| `isSystemAdmin` | 对 API key 恒为 `false`（系统管理员只走后台 session） |
| `kind` | 凭证类型，client 域恒为 `key` |
| 顶层 `spaceId` | 与 `space.spaceId` 相同，便于断言 |

- 空间解析规则见 §1.2；多空间 key 不带空间同样 `400 space_required`。
- 用途：设置页「测试连接」、排查“写到了哪个空间”；**不要**用它代替业务响应的 `spaceId` 断言。
- 错误与 §2.2 相同（401/400/404/409）。

## 3. 记忆接口

### 3.1 write

```http
POST /api/v1/memory/write
Authorization: Bearer sgm_...
X-SG-MEM-Space: sp_...

{"type":"preference","title":"回复用中文","content":"用户要求用中文沟通。",
 "tags":["沟通"],"links":[],"source":"dsh","layer":"self","confidence":0.9}
```

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `type` | 是 | `preference / entity / event / experience / note / resource / wiki`；`decision` 用决策接口 |
| `title` | 是 | 非空；同名默认拒绝，覆盖要 `overwrite: true` |
| `content` | 否 | 正文；非空时自动生成 `# <title>` 头（`content` 本身已以 `#` 开头则原样） |
| `tags` | 否 | 字符串数组 |
| `links` | 否 | 字符串数组 |
| `source` | 否 | 来源标记 |
| `confidence` | 否 | 数字 |
| `id` | 否 | 只允许字母、数字、`.`、`_`、`-`；缺省按标题+日期生成 |
| `overwrite` | 否 | `true` 时覆盖同名文件（`created` 时间保留） |
| `layer` | 否 | `self`（默认）/ `space` |
| `server` | 否 | 来源机器/实例标识，落 front-matter，供 `recall` 作用域过滤 |
| `pwd` | 否 | 工作目录（归一后落 front-matter），供 `recall` 作用域过滤 |
| `project_id` | 否 | 项目标识，落 front-matter `projectId`；显式值优先 |
| `project_hint` | 否 | `{git_remote?, git_dir?}` 原文；`project_id` 留空时由服务端归一化推导 |

落盘目录：`preference/entity/event/experience` → `memories/<复数>/`；
`note/resource` → `resources/notes/`；`wiki` → `resources/wiki/`。

成功：

```json
{"ok":true,"uri":"user/u-123/memories/preferences/2026-12-12-q0c30c8.md",
 "path":"<服务端绝对路径>","layer":"self","author":"u-123",
 "created":true,"overwritten":false,"spaceId":"sp_..."}
```

- `path` 是服务端文件路径，客户端不应依赖；请存 `uri`。
- 同名且未 `overwrite` → `400` + `{ok:false,uri,message}`（无 `error` 字段）。

### 3.2 read

```json
{"uri":"user/u-123/memories/preferences/2026-12-12-q0c30c8.md"}
```

返回：

```json
{"ok":true,"uri":"...","type":"preference","title":"...","tags":["沟通"],
 "created":"...","updated":"...","source":null,"confidence":0.9,"links":[],
 "content":"\n# 回复用中文\n\n用户要求用中文沟通。","layer":"self",
 "author":"u-123","authorName":"dongasai","copiedFrom":null,"derived":false,
 "reviewStatus":null,"readOnly":false,"spaceId":"sp_..."}
```

- `content` 是文件正文原文（可能带前导换行与 `# 标题`），不要假设首行是标题。
- `readOnly` 表示当前凭证能否改这条；`copiedFrom/derived/reviewStatus` 是共享/蒸馏产物标记。
- 写入时带作用域的条目会额外返回 `server/pwd/projectId`（见 §3.9）。
- 读失败（不存在或不可见）在本端点返回 **HTTP 400** + `{"ok":false,"error":"entry_not_found",...}`，
  与其他端点的 404 不同，见 §5。

### 3.3 edit

```json
{"uri":"user/u-123/memories/preferences/x.md","old":"旧文本","new":"新文本","replaceAll":false}
```

- `old` 必须非空；`old` 不存在 → `400` + `message`（无 `error`）；
  `old` 出现多次且没传 `replaceAll:true` → `400` 提示，不会部分替换。
- 只替换第一处（`replaceAll` 为 false/缺省）或全部（`true`）；同时刷新 `updated`。
- 成功：`{"ok":true,"uri":"...","replacements":1,"spaceId":"sp_..."}`。
- 目标不存在/不可见 → `404 entry_not_found`；改他人 self 或只读凭证 → `403 forbidden`。

### 3.4 search

```json
{"query":"中文","type":"preference","tags":["沟通"],"limit":8}
```

- `query` 必填（空 → `400`）；`limit` 取 1–50，默认 8；`tags` 是「任一命中」的 OR 过滤。
- 返回 `{ok,results:[...],mode,total,note?,spaceId}`：

```json
{"ok":true,"mode":"keyword","total":3,"spaceId":"sp_...",
 "results":[{"uri":"user/u-123/memories/preferences/x.md","type":"preference",
   "title":"回复用中文","tags":["沟通"],"score":1.0,"keywordScore":1.0,
   "updated":"2026-12-12T20:40:12+08:00","layer":"self","author":"u-123",
   "authorName":"dongasai","snippet":"# 回复用中文 用户要求用中文沟通。"}],
 "note":"向量检索未开启"}
```

- `mode`：`keyword` / `hybrid`；`hybrid` 时结果多带 `vectorScore`。
- 向量未配置或调用失败会降级为关键词，`note` 说明原因（不是错误）。
- `total` 是过滤后、截断前的可见条目数。

### 3.5 list

```json
{"type":"note","layer":"self","author":"u-123","limit":20,"offset":0}
```

- 全部字段可选；`limit` 取 1–100（默认 20），`offset` 默认 0。
- 结果包含 `decision` 类型条目；不含正文。
- 返回：

```json
{"ok":true,"total":2,"offset":0,"entries":[{"uri":"...","type":"note","title":"...",
 "tags":[],"created":"...","updated":"...","layer":"self","author":"u-123",
 "authorName":"dongasai"}],"counts":{"preference":1,"note":2},
 "overview":"MEMORY.md","spaceId":"sp_..."}
```

- `counts` 按**可见范围全量**统计，不受 `type/layer/author` 过滤影响。
- `overview` 恒为 `"MEMORY.md"`（服务端生成的目录总览，不是请求结果）。

### 3.6 forget

```json
{"uri":"public/resources/notes/x.md","confirm":true}
```

- 不传 `confirm:true` → `400` + `{ok:false,message}`，不删除。
- 成功：`{"ok":true,"uri":"...","spaceId":"sp_..."}`；删除会写审计（`memory.forget`）。
- 决策记录（`type=decision`）不可删 → `403 forbidden`。
- key 不能代删他人 self 层（即便 `memoryAccess=all`）→ `400` + `message`；
  owner/admin 的代删必须走后台会话。
- 目标不存在/不可见 → `404 entry_not_found`。

### 3.7 overview

无请求字段（`{}` 即可）：

```json
{"ok":true,"spaceId":"sp_...","content":"# 可见记忆总览\n\n- 可见条目：3 条记忆 / 0 条决策\n..."}
```

- 内容按当前可见范围实时合成，不读、不写 `MEMORY.md` 文件。
- 决策最多列 50 条、记忆最多列 100 条。

### 3.8 share（复制，不移动）

```http
POST /api/v1/memory/share
{"uri":"user/u-123/resources/notes/x.md"}
→ {"ok":true,"uri":"public/resources/notes/x-shared.md",
   "source":"user/u-123/resources/notes/x.md","id":"x-shared","spaceId":"sp_..."}
```

- 只能共享 **self 层**；public 条目 → `403`，决策记录 → `400`（无 `error`）。
- 只有作者本人或空间 owner/admin 可共享；原条目与 URI 不变。
- 副本 `layer=space`，front-matter 带 `copiedFrom / sharedBy / sharedByName / sharedAt / originUpdated`。
- 同名副本已存在时自动加后缀：`-shared`、`-shared-2`、…
- 副本是快照，原条目后续修改不自动同步。

### 3.9 recall（会话开始召回）

给客户端在**会话开始**时拉一包可直接注入上下文的记忆。不调 LLM：有 `query` 走检索，
没有 `query` 时按「类型优先级 + 最近更新」取。

```json
{"query":"sg-mem 部署","context":"当前工作目录",
 "server":"linux-dev","pwd":"/data/ai/sg-mem","project_id":"sg-mem",
 "project_hint":{"git_remote":"git@github.com:sg-mem/dsh-sg-mem-client.git","git_dir":"dsh-sg-mem-client"},
 "limit":8,"maxChars":3000,"type":"preference","layer":"self","scopeMode":"mixed"}
```

| 字段 | 说明 |
| --- | --- |
| `query` | 可选；缺省时用 `context` 当检索词 |
| `context` | 可选；会话标题 / cwd 等种子文本（`query` 为空时使用） |
| `server` | 可选；来源机器/实例标识，只匹配带同 `server` 的条目 |
| `pwd` | 可选；工作目录，归一后匹配（`D:\Work\Repo` 与 `D:/Work/Repo/` 等价） |
| `project_id` | 可选；项目标识，优先级最高。显式值直接用 |
| `project_hint` | 可选；`{git_remote?, git_dir?}` 原文。`project_id` 留空时按 `git_remote` → `git_dir` 顺序**在服务端推导**（小写、非 `[a-z0-9.]` → `-`、折叠、去首尾；`git@github.com:sg-mem/x.git` → `github.com-sg-mem-x`），取不到就退回 `pwd`/`server` |
| `scopeMode` | 可选；三档找回组织策略，见下：`workspace` / `mixed`（默认）/ `full` |
| `soulLayer` | 可选；`self`（默认）/ `space`，取哪一层人物画像 |
| `includeSoul` | 可选；`false` 时不返回画像（默认返回） |
| `limit` | 1–30，默认 8 |
| `maxChars` | `text` 预算 200–10000，默认 3000 |
| `includeSkills` | 可选；`true` 时额外返回 `skills[]` 与 `skillText`（默认 false） |
| `skillsLimit` | 可选；技能摘要条数，1–10，默认 3 |
| `skillsBudgetChars` | 可选；技能块独立预算，100–2000，默认 800 |
| `type` / `layer` | 可选过滤 |

作用域优先级：`project_id` > `pwd` > `server` > 全局。

**三档找回组织策略**（`scopeMode`，服务端策略，客户端只选档）：

| 档 | 取哪些条目 | 说明 |
|---|---|---|
| `workspace` | 只有本工作区（`projectId` 命中；没配 project 时看 `pwd`） | 不拿本机/用户级兜底；没有可用作用域时返回空并给 `note` |
| `mixed`（默认） | 本工作区尽量取满 + 本机 ≤ `max(1, limit//4)` + 用户级 ≤ 同额 | 少量兜底，防止新项目召回为空 |
| `full` | 工作区 + 本机 + 用户级按层拼接，取满 `limit` | 三层都要，靠层排序保证本工作区在前 |

三档**都不含其他工作区 / 其他机器的条目**（`tier_of` 先把别层条目剔除）。

返回：

```json
{"ok":true,"mode":"keyword","query":"sg-mem 部署","total":12,"count":8,
 "entries":[{"uri":"user/u-123/memories/preferences/x.md","type":"preference",
   "title":"回复用中文","tags":[],"layer":"self","author":"u-123",
   "authorName":"dongasai","updated":"...","score":0.87,"snippet":"..."}],
 "text":"## 记忆召回（8 条）\n- [回复用中文](user/...) · preference · 个人 · …",
 "truncated":false,"fallback":false,"scopeMode":"mixed",
 "scope":{"server":"linux-dev","pwd":"/data/ai/sg-mem","projectId":"sg-mem","source":"project_id",
          "projectVia":"project_id"},
 "soul":{"exists":true,"layer":"self","content":"# 人物画像\n\n语气直接…",
   "updated":"2026-12-12T22:00:00+08:00","charCount":42},
 "skills":[{"name":"release-check","layer":"space","title":"发布前检查",
   "description":"…","tags":["release"],"version":2,"updatedAt":"…"}],
 "skillText":"## 可用技能（1 个；需要时用 skill_read / skills/read 读取正文）\n- …",
 "skillsTruncated":false,
 "note":null,"spaceId":"sp_..."}
```

- `mode`：`keyword` / `hybrid`（有 `query`）/ `recent`（无 `query`）。
- `text` 是可直接注入的 Markdown，受 `maxChars` 约束；`truncated` 表示预算截断。
- `scope.source`：`project_id` / `pwd` / `server` / `global`；`fallback` 表示用了全局兜底。
- `scopeMode`：本次生效的组织策略；`fallback:true` 表示用了本机/用户级兜底。
- `scope.projectVia`：`project_id`（显式）/ `hint:git_remote` / `hint:git_dir` / `null`（未推导）。
  客户端据此显示"这条落在哪个项目、怎么算出来的"。
- 只读 key 可调用；不写任何文件，也不需要服务器 agent。
- 空库或作用域无命中返回 `entries:[]`、`text:""`，`note` 说明原因。
- 写入时带 `server/pwd/project_id` 的条目才会被对应作用域召回；未带这些字段的条目
  是「全局记忆」，只参与兜底。
- `soul` 是独立的**人物画像**，不是记忆片段；客户端应把它注入到「画像/系统提示」位置，
  不要和 `text` 里的记忆条目混在一起。

### 3.10 soul（人物画像）

人物画像是静态的性格、价值观、语气和默认行为偏好，**不是记忆条目**：不参与检索、蒸馏、
捕获和 `MEMORY.md` 总览，也不会出现在 `search/list/overview` 里。
存储、注入与运维细节见 [`soul.md`](soul.md)。

读：

```json
{"layer":"self"}
→ {"ok":true,
   "soul":{"exists":true,"layer":"self","content":"# 人物画像\n\n语气直接…",
     "updated":"2026-12-12T22:00:00+08:00","charCount":42},
   "spaceId":"sp_..."}
```

提交（一次请求，服务器 agent 合并）：

```json
{"content":"补充：语气直接，先给结论。","layer":"self"}
→ {"ok":true,"merged":true,"exists":true,"layer":"self","charCount":48,
   "updated":"2026-12-12T23:05:00+08:00","model":"<模型名>","spaceId":"sp_..."}
```

- 服务器读取当前 `SOUL.md`，把提交内容合并进画像（LLM），直接写回最终稿；
  客户端**不需要**第二步，也没有待处理队列。
- 需要服务器 agent 已启用（`agent.enabled` + baseURL/model，或回退 `llm` 段）；
  未启用 → `400` + `{ok:false,message}`。
- LLM 调用失败、或返回内容为空/超长 → `400`，**不写脏画像**。
- `content` 必须非空、≤ 20000 字符；权限：需要 `write`，`space` 层需要 `writer+`。
- 每层一个 `SOUL.md`，不落 front-matter；`updated` 取 mtime；审计 `soul.update`。
- `recall` 默认返回 `soul`（`self`）；`soulLayer:"space"` 取团队画像，
  `includeSoul:false` 关闭。

### 3.11 技能（skills）

技能是独立对象，不是记忆类型；客户端只能看到 `published`。两层：`space`（团队）与 `self`（个人）。

```json
{"query":"发布 回滚","layer":"all","limit":8,"tags":["release"]}
→ {"ok":true,"spaceId":"sp_…","mode":"keyword","total":3,
   "results":[{"name":"release-check","layer":"space","title":"发布前检查",
     "description":"发布/上线前做测试、迁移、重启与回滚检查时使用。",
     "tags":["release"],"version":2,"updatedAt":"…","score":0.87,"snippet":"…"}]}
```

```json
{"name":"release-check","layer":"space"}
→ {"ok":true,"spaceId":"sp_…","skill":{"name":"release-check","layer":"space",
   "title":"发布前检查","description":"…","tags":["release"],"version":2,
   "updatedAt":"…","publishedAt":"…","content":"## 何时使用\n…",
   "evidence":[{"uri":"public/memories/experiences/x.md","summary":"…","at":"…"}]}}
```

- `layer`：`all`（默认）/ `self` / `space`；read 省略时 self 优先，返回体带实际层。
- 同名跨层允许；search/list 会各出一条，用 `layer` 区分。
- `self` 只返回 key 所属用户自己的；`space` 空间成员可读。
- 未发布/无权看 → `404 skill_not_found`；文件校验失败 → `409 skill_corrupted`。
- 详见 [skill.md](skill.md)。

## 4. 决策与捕获

### 4.1 agent/chat（工具循环）

服务器端 agent：先让 LLM 决定调用哪些记忆工具（检索/读取/列表/总览/决策/捕获），
把工具结果回填后再回答。需要 `agent.enabled`；未启用或 LLM 失败时降级为 `mode:"retrieval"`。

```json
{"message":"总结部署偏好",
 "history":[{"role":"user","content":"…"},{"role":"assistant","content":"…"}],
 "maxSteps":6}
```

```json
{"ok":true,"mode":"agent","answer":"……",
 "citations":[{"uri":"user/u1/memories/preferences/x.md","title":"部署偏好","type":"preference"}],
 "steps":[{"tool":"memory_search","args":{"query":"部署"},"ok":true,"ms":8}],
 "usage":{"steps":1,"model":"<模型名>"},"model":"<模型名>","searchMode":"keyword","spaceId":"sp_..."}
```

- `history` 只回带最近 12 条、总 6000 字符；system/tool 角色会被丢弃；
- `maxSteps` 1-10，缺省取 `agent.maxSteps`（6）；超限会强制回答并带 `note`；
- 写工具（`memory_write`/`memory_edit`）默认不开放：需要 `agent.writeEnabled=true`、
  `agent.tools` 里显式列出、且当前 key 为 `write`；
- 每次工具调用都进 `steps`（含失败原因）；`citations` 来自工具实际读到的 uri。

### 4.1.1 agent/chat/stream（SSE）

请求体同 `agent/chat`；响应 `text/event-stream`，每帧 `event:` + `data: {json}`：

| 事件 | data | 说明 |
| --- | --- | --- |
| `meta` | `{mode,model,maxSteps}` | 流开始 |
| `reasoning` | `{delta}` | 思考过程增量（服务商返回 `reasoning_content` 时才有） |
| `content` | `{delta}` | 回答正文增量，用于逐字输出 |
| `step_start` | `{tool,args}` | 某个工具开始执行 |
| `reset_content` | `{}` | 本轮只是过程话（如「我先查一下」）且要调工具：清空已流出的正文 |
| `step` | `{tool,args,ok,ms,error?}` | 工具执行结束 |
| `done` | 完整结果 | 字段同 `agent/chat`（含 `answer/citations/steps/note`） |

- 客户端中途断开不影响服务端收尾；服务商不支持流式时，会在 `done` 里降级为
  `mode:"retrieval"` + `note`。
- `reasoning` 只是展示用的思考过程，不作为最终答案；最终答案以 `done.answer` 为准。

### 4.2 decision/solve

服务器端决策：先用 `question` 检索记忆证据，再让服务器 agent 的 LLM 从 `options` 里选一个。
**只返回结论，不写 `decisions/`**（需要留档走后台/内部流程）。

```json
{"question":"用哪个数据库？","options":["sqlite","pg"],
 "context":"单机、零运维","timeout":60}
```

| 字段 | 说明 |
| --- | --- |
| `question` | 必填；同时作为检索词与决策标题 |
| `options` | 字符串数组，或带 `label/text/value` 的对象；模型只会从这些标签里选 |
| `context` | 已知信息，拼进提示词 |
| `timeout` | 秒，缺省用服务器 agent 的超时 |

成功：

```json
{"ok":true,"selected":"sqlite","answer":"单机场景选 sqlite","rationale":"证据支持 sqlite",
 "confidence":0.8,"evidence":[{"uri":"...","type":"preference","title":"...","score":1.0}],
 "model":"<模型名>","searchMode":"keyword","spaceId":"sp_..."}
```

- 不返回 `id/uri/path`，也不产生 `decisions/*.md`。
- 模型没给出合法选项时 `selected` 为空字符串，`answer` 里仍有结论。
- 服务器 agent 未启用 / 未配 LLM → `400` + `{ok:false,message}`（`note` 提示先启用 agent）；
  LLM 调用失败 → `400` + `{ok:false,message}`。
- 只读 key 也可调用（不落库）；需要写决策记录请走后台 `POST /admin/api/decision/solve`。

### 4.3 capture

```json
{"sessionId":"s-1","turn":1,"cwd":"/data/ai/sg-mem","pwd":"/data/ai/sg-mem",
 "title":"会话标题","source":"dsh","server":"linux-dev",
 "occurredAt":"2026-12-15T16:51:40+08:00",
 "agent":{"id":"session-…","name":"lead","preset":"lead","kind":"primary",
          "parentSessionId":null,"delegationDepth":0},
 "client":{"name":"@dongasai/dsh-sg-mem-client","version":"0.6.6","host":"dsh"},
 "turnMeta":{"reason":"completed","durationMs":18000,"steps":2,
             "usage":{"inputTokens":1200,"outputTokens":300}},
 "messages":[{"id":"msg_…","seq":12,"role":"user","content":"你好","time":1765…}]}
```

- `sessionId` 必填；`messages` 非空数组；服务端按 `capture.maxMessageChars` 截断 + 脱敏，
  补 `chars/truncated/sha256`，按 `occurredAt` 在服务端时区分日。
- 新字段（`agent/client/model/turnMeta/occurredAt/…`）全部可选；缺 `agent` 时用
  `id=sessionId`、`name=source`、`kind=primary`。未知顶层字段进 `record.metadata`。
- 落盘：`user/<uid>/captures/<server>/<YYYY>/<MM>/<DD>/<agent>/<session>.jsonl` + 同名 `.meta.json`。
- 返回 `{"ok":true,"stored":1,"recordId":"cap_…","path":"user/<uid>/captures/linux-dev/2026/12/15/lead/s-1.jsonl","metaPath":"…meta.json","redacted":[],"spaceId":"sp_..."}`；
  `path/metaPath` 是相对空间根的路径（不泄漏本机 data_root）。
- 开启了 `capture.autoDistill` 时多带 `distilled:[{uri,title,type}]`；失败只写 `note`。
- 捕获关闭（`capture.enabled=false`）、缺 `sessionId` → `400` + `{ok:false,stored:0,note}`。
- 完整结构、文件级 meta 与 CLI 接入见 [`capture.md`](capture.md)。

### 4.4 不开放给客户端的能力

以下能力只在服务端内部或后台使用，client 域不提供接口（请求会返回 `404 not_found`）：

| 能力 | 为什么不在 client 域 | 现在怎么用 |
| --- | --- | --- |
| 写决策记录（原 `/api/v1/decisions`） | 决策档案是审计证据，写入路径必须唯一、可控 | 后台 `POST /admin/api/decision/solve` 或内部流程（client `decision/solve` 只返回结论） |
| 决策答案落库（原 `/api/v1/decision/answer`） | 内部用于记忆冲突处理，不属于客户端常规写入 | 当前无客户端入口；待冲突处理落地后由服务端内部调用 |
| 原文蒸馏（原 `/api/v1/distill`） | 会消耗服务端 LLM 额度，且需要审批/限额 | `capture.autoDistill` 自动蒸馏（写 self）；共享层走后台空间蒸馏 `POST /admin/api/spaces/{id}/distill` |

## 5. 错误、降级与 HTTP 状态

### 5.1 状态码与错误码

| HTTP | error | 场景 |
| --- | --- | --- |
| 400 | `invalid_argument` | 请求体非 JSON/非对象/超 1 MiB、`layer` 非法、参数类型错误 |
| 400 | `space_required` | 多空间 key 未指定空间 |
| 400 | —（只有 `message`） | 业务拒绝：同名已存在、`old` 未命中、`confirm` 缺失、空 `query/question`、决策不可共享、key 代删他人 self 等 |
| 401 | `unauthorized` | 缺 key / 无效 / 过期 / 撤销 / owner 禁用 / 无 grants |
| 403 | `forbidden` | 只读 key 写入、reader 写、改他人 self、删决策、共享 public/他人条目 |
| 404 | `space_not_found` | 指定空间不存在、未授权、已进回收站 |
| 404 | `entry_not_found` | edit/forget/share 目标不存在或不可见 |
| 404 | `skill_not_found` | 技能不存在、未发布，或无权看该层（self 只给本人） |
| 409 | `skill_corrupted` | 技能版本文件 hash 校验失败 |
| 409 | `space_not_writable` | 空间归档/迁移中，write 权限 key 的任何请求 |
| 409 | `quota_exceeded` | 空间记忆条数/容量超过配额（`memory/write`） |
| 404 | `not_found` | 未知路由 |
| 500 | `internal` | 未预期异常 |

- 路由内的业务失败统一由 `result_response` 转成 **HTTP 400**（`ok:false`），即使不放 `error` 字段。
- **已知不一致**：`memory/read` 捕获 `entry_not_found` 后返回 400；而 `edit/forget/share`
  让异常冒泡，返回 404。客户端请按「`ok:false` 为准，状态码为辅」处理。
- 空间解析/写权限错误发生在进入端点之前，按上表的 401/403/404/409 返回。

### 5.2 降级

| 场景 | 行为 |
| --- | --- |
| 向量未配置 / 端点失败 | search 照常返回关键词结果，`mode:"keyword"` + `note` |
| 服务器 agent 未启用 / 调用失败 | `memory/reflect` 返回 `mode:"retrieval"`、`answer:null` + `note`，仍带 `evidence` |
| 捕获关闭 | `ok:false` + `note`，不落盘 |
| 自动蒸馏失败 | capture 成功，多带 `note`，不影响捕获写入 |

## 6. 0.6.0 契约变化（含破坏性变更）

- client 凭证从「用户 token」改为「API key」（`sgm_...`）；旧 token 迁移后仍可用，但建议重新建 key。
- 记忆目录从 `users/<id>/` 变为 `spaces/<sid>/user/<id>/`，URI 带 `user/<uid>/` 或 `public/` 前缀。
- 多空间 key 必须显式带空间；不再存在「平台默认空间」。
- 所有记忆类响应带 `spaceId`。
- 新增（非破坏性）：写操作 `layer`（self/space）、`wiki` 类型、`memory/share`、`memory/recall`、`memory/soul` 端点；
  技能 `skills/search|read|list` 与 `recall` 的 `includeSkills` 扩展。
- 收紧（破坏性）：client 域撤下 `decisions`、`decision/answer`、`distill`，改由服务端决策/内部流程处理。

---

其他接口：MCP-HTTP 见 [mcp-http.md](mcp-http.md)；管理台见 [admin-api.md](admin-api.md)。
