# sg-mem 服务端（后端）

> 面向运维与集成方：讲清楚后端进程怎么起、配置放哪、接口怎么调、数据落在哪。
> 客户端（DSH 插件 / CLI / stdio MCP）见 `../dsh-sg-mem-client/docs/client.md`；工具与能力规划见
> `agent-bot.md`、`web-install.md`。

## 1. 概览

单个 Python 3 进程，**只用标准库**（无第三方依赖），默认监听 `127.0.0.1:31799`，是记忆库唯一写入者。

```
HTTP  ┌──────────────────────────────────────────────┐
─────▶│ memory_server.py   路由 / 鉴权 / 静态页面     │
      │  ├ memory_store     Markdown 存储 + MEMORY.md │
      │  ├ search_store     关键词 + 向量融合检索     │
      │  ├ agent            服务器 agent（LLM）       │
      │  ├ capture          对话捕获 JSONL + 蒸馏     │
      │  ├ users            多用户注册表 / 令牌       │
      │  ├ mcp_http         POST /mcp（MCP-HTTP）     │
      │  ├ webui            /admin 与 /setup 页面     │
      │  └ setup            安装向导状态/检测/应用    │
      └──────────────────────────────────────────────┘
```

源码布局（`server/`）：

| 文件 | 职责 |
| --- | --- |
| `memory_server.py` | HTTP 路由、鉴权上下文、CLI 参数、进程启动 |
| `memory_store.py` | Markdown 条目读写、`MEMORY.md` 生成、决策记录 |
| `search_store.py` | 检索打分（CJK 二元组 + 拉丁词），向量可选融合 |
| `embeddings.py` | OpenAI 兼容 embedding（默认关） |
| `agent.py` | `memory_query`（检索 + LLM 回答）、`decision_ask`（LLM 决策落库）、`decision_answer`（记录答案） |
| `capture.py` / `redact.py` / `distill.py` / `llm.py` | 对话捕获、脱敏、蒸馏、LLM 调用 |
| `users.py` | 多用户注册表（令牌只存 SHA-256）、按用户隔离目录 |
| `mcp_http.py` | MCP-HTTP（JSON-RPC 2.0 最小子集），9 个工具 |
| `webui.py` | `/admin` 管理台与 `/setup` 安装向导（单文件 HTML，无构建） |
| `setup.py` | 安装向导：状态、检测（storage/embedding/llm）、应用、自检 |
| `tests/` | `python3 -m unittest discover -s tests`（54 项） |

## 2. 启动

```bash
# 本机
python3 server/memory_server.py --data-dir ~/.dsh/decision_library --port 31799

# 绑定局域网（示例：192.168.4.107）
python3 server/memory_server.py --host 192.168.4.107 --data-dir /data/ai/dsh/decision_library --port 31799

# 指定配置文件
python3 server/memory_server.py --config /path/to/service.json
```

命令行参数：

| 参数 | 说明 |
| --- | --- |
| `--data-dir` | 记忆库根目录（默认 `~/.dsh/memory-library`，也读 `DSH_MEMORY_DATA`） |
| `--host` | 监听地址（默认 `127.0.0.1`） |
| `--port` | 端口（默认 `31799`） |
| `--token` | 单用户模式的访问令牌（也读 `DSH_MEMORY_TOKEN`） |
| `--multi-user` / `--admin-token` | 开多用户；指定静态管理令牌 |
| `--config` | JSON 配置文件路径 |

未指定 `--config` 时读 `<data-dir>/.state/service.json`。

**systemd（推荐）**：仓库自带 `deploy/sg-mem.service`。

```bash
cp deploy/sg-mem.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now sg-mem
systemctl --user restart sg-mem      # 改完配置重启
journalctl --user -u sg-mem -f
```

## 3. 配置文件

**只有服务端配置**放在 `<data-dir>/.state/service.json`（字段名与代码一致）：

```json
{
  "multiUser": true,
  "adminToken": "adm_…",
  "capture": { "enabled": true, "autoDistill": false, "maxMessageChars": 4000 },
  "embedding": { "enabled": false, "provider": "local", "baseURL": "http://127.0.0.1:11434/v1", "model": "bge-m3", "apiKey": "", "apiKeyEnv": "" },
  "llm": { "enabled": false, "baseURL": "", "model": "", "apiKey": "", "apiKeyEnv": "", "maxTokens": 2048 },
  "agent": { "enabled": false, "baseURL": "", "model": "", "apiKey": "", "apiKeyEnv": "", "maxEvidence": 6, "timeout": 60 },
  "setup": { "version": 1, "completedAt": "2026-12-10T22:00:00+08:00" }
}
```

| 段 | 作用 | 默认 |
| --- | --- | --- |
| `multiUser` | 多用户模式：每用户独立令牌与库 | `false` |
| `adminToken` | 静态管理令牌，只用于 `/api/users` | 空 |
| `capture` | 对话捕获（JSONL）与自动蒸馏 | `enabled: true` |
| `embedding` | 向量检索（OpenAI 兼容 `/embeddings`） | 关闭 |
| `llm` | 蒸馏用的 chat completions | 关闭 |
| `agent` | 服务器 agent（`memory_query` / `decision_ask`）；字段缺省回退 `llm` | 关闭 |
| `setup` | 安装向导完成标记；有 `completedAt` 后 `/setup` 跳 `/admin` | 无 |

> **记忆库路径不是后端配置项**：它由 `--data-dir` 决定（多用户模式下每用户是 `<data>/users/<id>/`），
> 客户端不需要、也无法指定库路径 —— 客户端只给服务地址 + 身份。

## 4. 鉴权：`user_id` + `user_token`

多用户模式（`multiUser: true`）下所有 `/api/*` 与 `/mcp` 都要求两个身份参数：

| 位置 | 名称 | 说明 |
| --- | --- | --- |
| 请求头 | `Authorization: Bearer <user_token>` | 用户令牌（`sgm_<id>_<hex>`），注册表只存 SHA-256 |
| 请求头 | `X-SG-MEM-User-Id: <user_id>` | 可选但**给了就必须与令牌匹配**，不匹配返回 403 |

```bash
curl -H "Authorization: Bearer sgm_xxx" \
     -H "X-SG-MEM-User-Id: dongasai-2c4611" \
     http://127.0.0.1:31799/health
```

- 缺令牌 → 401；`user_id` 与令牌不符 → 403（防止串号）。
- 单用户模式（`multiUser: false`）只认 `--token`；`--token` 为空则免鉴权（仅建议本机）。
- 静态 `adminToken` 只用于 `/api/users`；admin 角色的**用户令牌**也可管理用户。
- 安装向导另用一次性 `setupToken`（服务启动时生成，页面同源下发），见 §7。

## 5. REST API

| 方法 | 路径 | 入参 | 返回 |
| --- | --- | --- | --- |
| GET | `/health` | — | `{ok,version,multiUser,agent,dataDir,counts,capture,embedding,user?}` |
| POST | `/api/memory/write` | `type,title,content,tags?,links?,confidence?,id?,overwrite?` | `{ok,uri,path,created,overwritten}` |
| POST | `/api/memory/read` | `uri` | `{ok,uri,type,title,…,content}` |
| POST | `/api/memory/edit` | `uri,old,new,replaceAll?` | `{ok,uri,replacements}` |
| POST | `/api/memory/search` | `query,type?,tags?,limit?` | `{ok,results[],mode,total,note?}` |
| POST | `/api/memory/list` | `type?,limit?,offset?` | `{ok,total,offset,entries[],counts,overview}` |
| POST | `/api/memory/forget` | `uri,confirm:true` | `{ok,uri}` |
| POST | `/api/memory/overview` | — | `{ok,content}` |
| POST | `/api/memory/query` | `question,limit?,type?` | `{ok,mode,answer,evidence[],note?,model?}` |
| POST | `/api/decision/ask` | `question,options[],context?,limit?` | `{ok,id,uri,selected,answer,rationale,confidence,evidence[]}` |
| POST | `/api/decision/answer` | `question,options?,selected?,answer?,rationale?,id?` | `{ok,id,uri,path}` |
| POST | `/api/decisions` | 决策记录（插件直写） | `{ok,id,uri,path}` |
| POST | `/api/capture` | `sessionId,turn,cwd,messages[]` | `{ok,stored,path,redacted[]}` |
| POST | `/api/distill` | `text,source?,max?` | `{ok,entries[],note?}` |
| GET/POST | `/api/users` | GET 列表；POST `{action:create\|delete\|rotate,…}` | `{ok,users[]}` / `{ok,user,token}` |

`/api/decision/ask` 在服务器 agent 未启用时**返回错误**（决策必须有 LLM）；`/api/memory/query`
则降级为 `mode: "retrieval"` + `note`。

## 6. MCP-HTTP（`POST /mcp`）

JSON-RPC 2.0，最小子集：`initialize` / `notifications/initialized`（202）/ `ping` / `tools/list` / `tools/call`。
无 SSE、无会话状态。工具名与 DSH 侧一致（**不带 `dsh_` 前缀**）：

| 工具 | 说明 |
| --- | --- |
| `memory_search` `memory_read` `memory_list` `memory_write` `memory_edit` `memory_forget` | 6 个基础记忆操作 |
| `memory_query` | 服务器 agent 召回（检索证据 + LLM 回答；未启用时降级检索） |
| `decision_ask` | 服务器端决策：agent 从选项里选一个并落库（需 agent） |
| `decision_answer` | 记录一条决策答案（不调用 LLM） |

```bash
curl -X POST http://127.0.0.1:31799/mcp \
  -H "Authorization: Bearer $TOKEN" -H "X-SG-MEM-User-Id: $USER_ID" \
  -H 'content-type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

工具结果在 `result.content[0].text`（JSON 字符串），`result.isError` 表示业务失败。

MCP 客户端配置示例：

```json
{"mcpServers":{"sg-mem":{"type":"http","url":"http://127.0.0.1:31799/mcp",
  "headers":{"Authorization":"Bearer sgm_xxx","X-SG-MEM-User-Id":"dongasai-2c4611"}}}}
```

> 只支持 stdio 的客户端请用独立项目 `sg-mem-cli`（`sg-mem mcp`），它读同一份客户端配置。

## 7. 网页

| 路径 | 作用 |
| --- | --- |
| `/admin` | 管理台（令牌登录）：概览、检索、Agent Bot、服务器决策、用户列表 |
| `/setup` | 安装向导：储存目录 / 嵌入模型（默认本地）/ LLM / 功能开关 + 检测 + 应用 + 自检 |

- `/setup` 只在**未完成安装**时可用（无 `setup.completedAt`）；完成后 302 到 `/admin`。
- 访问范围：回环地址，或服务绑定局域网时的私网来源（RFC1918）；公网 403。
- 安装期 API 用 `setupToken`（`X-Setup-Token`）：`/api/setup/status|test|apply|selfcheck`。
- 应用配置后返回 `restartRequired: true`，需重启服务（`systemctl --user restart sg-mem`）。

## 8. 数据布局

单用户：

```
<data-dir>/
  MEMORY.md  AGENTS.md
  memories/{preferences,entities,events,experiences}/
  resources/  decisions/
  captures/YYYY-MM-DD.jsonl
  .state/{service.json,vectors.json,legacy-INDEX.md}
```

多用户：

```
<data-dir>/
  users.json                 注册表（id/name/role/tokenHash/createdAt/disabled）
  users/<id>/                该用户的完整库（结构同上）
  .state/service.json        服务配置
```

- 条目是 Markdown + front-matter（`id/type/title/tags/created/updated/source/confidence/links`）。
- `MEMORY.md` 是生成物，不要手改；决策记录在 `decisions/<id>.md`，不可删除。
- 首次多用户启动会建 `admin` 账号，**明文令牌只在 stderr 打印一次**。

## 9. 能力开关速查

| 想要 | 配置 |
| --- | --- |
| 纯关键词检索（零依赖） | `embedding.enabled: false`（默认） |
| 语义检索 | `embedding.enabled: true` + `baseURL`/`model`（OpenAI 兼容 `/embeddings`） |
| 对话自动捕获 | `capture.enabled: true`（默认） |
| 捕获自动蒸馏成记忆 | `capture.autoDistill: true` + `llm` |
| 服务器 agent（`memory_query`/`decision_ask`） | `agent.enabled: true` + `baseURL`/`model` |
| 多用户 | `multiUser: true` |

## 10. 测试与排障

```bash
cd server && python3 -m unittest discover -s tests -v    # 54 项
```

| 现象 | 排查 |
| --- | --- |
| `401 unauthorized` | 多用户模式下缺 `Authorization`；单用户模式下与 `--token` 不一致 |
| `403 user_id 与令牌不匹配` | `X-SG-MEM-User-Id` 不是该令牌所属用户（去掉这个头也行） |
| `memory_query` 返回 `mode: retrieval` | `agent` 未启用或缺 `baseURL`/`model`；看 `note` 与 `/health.agent.reason` |
| `decision_ask` 报「服务器 agent 未启用」 | 同上；服务器端决策必须有 LLM |
| 检索只有关键词 | `embedding.enabled=false` 或嵌入服务不可达（`note` 里有原因） |
| `/setup` 打不开 | 安装已完成（302 到 `/admin`），或来源不是回环/私网 |
| 端口被占 | `ss -ltnp \| grep 31799`，改 `--port` 或停掉旧进程 |
| 重启后服务没了 | 用 systemd 单元（§2），别用 `nohup` 裸跑 |
