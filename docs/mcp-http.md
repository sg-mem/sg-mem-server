# sg-mem MCP-HTTP

> 面向 MCP 客户端与集成方（Claude Desktop 类客户端、DSH 之外的 agent、自建 MCP 调用）。
> 契约版本：`0.6.0`（与服务 REST 同期；`GET /health` 的 `version`）。
> 本文只覆盖 `POST /mcp`。REST 契约见 [client-api.md](client-api.md)；
> 管理台 API 见 [admin-api.md](admin-api.md)；服务端布局见 [server.md](server.md)。

## 0. 一分钟接入

```bash
BASE=http://127.0.0.1:31799
KEY=sgm_xxx_xxx
SPACE=sp_xxx                 # 多空间 key 必填；单空间 key 可省略

curl -s -X POST "$BASE/mcp?space=$SPACE" \
  -H "authorization: Bearer $KEY" \
  -H 'content-type: application/json' \
  -H 'accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

MCP 客户端配置：

```json
{"mcpServers":{"sg-mem":{"type":"http","url":"http://127.0.0.1:31799/mcp",
  "headers":{"Authorization":"Bearer sgm_xxx"}}}}
```

- 工具结果在 `result.content[0].text`（JSON 字符串）；`result.structuredContent.result` 是同一字符串。
- 该端点**无会话状态**：每次请求独立，不返回 `Mcp-Session-Id`。

## 1. 端点与传输

- 路径：`POST /mcp`（`/mcp/` 同样可用；服务端会把 `/mcp` 重写到 `/mcp/`）。
- 实现：官方 MCP Python SDK 的 `FastMCP`，Streamable HTTP，`stateless_http=True`、`json_response=True`。
- 响应格式：`application/json`（不是 SSE 流）；客户端**不会**在 POST 响应里收到事件流。
- 通知（没有 `id` 的 JSON-RPC 消息）→ `202`，空响应体。
- 不支持 JSON-RPC 批量数组（会返回 `-32602`）。
- `GET /mcp` 会建立 standalone SSE 流；无状态模式下没有服务端主动消息，**客户端不要依赖 GET**。
- `DELETE /mcp` → `405`（`Method Not Allowed: Session termination not supported`）。

请求头要求：

| 头 | 要求 | 不满足时 |
| --- | --- | --- |
| `Content-Type` | `application/json` | `400` 纯文本 `Invalid Content-Type header` |
| `Accept` | 至少包含 `application/json`（`text/event-stream` 可带） | `406` + JSON-RPC `-32600` `Not Acceptable: Client must accept application/json` |
| `Authorization` | `Bearer <API key>` | `401` + `{ok:false,error:"unauthorized",message}`（非 JSON-RPC 信封） |

## 2. 鉴权与空间选择

鉴权在 MCP SDK 之前由 app middleware 完成，因此凭证/空间错误返回的是服务端 REST 风格错误体，
不是 JSON-RPC error。

- 只认 **API key**：`Authorization: Bearer sgm_...`；管理台 session token 不能调用 `/mcp`。
- 空间选择与 REST 相同：
  1. 请求头 `X-SG-MEM-Space: sp_...`（兼容 `X-SG-MEM-Space-Id`）；
  2. URL 查询参数 `?space=sp_...`；
  3. 都没有时：key 只关联 1 个空间 → 用它；关联多个 → `400 space_required`。
- 其他解析错误：
  - 显式空间不在 grants / 空间不存在/已回收站 → `404 space_not_found`；
  - key permission 为 `write` 但空间非 `active` → `409 space_not_writable`（该 key 的所有请求）；
  - key permission 为 `write` 但 owner 角色是 `reader` → `403 forbidden`；
  - key 无 grants（成员被移除等）→ `401 unauthorized`。
- **工具参数里没有 `space`**；空间只由 URL/请求头决定，避免模型选错库。

多空间 key 未指定空间时：

```text
HTTP 400
{"ok":false,"error":"space_required","message":"这把 key 关联了多个空间，请用 X-SG-MEM-Space 或 ?space= 指定本次操作的空间"}
```

## 3. 工具清单

共 **11 个**工具（定义在 `server/mcp/sdk.py`；`server/mcp/http.py` 只负责工具执行）：

| 工具 | 必填参数 | 可选参数 | 说明 |
| --- | --- | --- | --- |
| `memory_search` | `query` | `type`、`tags`、`limit` | 关键词 + 可选向量融合检索 |
| `memory_read` | `uri` | — | 按 uri 读一条记忆 |
| `memory_list` | — | `type`、`limit`、`offset` | 列出条目（不含正文） |
| `memory_write` | `type`、`title`、`content` | `tags`、`id`、`confidence`、`overwrite` | 写一条记忆；同名默认拒绝 |
| `memory_edit` | `uri`、`old`、`new` | `replaceAll` | 精确字符串替换 |
| `memory_forget` | `uri`、`confirm` | — | 删除；`confirm:true` 才执行 |
| `memory_agent` | `message` | `history`、`maxSteps` | 服务器端 agent 工具循环；返回 steps/citations |
| `memory_reflect` | `question` | `limit`、`type` | 服务器端召回；未启用 LLM 时降级检索 |
| `skill_search` | `query` | `layer`、`tags`、`limit` | 检索已发布技能（团队 + 本人个人技能） |
| `skill_read` | `name` | `layer` | 读一条已发布技能；`layer` 省略时 self 优先 |
| `skill_list` | — | `layer`、`limit`、`offset`、`tag` | 列出已发布技能 |

要点：

- 记忆工具的参数语义与 REST 同名端点一致（见 [client-api.md](client-api.md) §3、§4），但**记忆写工具没有**
  `layer` 参数：MCP 写入固定落当前用户的 `self` 层，无法通过 MCP 写 `public/`；写工具也不暴露 `links/source`。
- `skill_*` 只读已发布：`layer=all`（默认，本人 self + 空间 space）/ `self` / `space`；self 只返回
  key 所属用户自己的。没有技能写/发布工具。
- 写工具在只读 key 下不执行，直接返回工具错误（`isError:true`，文本
  `Error executing tool memory_write: {"ok":false,"error":"forbidden",...}`）。
- `memory_list` 默认 20 条、上限 100；`memory_search` 默认 8 条、上限 50（与 REST 一致）。
- 工具返回体里**没有 `spaceId`**（与 REST 不同），多空间客户端无法从响应断言落点。
- 决策记录/答案/蒸馏**不开放给 MCP 客户端**：`decision_answer` 已撤下，MCP 只做记忆读写与召回。

## 4. 调用与错误

### 4.1 协议方法

- `initialize`：协商协议版本；无状态实现不强制先 initialize（直接 `tools/list` 也可用），
  但标准客户端仍应握手。支持 `2024-11-05 / 2025-03-26 / 2025-06-18 / 2025-11-25`；
  客户端请求不认识的版本时回退服务端最新（当前 `2025-11-25`）。
- `serverInfo`：`{"name":"sg-mem","version":"<MCP SDK 版本>"}`（不是 sg-mem 自身版本；当前 SDK `1.30.0`）。
- `capabilities`：`tools`（另有 SDK 默认的 `prompts` / `resources`，本服务未注册实际内容）。
- `ping`：返回 `{}`。
- `tools/list`：返回 8 个工具及 SDK 生成的 `inputSchema` / `outputSchema`。
- `tools/call`：执行工具；业务失败也走 `result`（`isError:true`），HTTP 仍为 200。

```json
// 请求：写一条记忆
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{
  "name":"memory_write","arguments":{"type":"note","title":"MCP 写入","content":"来自 /mcp"}}}

// 响应
{"jsonrpc":"2.0","id":3,"result":{
  "content":[{"type":"text","text":"{\n \"ok\": true,\n \"uri\": \"user/u-123/resources/notes/2026-12-12-mcp.md\", ...}"}],
  "structuredContent":{"result":"{...同上...}"},
  "isError":false}}
```

### 4.2 工具错误 vs 协议错误

| 场景 | HTTP | 响应 |
| --- | --- | --- |
| 工具业务失败（`ok:false`：只读写入、无权限、`confirm` 缺失、目标不存在） | 200 | `result.isError=true`，`content[0].text` 是错误 JSON |
| 工具参数不合法（缺必填、类型错） | 200 | `result.isError=true`，`content[0].text` 是 SDK 校验文本（`Error executing tool ...`） |
| 未知工具 | 200 | `result.isError=true`，文本 `Unknown tool: <name>` |
| 未知方法 | 200 | JSON-RPC `error.code=-32602` `Invalid request parameters` |
| 无效 JSON | 400 | JSON-RPC `error.code=-32700` `Parse error` |
| 传数组（批量） | 400 | JSON-RPC `error.code=-32602` 校验错误 |
| 缺 `jsonrpc` 字段 | 400 | JSON-RPC `error.code=-32602` 校验错误 |
| 凭证/空间错误 | 401/403/404/409 | `{ok:false,error,message}`（非 JSON-RPC） |

> 注意：业务失败同样会置 `isError:true`，所以 `isError` 不能用来区分「协议错误」和「业务拒绝」；
> 以 `text` 里的 `ok:false` / 错误文本为准。

## 5. 与 REST 的差异

| 能力 | REST | MCP |
| --- | --- | --- |
| 写 `space` 层 | `layer:"space"` | 不支持（无 `layer` 参数） |
| 响应带 `spaceId` | 是 | 否 |
| `memory/overview` | 有 | 无对应工具 |
| 会话开始召回（`memory/recall`） | 有 | 无对应工具 |
| 人物画像（soul） | 有 | 无对应工具 |
| `memory/share` | 有 | 无 |
| `capture` | 有 | 无 |
| 决策记录/答案、`distill` | 不开放（内部能力） | 不开放 |
| `read` 附加标记 | `readOnly/copiedFrom/derived/reviewStatus` | 仅基础字段 |
| 失败语义 | `ok:false` + HTTP 4xx（按错误码，`read` 为 400） | `isError:true`，HTTP 200 |

## 6. 客户端接入

- 需要支持 **自定义请求头** 的 MCP 客户端才能带 `Authorization`；只支持「URL 带参数」的客户端不建议用，
  因为 key 会进 URL/日志。
- 只支持 stdio 的客户端请用独立项目 `sg-mem-cli`（`sg-mem mcp`）。
- DSH 自己**不**走 MCP，走 REST + 会话工具；DSH 侧配置片段：

```json
{"mcpServers":{"sg-mem":{"type":"http","url":"http://127.0.0.1:31799/mcp",
  "headers":{"Authorization":"Bearer sgm_xxx"}}}}
```

## 7. 已知缺口

以下是代码现状，不是使用建议；修代码时同步删改本文：

1. `server/mcp/http.py` 里的 `TOOLS`、`handle()`、`PROTOCOL_VERSION`、`SERVER_INFO` 都是**未被引用的死定义**，
   真实工具与协议由 `mcp_sdk.py` 的 `FastMCP` 生成；`serverInfo.version` 因此显示 SDK 版本。
2. MCP 无 `layer` 参数，写操作只能落 `self`，与 REST 的能力不对等。
3. MCP 工具返回不带 `spaceId`，多空间 key 下客户端无法从响应确认落点。
4. `GET /mcp` 的 standalone SSE 在无状态模式下没有服务端消息，实际不可用；健康检查请用 `GET /health`。
