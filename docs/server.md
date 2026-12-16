# sg-mem 服务端（后端）

> 面向运维与集成方：讲清楚后端进程怎么起、配置放哪、接口怎么调、数据落在哪。
> **客户端现场契约**（请求/响应字段、错误码、降级）见 [`client-api.md`](client-api.md)；
> **MCP-HTTP 契约**（传输、工具清单、错误语义）见 [`mcp-http.md`](mcp-http.md)；
> **管理台 API 契约**见 [`admin-api.md`](admin-api.md)。
> 客户端实现（DSH 插件 / CLI / stdio MCP）见 `../../dsh-sg-mem-client/docs/client.md`；工具与能力规划见
> `agent-bot.md`、`web-install.md`（首次配置：登录后台后按「完善信息」清单引导，`/setup` 已废弃）。

## 1. 概览

单个 Python 3 进程，**FastAPI + Uvicorn**（数据层仍只用标准库），默认监听 `127.0.0.1:31799`，是记忆库唯一写入者。

```text
HTTP / CLI / MCP
      │
      ▼
┌──────────────────────────────────────────────────────────┐
│ 入口层  api/  cli/  mcp/                                 │
│   参数 / 鉴权 / 响应映射，不写业务流程                     │
└───────────────────────────┬──────────────────────────────┘
                            ▼
┌──────────────────────────────────────────────────────────┐
│ 用例层  services/                                        │
│   权限、审计、事务边界、组合调用（HTTP/CLI/MCP 共用）      │
└───────────────────────────┬──────────────────────────────┘
                            ▼
┌──────────────────────────────────────────────────────────┐
│ 领域层  domain/       权限 access / 作用域 scope / 捕获    │
│                       distill / soul / agent（LLM 决策）   │
├──────────────────────────────────────────────────────────┤
│ 数据层  repositories/ db / storage / search_store /        │
│         observability / memory_store/ / registry/          │
├──────────────────────────────────────────────────────────┤
│ 外部适配 integrations/ providers / llm / embeddings        │
│ 基础设施 core/         config / settings / errors / process│
│ 后台任务 jobs/         scheduler                           │
└──────────────────────────────────────────────────────────┘
```

源码布局（`server/`，自上而下分层，依赖只能单向）：

| 位置 | 职责 |
| --- | --- |
| `__main__.py` / `cli/` | 包入口与运维 CLI（`serve` / `memory` / `space` / `user` / `key` / `stats` / `audit` …） |
| `app.py` / `memory_server.py` | FastAPI 工厂、中间件、错误信封、路由注册；进程启动与自动重启 |
| `api/` | HTTP 入口：`client` / `admin` / `spaces` / `keys` / `me` 路由，`auth`（双域鉴权）、`ui`（`/admin` SPA 托管）、`http_utils` |
| `mcp/` | MCP-HTTP（官方 SDK FastMCP，Streamable HTTP，11 个 client 工具：8 记忆 + 3 技能） |
| `services/` | 用例层：memory / capture / agent / skills / spaces / users / keys / admin_ops / setup，HTTP/CLI/MCP 共用 |
| `domain/` | 领域层：`access`（角色与记忆层授权）、`scope`（召回作用域）、`capture`、`distill`、`soul`、`agent`（单轮召回/决策）、`agent_loop`（工具循环）、`skills`（技能规则）、`skill_agent`（结晶 agent） |
| `repositories/` | 数据层：`db`（schema 与事务）、`storage`（空间路径与回收站）、`search_store`（关键词 + 向量）、`observability`、`memory_store/`（Markdown 条目与 `MEMORY.md`）、`skill_store/`（技能文件/版本/检索/使用）、`registry/`（用户/空间/成员/key/审计） |
| `integrations/` | 外部适配：`providers`（服务商配置）、`llm`、`embeddings`、`local_embed`（本地 ONNX） |
| `core/` | 基础设施：`config`、`settings`、`errors`、`process`、`cron`、`redact`、`paths` |
| `jobs/` | 后台任务：蒸馏 + 技能结晶（公共/个人两通道）定时调度 |
| `tests/` | `python3 -m unittest discover -s server/tests -t .` |

管理台前端在仓库根 `web/`（Vue 3 + Vite + Element Plus）：

| 文件 | 职责 |
| --- | --- |
| `web/src/api/` | 唯一的 HTTP 层：axios 实例、401 拦截、接口函数与类型 |
| `web/src/stores/session.ts` | 登录态（Cookie 会话探测） |
| `web/src/router/` | Vue Router（base `/admin`）+ 登录/初始化守卫 |
| `web/src/views/` | 概览 / 检索 / Agent Bot / 决策 / 用户 / 设置 / 登录 / 初始化；空间详情含「技能」页签 |
| `web/src/layouts/AdminLayout.vue` | 侧栏 + 顶栏 + 子路由出口 |
| `web/` 构建产物 | 直接输出到 `server/static/admin/`（不入库，镜像/CI 构建） |

## 2. 启动

```bash
# 本机
python3 -m server serve --data-dir ~/sg-mem --port 31799

# 绑定局域网（示例：192.168.4.107）
python3 -m server serve --host 192.168.4.107 --data-dir /home/dongasai/sg-mem --port 31799

# 指定配置文件
python3 -m server serve --config /path/to/service.json
```

命令行参数：

| 参数 | 说明 |
| --- | --- |
| `--data-dir` | 记忆库根目录（默认 `~/sg-mem`，也读 `DSH_MEMORY_DATA`） |
| `--host` | 监听地址（默认 `127.0.0.1`） |
| `--port` | 端口（默认 `31799`） |
| `--config` | JSON 配置文件路径 |
| `--reset-admin-password NAME` | 重置（或创建）管理员密码后退出，不启动服务；不填密码时交互输入，也可用 `--password` 或 `SG_MEM_ADMIN_PASSWORD`。只改登录密码，**不影响已有 API key** |

忘记后台密码（兜底，无需登录）：

```bash
cd /data/ai/sg-mem/sg-mem-server
python3 -m server serve --data-dir /home/dongasai/sg-mem --reset-admin-password admin
# 按提示输入两次新密码；随后用该密码登录 /admin
```

**systemd（推荐）**：仓库自带 `deploy/sg-mem.service`。

```bash
cp deploy/sg-mem.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now sg-mem
systemctl --user restart sg-mem      # 改完配置重启
journalctl --user -u sg-mem -f
```

## 3. 配置文件

服务端配置默认放在 `~/.sg-mem/service.json`（可用 `SG_MEM_CONFIG_DIR` 或 `--config` 指定），字段名与代码一致：

```json
{
  "capture": { "enabled": true, "autoDistill": false, "maxMessageChars": 4000 },
  "providers": {
    "embedding": [
      { "id": "emb_local", "name": "本地 BGE", "enabled": true, "type": "local", "model": "bge-small-zh-v1.5", "modelDir": "" },
      { "id": "emb_remote", "name": "远程 BGE-M3", "enabled": true, "type": "remote", "model": "bge-m3", "baseURL": "https://api.example.com/v1", "apiKeyEnv": "EMB_KEY" }
    ],
    "llm": [
      { "id": "llm_deepseek", "name": "DeepSeek", "enabled": true, "baseURL": "https://api.deepseek.com/v1", "model": "deepseek-chat", "apiKeyEnv": "DEEPSEEK_KEY" }
    ]
  },
  "providerDefaults": { "embedding": "emb_local", "llm": "llm_deepseek", "agent": "llm_deepseek" },
  "agent": { "enabled": false, "maxEvidence": 6, "maxSteps": 6, "writeEnabled": false,
             "tools": [], "timeout": 60 },
  "trash": { "enabled": true, "path": "trash", "retentionDays": 30, "autoPurge": true },
  "spaces": { "maxPerUser": 0, "defaultMemoryAccess": "self" },
  "auth": { "sessionTtlHours": 8 },
  "setup": { "version": 1, "completedAt": "2026-12-10T22:00:00+08:00" }
}
```

| 段 | 作用 | 默认 |
| --- | --- | --- |
| `capture` | 对话捕获（JSONL）与自动蒸馏 | `enabled: true` |
| `providers.embedding` | 多个向量服务商：`type=local`（内置 ONNX，离线）或 `remote`（OpenAI 兼容 `/embeddings`） | 空 |
| `providers.llm` | 多个 LLM 服务商（蒸馏/Agent/决策共用） | 空 |
| `providerDefaults` | 全局默认服务商 id（embedding/llm/agent） | 空 |
| `agent` | 服务器 agent（管理台决策/Agent Bot、client `memory_reflect`/`agent/chat`）；`maxSteps` 工具轮数上限，`writeEnabled` + `tools` 决定是否开放写工具；字段缺省回退 `llm` | 关闭 |
| `trash` | 回收站：开关、相对 `data_root` 的路径、保留天数、到期自动清理 | 开启 / `trash` / 30 天 |
| `spaces` | 空间策略：每用户空间上限（0=不限）、新成员默认记忆范围 | 0 / `self` |
| `auth` | 后台 session TTL、最小密码长度 | 8h / 6 |
| `setup` | 首次配置完成标记（`setup.completedAt`） | 无 |

> 凭证不通过启动配置下发；用户/空间/成员/key/审计都在 `<data>/runtime.db`。
>
> **记忆内容路径不是后端配置项**：数据根由 `--data-dir` 决定；每个空间是
> `<data>/spaces/<space_id>/`（或经系统管理员迁移到 `<data>/volumes/...`），空间内再分
> `user/<uid>/`（self）与 `public/`（space）。客户端只给服务地址 + key，空间由 key 授权与
> 请求头/URL 决定。

## 4. 鉴权：用户 session + 空间 API key + 分层记忆

两域严格隔离：

| 域 | 凭证 | 作用范围 |
| --- | --- | --- |
| client / MCP | `Authorization: Bearer sgm_<key_id>_<secret>` | 只能操作 key 授权的空间 |
| 后台 | 账号密码 → `sg_mem_admin` session | 空间管理、配置、回收站 |

- **任意 active 用户**都能登录后台；系统接口再要求 `users.role=admin`。
- key 创建时必须授权 ≥1 个空间（read/write），创建后 grants/expiry 不可改；轮换只换 secret。
- 空间解析：请求头 `X-SG-MEM-Space` → URL `?space=` → 单关联 key 自动推导；多关联缺空间 400。
- key 继承 owner 在该空间的角色与 `memoryAccess`；owner/admin 强制 `all`。
- 空间可用服务商：系统管理员在空间「模型服务」里配置允许范围；空间 owner/admin 只能在该范围内选当前服务商。
- 记忆两层：`self`（`user/<uid>/`）与 `space`（`public/`）。`self` 读自己 + public；
  `all` 额外读他人 self（只读）；写只写自己的 self + public；owner/admin 可代删他人 self（写审计）。
- 登录密码存 `password_hash`；key 存 `key_hash`（校验）与 `key_secret`（后台 reveal 查看/复制）；
  列表不返回明文/hash，reveal 接口按权限返回明文并记审计。

```bash
curl -H "Authorization: Bearer sgm_xxx" \
     -H "X-SG-MEM-Space: sp_xxx" \
     -H "content-type: application/json" \
     -d '{}' \
     http://127.0.0.1:31799/api/v1/memory/list
```

## 5. REST API

| 方法 | 路径 | 入参 | 返回 |
| --- | --- | --- | --- |
| GET | `/health` | — | `{ok,version}`（公开轻量） |
| POST | `/api/v1/memory/write` | `type,title,content,tags?,links?,source?,confidence?,id?,overwrite?,layer?` | `{ok,uri,path,layer,created,overwritten,spaceId}` |
| POST | `/api/v1/memory/read` | `uri` | `{ok,spaceId,uri,type,title,…,content,readOnly}` |
| POST | `/api/v1/memory/edit` | `uri,old,new,replaceAll?` | `{ok,uri,replacements,spaceId}` |
| POST | `/api/v1/memory/search` | `query,type?,tags?,limit?` | `{ok,spaceId,results[],mode,total,note?}` |
| POST | `/api/v1/memory/list` | `type?,layer?,author?,limit?,offset?` | `{ok,spaceId,total,offset,entries[],counts}` |
| POST | `/api/v1/memory/share` | `uri` | `{ok,uri,source,id,spaceId}`（复制到 public） |
| GET | `/api/v1/spaces` | — | key 可访问的空间 |
| GET | `/api/v1/space` | — | 当前空间与角色 |
| POST | `/api/v1/memory/forget` | `uri,confirm:true` | `{ok,uri,spaceId}` |
| POST | `/api/v1/memory/overview` | — | `{ok,content,spaceId}` |
| POST | `/api/v1/memory/reflect` | `question,limit?,type?,history?` | `{ok,mode,answer,evidence[],note?,model?,searchMode,spaceId}` |
| POST | `/api/v1/agent/chat` | `message,history?,maxSteps?` | `{ok,mode,answer,citations[],steps[],usage,note?,model?,searchMode,spaceId}`（工具循环） |
| POST | `/api/v1/agent/chat/stream` | 同上 | `text/event-stream`：`meta/reasoning/content/step_start/step/done` |
| POST | `/api/v1/memory/recall` | `query?,context?,server?,pwd?,project_id?,strict?,soulLayer?,includeSoul?,includeSkills?,skillsLimit?,skillsBudgetChars?,limit?,maxChars?,type?,layer?` | `{ok,mode,total,count,entries[],text,truncated,fallback,scope,soul,skills[],skillText,skillsTruncated,note?,spaceId}` |
| POST | `/api/v1/skills/search` | `query,layer?,limit?,tags?` | `{ok,spaceId,mode,total,results[]}` |
| POST | `/api/v1/skills/read` | `name,layer?` | `{ok,spaceId,skill:{...,content,evidence}}` |
| POST | `/api/v1/skills/list` | `layer?,limit?,offset?,tag?` | `{ok,spaceId,skills[],total}` |
| POST | `/api/v1/memory/soul` | `layer?` | `{ok,soul:{...},spaceId}` |
| POST | `/api/v1/memory/soul/write` | `content,layer?` | `{ok,merged,exists,charCount,updated,model,spaceId}`（服务器 agent 合并） |
| POST | `/api/v1/decision/solve` | `question,options,context?,limit?,timeout?` | `{ok,selected,answer,rationale,confidence,evidence[],model,searchMode,spaceId}`（不落库） |
| POST | `/api/v1/capture` | `sessionId,turn?,cwd?,title?,source?,messages[]` | `{ok,stored,path,redacted[],note?,distilled?,spaceId}` |
| GET/POST | `/admin/api/users` | GET 列表；POST `{action:create\|delete\|rotate\|change-password,…}` | `{ok,users[]}` / `{ok,user,password,token}` |
| POST | `/admin/api/agent/chat`、`…/chat/stream` | Agent Bot：工具循环 / SSE 流式（同一会话并发生成返回 409；会话由 `agent/sessions/*` 管理） |

服务端 agent 决策：client 域 `POST /api/v1/decision/solve` 只返回结论、不落库；
后台 `POST /admin/api/decision/solve` 才会写决策记录（未启用 agent 时均返回错误）。
`/api/v1/memory/reflect` 仍降级为 `mode: "retrieval"` + `note`。
`history` 是多轮上下文（`[{role:"user"|"assistant",content}]`，服务端只回带最近 12 条、总 6000 字符，
system/tool 角色会被丢弃），管理台 Agent Bot 靠它维持对话连续性。
client 域**不再开放** `decisions`、`decision/answer`、`distill`：决策档案与蒸馏属于服务端内部能力
（后台空间蒸馏产出待审批草稿）。

## 6. MCP-HTTP（`POST /mcp`）

官方 SDK `FastMCP` 的 Streamable HTTP，跑在本进程内（`mcp_sdk.py` 定义工具、`mcp_http.py` 提供
`call_tool` 实现），client 域、Bearer API key 鉴权、空间由 URL/请求头选择。

- 端点：`POST /mcp`；无状态（不返回 `Mcp-Session-Id`），JSON 响应，通知返回 202。
- 工具（11 个）：记忆 8 个（`memory_search/read/list/write/edit/forget/agent/reflect`）
  + 技能 3 个（`skill_search / skill_read / skill_list`，只读已发布）；
  写工具没有 `layer` 参数，只能落 `self` 层；决策/蒸馏不开放给 MCP。
- 业务失败也置 `isError:true`；凭证/空间错误在 middleware 阶段返回 `{ok:false,error}`。

完整契约、工具参数、错误语义与已知缺口见 [`mcp-http.md`](mcp-http.md)。

## 7. 网页

`/admin` 是构建好的 Vue SPA（源码 `web/`），由本进程同源托管：
`/admin`、`/admin/<深链>` 返回 `index.html`，`/admin/assets/*` 返回带哈希的静态文件；
未知 `/admin/api/*` 仍返回 404 JSON（不会被 SPA 回退吞掉）。

| 路径 | 作用 |
| --- | --- |
| `/admin`、`/admin/{概览,search,bot,decision,users,settings}` | 管理台 SPA：初始化 / 登录、概览（完善信息清单）、检索、Agent Bot、决策、用户、设置 |
| `/admin/setup`、`/admin/login` | SPA 内的初始化与登录路由（未构建前端时这两个深链为 404） |
| `/setup` | **已废弃**，302 跳 `/admin`（配置统一在后台设置页完成） |

前端产物解析顺序：环境变量 `SG_MEM_WEB_DIR` → `server/static/admin/`。都没有时 `/admin`
返回 **503 + 构建提示页**，其余接口不受影响。构建方式：

```bash
cd web && npm ci && npm run build   # 产物输出到 server/static/admin/
```

开发模式（热更新，`/admin/api` 代理到 31799，仍属同源，Cookie 行为与生产一致）：

```bash
cd web && npm ci && npm run dev     # http://127.0.0.1:5173/admin/
```

首次配置流程：打开 `/admin` → 未初始化则填管理员账号+密码（`POST /admin/api/bootstrap/init-admin`）→
用该账号 + 密码登录 → 概览「完善信息」清单逐项「去设置」→ 设置页保存（`POST /admin/api/config`）→
页面自动 `POST /admin/api/restart` 并刷新。详见 `web-install.md`。

- 判定依据：`GET /admin/api/bootstrap/status` → `{ok,hasAdmin,setupCompleted}`；
  刷新页面时用 `GET /admin/api/auth/session` 一次确定登录态与当前用户。
- 设置读写：`GET /admin/api/config` 读取、`POST /admin/api/config` 保存（仅 admin）；保存后需重启生效。
- `/api/setup/*` 已删除（404），首次初始化走 `/admin/api/bootstrap/*`。

## 8. 数据布局

```
<data_root>/
  runtime.db                 用户/空间/成员/key/审计/LLM 日志/技能使用（sqlite，WAL）
  spaces/<space_id>/         托管空间内容根
    README.md  AGENTS.md  RESOURCE_POLICY.md
    rules/{README,experience,wiki,distill,skills}.md
    user/<username>/          self 层
      MEMORY.md  SOUL.md
      memories/{preferences,entities,events,experiences}/
      resources/{notes,inbox,...}/
      decisions/  skills/
      captures/<server>/<YYYY>/<MM>/<DD>/<agent>/<session>.jsonl + .meta.json
    public/                  space 层
      MEMORY.md  SOUL.md
      memories/  resources/{notes,inbox,wiki,...}/
      decisions/  skills/
  volumes/                   可选：自定义空间根（系统管理员迁移）
  trash/spaces/<id>-<ts>/    回收站（路径/保留期可配）
  state/vectors/<space_id>.json   向量缓存（不在空间内容里）
  state/rule_history/<space_id>/  空间规则旧版本
  .state/                    全局兼容/临时
```

- 旧布局 `users.json` + `users/<id>/` 必须先迁移：`python3 -m server.tools.migrate_legacy
  --data-dir <data_root> --dry-run` → 停服务 → `--apply`。
- 启动守卫：`users.json` 未迁移时拒绝启动；迁移残留会改名 `users.json.migrated`。
- 条目是 Markdown + front-matter，含 `layer/author/authorName`；`MEMORY.md` 是生成物，不要手改。
- 决策记录在 `<layer>/decisions/<id>.md`，通过 API 不可删除（审计证据）。
- key 明文只在创建/轮换时返回一次；数据库只有 SHA-256。

服务配置**不在**数据目录里：默认 `~/.sg-mem/service.json`（`--config` / `SG_MEM_CONFIG_DIR` 可改），
只有配置目录不可写时才回退到 `<data-dir>/.state/service.json`。

- 条目是 Markdown + front-matter（`id/type/title/tags/created/updated/source/confidence/links`）。
- `MEMORY.md` 是生成物，不要手改；决策记录在 `decisions/<id>.md`，不可删除。
- 管理员通过 `/admin` 初始化；登录密码和 API token 都只展示一次，之后不可找回。

## 9. 能力开关速查

| 想要 | 配置 |
| --- | --- |
| 纯关键词检索（零依赖） | `embedding.enabled: false`（默认） |
| 本地语义检索 | `embedding.enabled: true` + `provider: local` + `model: <目录 id>`；模型下到 `modelDir`（默认 `<data>/.models`） |
| 远程语义检索 | `embedding.enabled: true` + `provider: remote` + `baseURL`/`model`/`apiKey`（OpenAI 兼容 `/embeddings`） |

### 3.1 本地嵌入模型目录

`local_embed.py` 内置白名单：`repo` + `revision` + 每文件 `sha256` 全部锁死，只允许下列模型（下载后离线可用，不随安装包分发）：

| id | 维度 | 上下文 | 量化 ONNX | 说明 |
| --- | --- | --- | --- | --- |
| `bge-small-zh-v1.5` | 512 | 512 | 24 MB | 中文小模型，CPU 最快，先试水 |
| `embeddinggemma-300m` | 768 | 2048 | 316 MB | Google 多语言，均衡 |
| `bge-m3` | 1024 | 8192 | 560 MB | 中文长文质量最强，CPU 慢 |
| `jina-embeddings-v2-base-zh` | 768 | 8192 | 156 MB | 中文 8K 里最省，BGE-M3 的轻量替代 |
| `bge-large-zh-v1.5` | 1024 | 512 | 312 MB | 中文短文本质量优先 |
| `harrier-oss-v1-270m` | 640 | 32768 | 344 MB | 微软 2026 多语言均衡档，MTEB v2 多语言 66.5；ONNX 已内置池化，查询侧自动加检索指令 |
| `granite-embedding-97m-multilingual-r2` | 384 | 32768 | 98 MB | IBM 2026 极轻量多语言，CPU 嵌入最快 |

- 下载源默认 `https://hf-mirror.com`（`SG_MEM_MODEL_MIRROR` 或请求里 `mirror` 可改）；
- 管理台「系统设置 → 语义检索」里下载/删除/选用，命令行无需干预；
- 推理依赖可选包：`onnxruntime`、`tokenizers`、`numpy`（缺失时接口返回可读原因）；
- 向量缓存落在 `<data_root>/state/vectors/<space_id>.json`，缓存键带来源前缀（`local:` / `remote:`）；换模型自动失效重建，没有独立索引需要维护。
| 对话自动捕获 | `capture.enabled: true`（默认） |
| 捕获自动蒸馏成记忆 | `capture.autoDistill: true` + `llm` |
| 服务器 agent（admin 决策 / `memory_reflect` / `agent/chat`） | `agent.enabled: true` + `baseURL`/`model` |
| 技能自动结晶 | `agent.enabled: true` + 空间设置 `skills.enabled/auto`（个人通道再加 `selfEnabled`） |
| 技能只读 API/MCP | 无需额外开关；已发布技能随时可读 |

所有 client 请求必须带 API key，并按 §1.2 选择空间。

## 10. 测试与排障

```bash
python3 -m unittest discover -s server/tests -t . -v    # 后端全量
cd web && npm run lint && npm run test && npm run build  # 前端：lint + 23 项单测 + 构建
```

| 现象 | 排查 |
| --- | --- |
| `401 unauthorized` | 缺 `Authorization` 或 API key 无效/过期/撤销 |
| `400 space_required` | 多空间 key 未带 `X-SG-MEM-Space` / `?space=` |
| `memory_reflect` 返回 `mode: retrieval` | `agent` 未启用或缺 `baseURL`/`model`；看 `note` |
| `decision_solve` 报「服务器 agent 未启用」 | 同上；服务端决策必须有 LLM |
| 检索只有关键词 | `embedding.enabled=false`、本地模型未下载或嵌入服务不可达（`note` 里有原因） |
| `/setup` 打不开 | 已废弃，恒 302 到 `/admin`；配置请到后台「设置」页 |
| `/admin` 显示「前端尚未构建」 | 该部署没有 SPA 产物：`cd web && npm ci && npm run build`，或用 `SG_MEM_WEB_DIR` 指向已有产物 |
| `/admin` 深链 404 | 同上（有产物时深链回退 `index.html`；`/admin/api/*` 未知路径恒为 404 JSON） |
| 端口被占 | `ss -ltnp \| grep 31799`，改 `--port` 或停掉旧进程 |
| 重启后服务没了 | 用 systemd 单元（§2），别用 `nohup` 裸跑 |
