# sg-mem 管理台 API（admin）

> 面向管理台页面与运维脚本。契约版本 `0.6.0`。
> client API 见 [client-api.md](client-api.md)；MCP-HTTP 见 [mcp-http.md](mcp-http.md)；数据布局见 [server.md](server.md)；
> 空间模型见 [design.md](design.md)。

## 0. 鉴权

- 除 `bootstrap/status`、`auth/session`、`auth/login` 外，全部需要登录 session。
- 登录：`POST /admin/api/auth/login`，**任意 active 用户**（不再只限管理员）。
  返回 `{ok,user,token,expiresAt}`，并设置 `sg_mem_admin` Cookie
  （HttpOnly / SameSite=Strict / Path=/，HTTPS 下带 Secure，默认 8h；重启失效）。
  同一 (客户端地址, 用户名) 5 次失败后 5 分钟内返回 429 `too_many_attempts`。
- 也接受 `Authorization: Bearer <session token>`（运维脚本）。
- 密码只保存 PBKDF2-HMAC-SHA256 + 随机 salt；旧版裸 SHA-256 在成功登录时自动升级。
  修改自己密码必须提供 `oldPassword`；密码变更/管理员重置密码后，该用户的其他会话立即失效。
- 系统接口（用户、配置、回收站、审计、运维）要求 `users.role=admin`，否则 403。
- 空间接口按成员关系判断；系统管理员直接放行。
- client key 不能调用后台 API；session 不能调用 client API。

## 1. 端点速查

### 初始化 / 会话

| 方法 | 路径 | 范围 | 说明 |
| --- | --- | --- | --- |
| GET | `/admin/api/bootstrap/status` | 公开 | `{hasAdmin,setupCompleted}` |
| POST | `/admin/api/bootstrap/init-admin` | 严格回环 | 首次建管理员 + 初始空间；仅 127.0.0.0/8、::1 可调用 |
| POST | `/admin/api/auth/login` | 公开 | 任意 active 用户 |
| POST | `/admin/api/auth/logout` | 本人 | 注销 |
| GET | `/admin/api/auth/session` | 公开 | `{hasAdmin,setupCompleted,user|null,expiresAt}` |
| GET | `/admin/api/me` | 本人 | 资料、是否系统管理员、我的空间、key 数 |
| PATCH | `/admin/api/me/nickname` | 本人 | `{nickname}`：修改昵称（空串回退用户名）；用户名不可修改 |
| POST | `/admin/api/me/password` | 本人 | `{oldPassword,password}`：必须校验当前密码；其他会话立即撤销；不影响 key |
| PATCH | `/admin/api/me/locale` | 本人 | `{locale}`：`zh-CN`/`zh-TW`/`en-US`/`hi-IN`/`es-ES`/`fr-FR`；写入 `users.locale`，会话与 `/me` 回传 `user.locale` |

### 空间 / 成员

| 方法 | 路径 | 范围 | 说明 |
| --- | --- | --- | --- |
| GET | `/admin/api/spaces?view=mine\|all&status=&q=` | 本人 | 普通用户强制 mine；管理员可 all |
| POST | `/admin/api/spaces` | 本人 | `{name}`；管理员可带 `ownerUserId` |
| GET | `/admin/api/spaces/{id}` | 成员 | 详情 + 设置 + 统计 + 成员数 |
| PATCH | `/admin/api/spaces/{id}` | owner/admin | `{name?,settings?,status?}`；存储字段拒绝；`settings.language` 为空间内容语言（`auto` 或受支持 locale） |
| DELETE | `/admin/api/spaces/{id}` | owner/系统管理员 | `{confirm:空间名\|"DELETE"}` → 回收站 |
| GET | `/admin/api/spaces/{id}/members` | 成员 | 成员列表（含 `name` 用户名与 `nickname` 昵称） |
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

### 空间内容（只读）

| 方法 | 路径 | 范围 | 说明 |
| --- | --- | --- | --- |
| GET | `/admin/api/spaces/{id}/contents/real/files?path=&limit=` | owner/admin/系统管理员 | 空间目录真实文件树（相对路径；含目录/文件/大小/修改时间；`limit` 默认 5000） |
| GET | `/admin/api/spaces/{id}/contents/real/file?path=` | owner/admin/系统管理员 | 读取真实文件正文（UTF-8，最多 256 KiB；二进制只返回元信息） |
| POST | `/admin/api/spaces/{id}/contents/virtual/tree` | 成员（默认自己）；owner/admin 可传 `{userId}` 切换 | 个人视角虚拟文件树：只列出该成员可见的 `user/<username>/` 与 `public/` 库 |
| POST | `/admin/api/spaces/{id}/contents/virtual/file` | 同上 | 读取个人视角下可见的虚拟文件（`{userId?, path}`） |
| GET | `/admin/api/spaces/{id}/contents/database?limit=` | owner/admin/系统管理员 | 当前空间在 `runtime.db` 中的记录快照（`space` / `members` / `users` / `api_keys` / `grants` / `audit` / `llm` / `embed` / `skill_usage` / `agent_sessions` / `agent_messages`） |

- 真实文件与数据库内容只对空间 owner/admin（含系统管理员）开放；虚拟文件按目标成员自己的
  `role` / `memoryAccess` 构造可见库，普通成员只能看自己的视角。所有路径都做跨目录校验，不跟随符号链接读文件。
- 数据库快照**不返回** `password_hash` / `key_hash` / `key_secret`；`api_keys` 只给 `key_hint`。
- 单文件预览上限 256 KiB；树默认最多 5000 条；日志类表默认返回最近 100 行（可按 `limit` 调整，最大 500）。

### 空间规则

| 方法 | 路径 | 范围 | 说明 |
| --- | --- | --- | --- |
| GET | `/admin/api/spaces/{id}/rules` | 成员 | `experience/wiki/distill` + sha256 |
| GET | `/admin/api/spaces/{id}/rules/{name}` | 成员 | 正文 |
| PUT | `/admin/api/spaces/{id}/rules/{name}` | owner/admin | `{content}`；旧版本存 `state/rule_history/` |
| GET | `/admin/api/spaces/{id}/rules/{name}/history` | owner/admin | 历史版本列表 |

### 技能（skills）

| 方法 | 路径 | 范围 | 说明 |
| --- | --- | --- | --- |
| GET | `/admin/api/spaces/{id}/skills?layer=all\|self\|space&userId=&status=&q=&limit=&offset=` | 成员读；草稿按层 | 技能列表（含未发布，仅审核人可见） |
| GET | `/admin/api/spaces/{id}/skills/{layer}/{name}?userId=` | 按层 | 详情 + 版本 + 正文 + 证据 + 使用统计 + 审核记录 |
| GET | `/admin/api/spaces/{id}/skills/{layer}/{name}/versions/{version}` | 按层 | 指定版本正文 |
| PUT | `/admin/api/spaces/{id}/skills/{layer}/{name}/versions/{version}` | 审核人 | 编辑草稿/待审核；`{title?,description?,tags?,content?,expectedUpdated}` |
| POST | `…/versions/{version}/submit` | 审核人 | 提交审核（跑质量门） |
| POST | `…/versions/{version}/publish` | 审核人 | 发布，旧 published 归档 |
| POST | `…/versions/{version}/reject` | 审核人 | `{reason}` 驳回 |
| POST | `/admin/api/spaces/{id}/skills/{layer}/{name}/rollback` | 审核人 | `{toVersion, reason}`，生成新版本 |
| POST | `/admin/api/spaces/{id}/skills/{layer}/{name}/archive` | 审核人/管理者 | `{reason}` 归档；个人层管理者可强制 |
| POST | `/admin/api/spaces/{id}/skills/crystallize` | space：owner/admin；self：本人 | `{layer, userId?, dryRun?}` |
| POST | `/admin/api/spaces/{id}/skills/merge` | 同层审核人 | 合并草稿（只产草稿，不改源） |
| POST | `/admin/api/spaces/{id}/skills/split` | 同层审核人 | 拆分草稿（只产草稿，不改源） |
| GET/PATCH | `/admin/api/spaces/{id}/skills/settings` | 读=成员；写=owner/admin | 结晶设置 |
| GET | `/admin/api/spaces/{id}/skills/{layer}/{name}/export?version=` | space=成员；self=本人 | 导出 `SKILL.md` |

- 团队层读=成员、写/审核/合并/拆分=owner/admin；个人层本人全权，owner/admin 只能看已发布、
  强制归档，不能代发/编辑/导出。
- 合并/拆分只创建草稿：不自动发布、不改源技能；发布后由审核人手动归档源。
- 审计：`skill.crystallize / draft.create / draft.update / submit / publish / reject / rollback /
  archive / archive.force / merge / split / verify_failed`。
- 合同细节见 [skill.md](skill.md)。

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
| GET | `/admin/api/keys?spaceId=&status=` | 本人 | 只列出当前登录用户自己的 key；不再支持 `view=all`/`userId`，系统管理员也不会看到他人 key |
| POST | `/admin/api/keys` | 本人 | `{name,grants:[{spaceId,permission}],expiresAt?}`；**至少 1 个 grant**；只能为自己创建，传不同 `ownerUserId` → 403 |
| PATCH | `/admin/api/keys/{id}` | 本人 | 改 `name` / `grants`；过期时间不可改 → 409 `key_expires_locked`；他人 key → 404 |
| POST | `/admin/api/keys/{id}/rotate` | 本人 | 换 secret，保留 grants/expiry；他人 key → 404 |
| POST | `/admin/api/keys/{id}/reveal` | 本人 | 返回明文 secret（记审计 `key.reveal`）；已撤销 409；旧 key 未存明文 409 `key_secret_unavailable`；他人 key → 404 |
| POST | `/admin/api/keys/{id}/revoke` | 本人 | 撤销；他人 key → 404 |

> key 严格按归属用户隔离：包括系统管理员在内，任何后台接口都不能列出、查看明文、轮换、撤销或修改他人的 key，也不能代他人创建 key。

### 用户（系统管理员）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/admin/api/users` | 列表（含 nickname/spaceCount/keyCount/status） |
| POST | `/admin/api/users` | `{name,nickname?,role,password?}`：`name` 唯一且不可修改；`nickname` 可空（回退用户名）→ 密码 + 初始空间 |
| PATCH | `/admin/api/users/{id}` | `{nickname?, status?:active\|disabled, role?}`；传不同 `name` 返回 400 |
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
- secret 可随时在「我的密钥」列表点「查看密钥」获取（`reveal`），不再是一次性展示；
  `GET /admin/api/keys` 本身不返回明文。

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
  - `embed_calls` 存元信息 + 本次输入文本与维度（各截断 20k 字符，不含 key），
    可在运行观测展开详情；
- 单表保留最近 5000 条，超出按 id 截断；`scope` 取值 `distill / agent / decision / soul / search`；
- 在途计数是进程内数字，重启归零；队列快照按 5 秒缓存。

## 3. 错误码

> 接口语言：`?lang=` / `Accept-Language`（`zh-CN`、`zh-TW`、`en-US`、`hi-IN`、`es-ES`、`fr-FR`）；错误 `message` 按目录渲染，未知错误码回退调用方原文。`?lang=` 优先于请求头。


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
