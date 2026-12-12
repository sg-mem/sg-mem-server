# sg-mem 客户端 API（REST + MCP-HTTP）

> 面向客户端实现者（DSH 插件、CLI、MCP 客户端、自建集成）。
> 契约版本：`0.6.0`（`GET /health` 的 `version`）。
> 服务端布局见 [server.md](server.md)，管理台 API 见 [admin-api.md](admin-api.md)，
> 空间模型见 [design.md](design.md) 与 [`AiWork/记忆空间-规划1.md`](../AiWork/记忆空间-规划1.md)。

## 0. 一分钟接入

```bash
BASE=http://127.0.0.1:31799
KEY=sgm_key_xxx_xxx          # 后台「我的密钥」创建，创建时已授权空间
SPACE=sp_xxx                 # 多空间 key 必填；单空间 key 可省略

curl -s -H "authorization: Bearer $KEY" -H "x-sg-mem-space: $SPACE" \
  -H 'content-type: application/json' \
  -d '{"type":"preference","title":"回复用中文","content":"用户要求用中文沟通。","tags":["沟通"]}' \
  $BASE/api/v1/memory/write
```

- 除 `GET /health`、`GET /api/v1/spaces`、`GET /api/v1/space` 外，client 业务接口都是
  **`POST` + JSON 对象**。
- 统一响应信封：成功 `{"ok":true,...}`；失败 `{"ok":false,"error":"code","message":"..."}`。
- 响应里的 `spaceId` 表示这次操作实际落在哪个空间；客户端应断言它符合预期。

## 1. 鉴权与空间解析

### 1.1 key

- client API 与 `/mcp` 只认 **API key**：`Authorization: Bearer sgm_...`。
- key 属于某个用户；创建时必须显式授权一个或多个空间（`read` / `write`）。
- grants / 过期时间在创建后不可修改；轮换只换 secret，保留 grants。
- key 继承其 owner 在该空间的角色与 `memoryAccess`；key 自身不配层/范围。
- 登录 session **不能**调用 client API；key 也不能调用后台 API。

### 1.2 选择空间（只读请求头 / URL）

1. 请求头 `X-SG-MEM-Space: sp_...`；
2. URL 查询参数 `?space=sp_...`（MCP 用 `/mcp?space=sp_...`）；
3. 两者都没有时：
   - key 只关联 **1 个**空间 → 直接用该空间（唯一目标推导，不是默认空间）；
   - key 关联 **多个**空间 → `400 space_required`；
   - key 没有可用 grant（成员被移除等）→ `404 space_not_found`。

**不接受请求体指定空间**；服务端只信 key 的 grants，头只做选择。

### 1.3 记忆分层

| 层 | 目录 | 读 | 写 |
| --- | --- | --- | --- |
| `self` | `user/<user_id>/` | 本人；`all` 用户可读他人（只读） | 仅本人 |
| `space` | `public/` | 空间内所有成员 | `writer+` |

- 写请求参数 `layer: "self" | "space"`，默认 `self`；写入时服务端注入 `author/authorName`，客户端不能伪造。
- URI 相对空间根：`user/<uid>/memories/...`、`public/resources/notes/...`。
- 不可见条目统一 404 `entry_not_found`；已知空间权限不足 403。

## 2. 端点

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/health` | 公开轻量健康检查：`{ok,version}` |
| GET | `/api/v1/spaces` | 当前 key 可访问的空间（含 permission/role/memoryAccess/isCurrent） |
| GET | `/api/v1/space` | 当前解析到的空间（调试/自检） |
| POST | `/api/v1/memory/write` | 写一条记忆（`layer` 可选） |
| POST | `/api/v1/memory/read` | 按 uri 读全文 |
| POST | `/api/v1/memory/edit` | 精确字符串替换 |
| POST | `/api/v1/memory/search` | 关键词 + 可选向量融合 |
| POST | `/api/v1/memory/list` | 列表（不含正文） |
| POST | `/api/v1/memory/forget` | 删除（`confirm:true`；决策不可删） |
| POST | `/api/v1/memory/overview` | 按可见范围合成总览文本 |
| POST | `/api/v1/memory/share` | 把 self 条目**复制**到 public |
| POST | `/api/v1/memory/query` | 服务器端检索 +（可选）LLM 综合回答 |
| POST | `/api/v1/decisions` | 写决策记录（`layer` 可选） |
| POST | `/api/v1/decision/answer` | 决策答案落库（插件用） |
| POST | `/api/v1/capture` | 对话捕获上报（落到 `user/<uid>/captures/`） |
| POST | `/api/v1/distill` | 原文蒸馏为记忆条目 |
| POST | `/mcp?space=...` | MCP Streamable HTTP，8 个工具 |

## 3. 记忆接口

### 3.1 write

```http
POST /api/v1/memory/write
Authorization: Bearer sgm_...
X-SG-MEM-Space: sp_...

{"type":"preference","title":"回复用中文","content":"用户要求用中文沟通。",
 "tags":["沟通"],"layer":"self","confidence":0.9}
```

- `type`：`preference / entity / event / experience / note / resource`；`decision` 用决策接口。
- `note` 落 `resources/notes/`；同名默认拒绝，覆盖要 `overwrite: true`。
- 成功：

```json
{"ok":true,"uri":"user/u-123/memories/preferences/2026-12-12-xxx.md",
 "layer":"self","author":"u-123","created":true,"spaceId":"sp_..."}
```

### 3.2 read / edit / forget

```json
{"uri":"user/u-123/memories/preferences/2026-12-12-xxx.md"}
```

- read 返回 `{uri,type,title,tags,created,updated,source,confidence,links,content,layer,author,authorName,readOnly,spaceId}`。
- edit：`{uri, old, new, replaceAll?}`。
- forget：`{uri, confirm:true}`；key 不能代删他人 self 层；决策记录不可删。

### 3.3 search / list

```json
{"query":"中文","type":"preference","tags":["沟通"],"limit":8}
```

search 返回 `{ok,spaceId,mode,total,results:[{uri,type,title,tags,score,keywordScore?,vectorScore?,updated,snippet,layer,author,authorName}]}`。
`mode`：`keyword` / `hybrid`；向量失败会降级为关键词并带 `note`。

list：`{type?,layer?,author?,limit?,offset?}`，返回 `{total,offset,entries,counts,spaceId}`。

### 3.4 share（复制，不移动）

```http
POST /api/v1/memory/share
{"uri":"user/u-123/memories/experiences/xxx.md"}
→ {"ok":true,"uri":"public/memories/experiences/xxx-shared.md","source":"user/...","spaceId":"sp_..."}
```

- 原条目与 URI 不变；副本 `layer=space`，带 `copiedFrom / sharedBy / sharedAt / originUpdated`。
- 只有作者本人或空间 owner/admin 可共享；副本是快照，原条目后续修改不自动同步。

## 4. 决策 / 捕获 / 蒸馏

- 决策：`POST /api/v1/decisions`，字段同 `memory_store.write_decision`（`question/options/selected/answer/rationale/...`）。
- 决策答案：`POST /api/v1/decision/answer`。
- 捕获：`POST /api/v1/capture`，`{sessionId,messages:[{role,content,time}],turn?,cwd?,title?}`；
  服务端脱敏后写 `user/<uid>/captures/YYYY-MM-DD.jsonl`，每条带 `author`。
- 蒸馏：`POST /api/v1/distill`，`{text,source?,max?,layer?}`；需要 llm 配置，失败不影响捕获。

## 5. MCP

- URL：`POST /mcp?space=sp_...` 或请求头 `X-SG-MEM-Space`。
- 鉴权同上（Bearer key）。
- 工具（8 个）：`memory_search`、`memory_read`、`memory_list`、`memory_write`、
  `memory_edit`、`memory_forget`、`memory_query`、`decision_answer`。
- 写工具在只读 key 下返回 `isError: true`；多关联 key 未指定 space 时 HTTP 400 `space_required`。
- 工具参数不包含 `space`；空间由 URL/头决定，避免模型选错库。

## 6. 错误码

| HTTP | error | 场景 |
| --- | --- | --- |
| 401 | `unauthorized` | 缺 key / 无效 / 过期 / 撤销 / owner 禁用 |
| 403 | `forbidden` | 只读 key 写入、reader 写、改他人 self、代删无权限 |
| 404 | `space_not_found` | 空间不存在、未授权、已进回收站 |
| 404 | `entry_not_found` | 条目不存在或不可见 |
| 400 | `space_required` | 多空间 key 未指定空间 |
| 409 | `space_not_writable` | 空间归档/迁移中且写操作 |
| 400 | `invalid_argument` | 参数非法（layer/type/confirm 等） |

## 7. 破坏性变更（0.6.0）

- client 凭证从「用户 token」改为「API key」；旧 token 迁移后仍可用，但建议重新建 key。
- 记忆目录从 `users/<id>/` 变为 `spaces/<sid>/user/<id>/`，URI 带 `user/<uid>/` 或 `public/` 前缀。
- 多空间 key 必须显式带空间；不再存在「平台默认空间」。
- 所有响应带 `spaceId`。
