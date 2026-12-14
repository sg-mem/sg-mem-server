# sg-mem 管理台 API（admin）

> 面向管理台页面与运维脚本。契约版本 `0.6.0`。
> client API 见 [client-api.md](client-api.md)；MCP-HTTP 见 [mcp-http.md](mcp-http.md)；数据布局见 [server.md](server.md)；
> 空间模型见 [design.md](design.md)。

## 0. 鉴权

- 除 `bootstrap/status`、`auth/session`、`auth/login` 外，全部需要登录 session。
- 登录：`POST /admin/api/auth/login`，**任意 active 用户**（不再只限管理员）。
  返回 `{ok,user,token,expiresAt}`，并设置 `sg_mem_admin` Cookie
  （HttpOnly / SameSite=Strict，默认 8h；重启失效）。
- 也接受 `Authorization: Bearer <session token>`（运维脚本）。
- 系统接口（用户、配置、回收站、审计、运维）要求 `users.role=admin`，否则 403。
- 空间接口按成员关系判断；系统管理员直接放行。
- client key 不能调用后台 API；session 不能调用 client API。

## 1. 端点速查

### 初始化 / 会话

| 方法 | 路径 | 范围 | 说明 |
| --- | --- | --- | --- |
| GET | `/admin/api/bootstrap/status` | 公开 | `{hasAdmin,setupCompleted}` |
| POST | `/admin/api/bootstrap/init-admin` | 回环 | 首次建管理员 + 初始空间 |
| POST | `/admin/api/auth/login` | 公开 | 任意 active 用户 |
| POST | `/admin/api/auth/logout` | 本人 | 注销 |
| GET | `/admin/api/auth/session` | 公开 | `{hasAdmin,setupCompleted,user|null,expiresAt}` |
| GET | `/admin/api/me` | 本人 | 资料、是否系统管理员、我的空间、key 数 |
| POST | `/admin/api/me/password` | 本人 | `{oldPassword?,password}`；不影响 key |

### 空间 / 成员

| 方法 | 路径 | 范围 | 说明 |
| --- | --- | --- | --- |
| GET | `/admin/api/spaces?view=mine\|all&status=&q=` | 本人 | 普通用户强制 mine；管理员可 all |
| POST | `/admin/api/spaces` | 本人 | `{name}`；管理员可带 `ownerUserId` |
| GET | `/admin/api/spaces/{id}` | 成员 | 详情 + 设置 + 统计 + 成员数 |
| PATCH | `/admin/api/spaces/{id}` | owner/admin | `{name?,settings?,status?}`；存储字段拒绝 |
| DELETE | `/admin/api/spaces/{id}` | owner/系统管理员 | `{confirm:空间名\|"DELETE"}` → 回收站 |
| GET | `/admin/api/spaces/{id}/members` | 成员 | 成员列表 |
| POST | `/admin/api/spaces/{id}/members` | owner/admin | `{userId\|name, role, memoryAccess}` |
| PATCH | `/admin/api/spaces/{id}/members/{userId}` | owner/admin | `{role?,memoryAccess?}`；owner 不可直改 |
| DELETE | `/admin/api/spaces/{id}/members/{userId}` | owner/admin | 撤销该用户 key 在本空间的 grant |
| POST | `/admin/api/spaces/{id}/transfer` | owner/系统管理员 | `{userId}` |
| GET | `/admin/api/spaces/{id}/stats` | 成员 | 条目/字节/文件/成员/捕获 |
| POST | `/admin/api/spaces/{id}/storage/validate` | 系统管理员 | `{path}` 预检 |
| POST | `/admin/api/spaces/{id}/storage/migrate` | 系统管理员 | `{path}` 复制→切指针→旧目录归档 |
| GET | `/admin/api/trash` | 系统管理员 | 回收站列表 + 配置 |
| POST | `/admin/api/trash/{id}/restore` | 系统管理员 | 恢复目录与状态 |
| POST | `/admin/api/trash/{id}/purge` | 系统管理员 | `{confirm:true}` 物理删除（含空间目录、备份与 agent 会话） |

### 空间规则

| 方法 | 路径 | 范围 | 说明 |
| --- | --- | --- | --- |
| GET | `/admin/api/spaces/{id}/rules` | 成员 | `experience/wiki/distill` + sha256 |
| GET | `/admin/api/spaces/{id}/rules/{name}` | 成员 | 正文 |
| PUT | `/admin/api/spaces/{id}/rules/{name}` | owner/admin | `{content}`；旧版本存 `state/rule_history/` |
| GET | `/admin/api/spaces/{id}/rules/{name}/history` | owner/admin | 历史版本列表 |

### 人物画像（soul）

| 方法 | 路径 | 范围 | 说明 |
| --- | --- | --- | --- |
| GET | `/admin/api/spaces/{id}/soul?layer=self\|space&userId=` | 成员 | 画像 + `canEdit`；`self` 默认本人，owner/admin 可带 `userId` 看他人 |
| PUT | `/admin/api/spaces/{id}/soul` | self：本人 `write`；space：owner/admin | `{content,layer?,userId?,mode?,expectedUpdated?}` |
| GET | `/admin/api/spaces/{id}/soul/history?layer=&userId=` | 成员 | 版本列表（最近 20 版） |
| GET | `/admin/api/spaces/{id}/soul/history/{name}?layer=&userId=` | 成员 | 版本正文 |
| POST | `/admin/api/spaces/{id}/soul/rollback` | 同 PUT | `{name,layer?,userId?,expectedUpdated?}` |

- `mode`：`replace`（默认，直接覆盖；空 `content` 清空）/ `merge`（服务器 agent 合并）。
- `expectedUpdated`：期望的 `soul.updated`；不一致返回 `409 conflict`（乐观锁）。
- `layer=space` 只允许 owner/admin 编辑；普通成员可读。`layer=self` 编辑他人需 owner/admin。
- 审计 `space.soul.replace` / `space.soul.merge` / `space.soul.rollback`，`target=layer:userId`。
- 每次写入前把旧稿存到 `<space_dir>/.state/soul_history/<layer>-<userId>/`，保留最近 20 版；
  rollback 也走同一路径。
- 同一层画像的读-改-写有进程内串行锁（合并/覆盖/回滚共用），避免并发丢更新。
- 画像是静态性格/语气，不是记忆；不进入检索/蒸馏/`MEMORY.md`。

### 密钥

| 方法 | 路径 | 范围 | 说明 |
| --- | --- | --- | --- |
| GET | `/admin/api/keys?view=mine\|all&spaceId=&status=` | 本人 | 普通用户只看自己的 |
| POST | `/admin/api/keys` | 本人 | `{name,grants:[{spaceId,permission}],expiresAt?}`；**至少 1 个 grant** |
| PATCH | `/admin/api/keys/{id}` | 本人 | 改 `name` / `grants`；过期时间不可改 → 409 `key_expires_locked` |
| POST | `/admin/api/keys/{id}/rotate` | 本人 | 换 secret，保留 grants/expiry |
| POST | `/admin/api/keys/{id}/revoke` | 本人 | 撤销 |

### 用户（系统管理员）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/admin/api/users` | 列表（含 spaceCount/keyCount/status） |
| POST | `/admin/api/users` | `{name,role,password?}` → 密码 + 初始空间 |
| PATCH | `/admin/api/users/{id}` | `{status?:active\|disabled, role?}` |
| POST | `/admin/api/users/{id}/password` | `{password}` |
| DELETE | `/admin/api/users/{id}` | 仍是空间 owner 时 409 |

### 系统 / 记忆 / 运维

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET/POST | `/admin/api/config` | 系统配置读写（多服务商/默认值/回收站/空间策略） |
| GET | `/admin/api/spaces/{id}/providers` | 空间可用/生效服务商（成员可读） |
| PUT | `/admin/api/spaces/{id}/providers/policy` | 系统管理员设置空间可用服务商 id 列表 |
| PATCH | `/admin/api/spaces/{id}/providers/active` | 空间 owner/admin 选择生效服务商 |
| POST | `/admin/api/config/probe` | `{kind:embedding\|llm\|agent\|storage}` |
| GET | `/admin/api/embedding`、POST `…/download`、`…/remove` | 本地模型 |
| POST | `/admin/api/restart` | 重启进程 |
| GET | `/admin/api/current-space` | 当前空间（按头/参数或唯一空间） |
| POST | `/admin/api/memory/search\|list\|read\|edit\|forget\|share\|overview\|tree` | 当前空间记忆 |
| POST | `/admin/api/decision/solve` | 服务端 agent 决策 |
| POST | `/admin/api/agent/chat`、`/admin/api/agent/chat/stream` | Agent Bot（工具循环；stream 为 SSE） |
| GET/POST/PATCH/DELETE | `/admin/api/agent/sessions…` | 会话列表（`q/limit/offset`）/新建/改名/删除；`…/{id}/messages` 读消息、`…/{id}/truncate` 回滚尾部 |
| GET | `/admin/api/health`、`/admin/api/stats`、`/admin/api/audit` | 运行数据 |
| GET | `/admin/api/observability/summary\|llm\|embed\|queues` | 运行观测：LLM/嵌入日志、调度与待审批队列（系统管理员） |
| GET | `/admin/api/observability/llm/{id}` | 单条 LLM 调用：请求 messages / 返回内容 / token 用量（截断 20k 字符） |

> 记忆类接口的「当前空间」：请求头 `X-SG-MEM-Space` 或 `?space=`；都没有时，如果用户只属于
> 1 个空间就自动用它，属于多个返回 400 `space_required`（前端空间选择器负责带）。
>
> 空间 `settings.retrieval`（`mode` / `topK` / `minScore` / `keywordWeight` / `vectorWeight`）
> 已作用于 `memory/search` 和 agent 的 `memory_search`：`topK` 是未显式传 `limit` 时的默认条数。
> `settings.quota`（`maxEntries` / `maxBytes`）已生效：写入前按空间全量统计校验，超限返回
> 409 `quota_exceeded`。
> `settings.memory.redactSecrets` / `maxEntryBytes` 已生效：写入时脱敏常见密钥、单条正文超限
> 返回 400 `entry_too_large`。
> `settings.backup.enabled` / `keep` 已生效：空间可手动备份/恢复，保留最近 `keep` 份，
> 恢复前会自动再做一次安全备份。
> `settings.distill.model` 作为蒸馏模型缺省值（`run_distill` 请求里的 `model` 优先）。

## 2. 关键示例

### 建空间

```http
POST /admin/api/spaces
{"name":"红警复刻"}
→ 200 {"ok":true,"space":{"id":"sp_9c1e...","name":"红警复刻","role":"owner",
                          "memoryAccess":"all","storageMode":"managed",
                          "storagePath":"spaces/sp_9c1e...","canWrite":true,"canManage":true}}
```

### 多服务商

系统配置 `providers.embedding[]` / `providers.llm[]`（可多个，`enabled` 控制是否可用）+ `providerDefaults`。
API key/明文只写不读：返回 `hasApiKey`，编辑时留空表示保留原 key。

```http
PUT /admin/api/spaces/sp_9c1e.../providers/policy
{"embedding":["emb_local"],"llm":["llm_deepseek"]}
→ 200 {"ok":true,"available":{"embedding":[...],"llm":[...]},"active":{...}}
```

- 策略为空 = 允许全部已启用服务商；
- 空间只能选择 `available` 里的 id，越界返回 403；
- 生效顺序：空间 `settings.providers.<kind>.active` → 系统默认 → 可用列表第一个。

### 建 key

```http
POST /admin/api/keys
{"name":"DSH-Windows",
 "grants":[{"spaceId":"sp_9c1e...","permission":"write"},
           {"spaceId":"sp_team01","permission":"read"}]}
→ 200 {"ok":true,"token":"sgm_key_ab12..._...","key":{"id":"key_...","hint":"sgm_key_ab12..."}}
```

- 不传 grants → 400 `grants_required`。
- permission=write 但你在该空间是 reader → 403。
- 创建后可改 grants（按 owner 角色重新校验）；过期时间不可改（409 `key_expires_locked`）。

### 删除空间（进回收站）

```http
DELETE /admin/api/spaces/sp_9c1e...
{"confirm":"红警复刻"}
→ {"ok":true,"id":"sp_9c1e...","trashedTo":"trash/spaces/sp_9c1e...-20261212173000"}
```

恢复不恢复 key 授权（按「授权不可后配置」规则，需重新建 key）。

### 规则

```http
PUT /admin/api/spaces/sp_9c1e.../rules/experience
{"content":"# 经验条目模板…"}
→ {"ok":true,"rule":{"name":"experience","sha256":"...","bytes":1234}}
```

### 运行观测

```http
GET /admin/api/observability/summary?hours=24
→ {"ok":true,"llm":{"total":12,"errors":1,"avgMs":820,"lastTs":"…"},
   "embed":{"total":40,"errors":0,"avgMs":9,"lastTs":"…"},
   "inflight":{"llm":0,"embed":1}}

GET /admin/api/observability/llm?limit=100&status=error&scope=distill&spaceId=sp_9c1e...
→ {"ok":true,"calls":[{"ts":"…","scope":"distill","spaceId":"sp_9c1e…",
   "model":"deepseek-chat","status":"error","httpStatus":500,"durationMs":230,
   "promptChars":1200,"outputChars":0,"params":{"temperature":0.7},"error":"LLM 接口 500：…",
   "hasPayload":true,"promptTokens":1586,"completionTokens":436}]}

GET /admin/api/observability/llm/42
→ {"ok":true,"call":{"id":42,"scope":"agent","spaceId":"sp_9c1e…","model":"…",
   "request":{"messages":[{"role":"user","content":"…"}],"tools":[…],"model":"…"},
   "response":{"content":"…","reasoning":"…","tool_calls":[…]}}}

GET /admin/api/observability/queues
→ {"ok":true,"scheduler":{"enabled":true,"intervalSeconds":60,"lastTick":"…","lastError":null},
   "inflight":{"llm":0,"embed":0},
   "spaces":[{"spaceId":"sp_9c1e…","schedule":"0 3 * * *","lastRun":"2026-12-13T03:00",
              "nextRun":"2026-12-14T03:00","pendingDrafts":2,"autoPublishHours":24}],
   "downloads":[{"modelId":"bge-m3","state":"downloading","done":123,"total":586778000}]}
```

- 日志落 `runtime.db`：
  - `llm_calls` 存元信息 + 请求/返回内容（各截断 20k 字符，不含 key），可在运行观测展开详情；
  - `embed_calls` **只存元信息**（模型、耗时、条数、字符数、维度、状态、错误摘要），
    不保存被嵌入的文本，因此没有内容详情；
- 单表保留最近 5000 条，超出按 id 截断；`scope` 取值 `distill / agent / decision / soul / search`；
- 在途计数是进程内数字，重启归零；队列快照按 5 秒缓存。

## 3. 错误码

| HTTP | error | 场景 |
| --- | --- | --- |
| 401 | `unauthorized` | 未登录 / session 过期 |
| 403 | `forbidden` | 非系统管理员调系统接口；非 owner/admin 管理空间 |
| 404 | `space_not_found` | 不是成员 / 空间已删 |
| 400 | `space_required` | 属于多个空间但未指定当前空间 |
| 400 | `grants_required` | 建 key 未关联空间 |
| 409 | `key_expires_locked` | 尝试改 key 过期时间 |
| 409 | `space_limit_reached` | 超过 `spaces.maxPerUser`（0=不限） |
| 409 | `quota_exceeded` | 空间记忆条数/容量超过 `settings.quota` |
| 400 | `invalid_storage_path` | 路径绝对/越界/保留/嵌套 |
| 409 | `trash_disabled` | 回收站关闭时删除空间 |
| 400 | `invalid_memory_access` | owner/admin 试图设 self |
