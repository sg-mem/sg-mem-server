# sg-mem（简单记忆）· 记忆服务

**sg-mem** 是一个独立运行的本地记忆服务：**记忆空间** + Markdown 记忆库 + 关键词/向量检索 +
对话自动捕获 + 可选 LLM 蒸馏 + **技能（可复用操作流程）**，对 DSH 插件与任何 MCP 客户端提供统一接口。

- **空间**是记忆边界：每个空间有独立目录、成员与规则；空间内分 `user/<username>/`（个人层）与
  `public/`（共享层）。
- 用户是全局账号，可属于多个空间；API key 创建时授权一个或多个空间，创建后不可改授权。
- 后台 `/admin` 支持用户自助建空间、拉人、发 key；系统管理员管配置、用户、回收站。

它是 C/S 里的 **S**：DSH 侧客户端在 [`dsh-sg-mem-client`](../dsh-sg-mem-client) 仓库，
其他 agent 直接接本服务的 MCP-HTTP。

```
DSH 插件 ──REST──► sg-mem 服务 ──► 空间目录（Markdown）
其他 agent ──MCP-HTTP──┘
```

> 从 0.5 升级：旧 `users.json` + `users/<id>/` 必须先停服务迁移
> （`python3 -m server.tools.migrate_legacy --data-dir ~/sg-mem --dry-run` → `--apply`）；
> 未迁移时服务会拒绝启动。

## 快速开始

```bash
python3 -m server serve --data-dir /home/dongasai/sg-mem --port 31799
curl http://127.0.0.1:31799/health
```

依赖：`pip install -r requirements.txt`（FastAPI + Uvicorn + pydantic-settings + httpx + MCP 官方 SDK）；数据层仍只用标准库。

管理台（`/admin`）是构建好的 Vue SPA，源码在 `web/`。用镜像部署时产物已随镜像提供；
直接跑源码需构建一次：

```bash
cd web && npm ci && npm run build   # 产物输出到 server/static/admin/
```

没构建时 `/admin` 返回 503 + 构建提示，`/health`、client API 与 MCP 不受影响。

## 目录

分层约定与「加功能放哪」见 [`docs/architecture.md`](docs/architecture.md)。

```text
server/                      后端包（python -m server 启动）
  __main__.py                包入口 → cli
  app.py                     FastAPI 装配 / 中间件 / 路由挂载
  memory_server.py           进程入口（uvicorn / 自动重启 / 重置管理员密码）
  api/                       HTTP 入口：client / admin / spaces / keys / me / auth / ui / http_utils
  cli/                       运维命令行：按域拆 *_cmd.py，app.py 装配 Typer
  mcp/                       MCP 入口：http.py（Streamable HTTP）/ sdk.py（FastMCP 工具）
  services/                  用例层：memory / capture / agent / spaces / users / keys / admin_ops / setup
  domain/                    领域层：access / scope / capture / distill / soul / agent
  repositories/              数据层：db / storage / search_store / observability + memory_store/ + registry/
  integrations/              外部适配：providers / llm / embeddings / local_embed
  core/                      基础设施：config / settings / errors / process / cron / redact / paths
  jobs/                      后台任务：scheduler
  static/admin/              管理台前端构建产物
  tests/                     后端单测（python3 -m unittest discover -s server/tests -t .）
  tools/                     一次性运维脚本：migrate_legacy / demo_accounts
web/                 管理台前端（Vue 3 + Vite + Element Plus）
  src/api/           axios 封装 / 401 拦截 / 接口与类型
  src/router/        Vue Router（base /admin）+ 登录守卫
  src/views/         概览 / 检索 / Agent Bot / 决策 / 用户 / 设置 / 登录 / 初始化
  tests/             vitest（api 客户端、会话 store、路由 base）
docs/
  design.md          架构 / 数据模型 / REST 与 MCP 契约
  client-api.md      客户端 REST API 参考（请求/响应/错误码/降级）
  mcp-http.md        MCP-HTTP（POST /mcp）契约与工具清单
  recall.md          会话开始召回：机制对比、作用域与路线图
  soul.md            人物画像（性格/语气）的存储、接口、召回与注入
  admin-api.md       管理台 API 参考（登录/用户/配置/重启/服务端决策/记忆检索）
  frontend.md        管理台前端方案与实施记录（Vue 3 + Element Plus）
  capture.md         对话自动捕获
  skill.md           技能系统：两层、版本/审核、客户端/管理端 API、自动结晶
```

## 数据布局

```
<data_root>/
  runtime.db                       用户/空间/成员/key/审计/技能使用
  spaces/<space_id>/
    README.md AGENTS.md RESOURCE_POLICY.md rules/
    user/<username>/                    self 层
      MEMORY.md SOUL.md memories/ resources/ decisions/ captures/ skills/
    public/                        space 层
      MEMORY.md SOUL.md memories/ resources/ decisions/ skills/
  volumes/                         可选：自定义空间根
  trash/spaces/<id>-<ts>/          回收站（路径/保留期可配）
  state/vectors/<space_id>.json    向量缓存
  state/rule_history/<space_id>/   空间规则历史
```

## 启动方式

手工：

```bash
# 只给本机
python3 -m server serve --data-dir ~/sg-mem --port 31799
# 绑定局域网地址（示例）
python3 -m server serve --host 192.168.4.107 --data-dir /home/dongasai/sg-mem --port 31799
```

推荐交给 systemd（退出/重启机器后自动拉起）：

```bash
cp deploy/sg-mem.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now sg-mem
```

## 网页管理台与首次配置

- 管理台：`http://127.0.0.1:31799/admin`（管理员账号 + 登录密码，含概览、检索、Agent Bot、服务器决策、用户、设置）。
- MCP-HTTP：`POST /mcp`（7 个工具，见 [`docs/mcp-http.md`](docs/mcp-http.md)）。
- 服务端 agent bot 的工具规划：见 [`docs/agent-bot.md`](docs/agent-bot.md)（**规划稿**）。
- 首次配置：**没有独立安装向导**（`/setup` 已废弃，现 302 跳 `/admin`）。
  打开 `/admin` 先初始化管理员 → 登录 → 概览页「完善信息」清单逐项点「去设置」→ 保存即自重启生效。
  说明见 [`docs/web-install.md`](docs/web-install.md)。

## 空间与凭证

- 所有 client API（`/api/v1/*` 与 `/mcp`）都必须带 **API key**；key 属于某个用户，创建时授权
  一个或多个空间（read/write），创建后不可改授权。
- 后台用账号密码登录 session（任意 active 用户都能登录；用户/回收站/系统设置等需要系统管理员）。
- 空间选择：`X-SG-MEM-Space` / `?space=`；单关联 key 可省略，多关联必须显式。
- 记忆分 `self`（自己的 `user/<username>/`）与 `space`（`public/`）两层；`memory_access=all`
  额外可读他人 self（只读），写永远只写自己的 self + public。
- 密码只存 hash；key 存 SHA-256（校验）和明文（后台可随时查看/复制，列表不返回明文）。

```
<data_root>/
  runtime.db                       用户/空间/成员/key/审计/技能使用
  spaces/<space_id>/user/<username>/    self 层
  spaces/<space_id>/public/        space 层
  spaces/<space_id>/rules/         空间规则
  trash/                           回收站
  state/vectors/<space_id>.json    向量缓存
```

## API（client / admin 分域，凭证互不通用）

**client API**（`Authorization: Bearer <client-token>`）：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/health` | 轻量健康检查（公开） |
| GET | `/api/v1/spaces`、`/api/v1/space` | key 可访问的空间 / 当前空间 |
| POST | `/api/v1/memory/{write,read,edit,search,list,forget,overview,share,reflect,recall,soul}` | 记忆 CRUD、共享、检索、agent 召回与会话开始召回、人物画像 |
| POST | `/api/v1/skills/{search,read,list}` | 已发布技能检索/读取/列表（团队 + 本人个人技能） |
| POST | `/api/v1/decision/solve` | 服务器端决策（检索记忆 + LLM 选择，只返回结论） |
| POST | `/api/v1/capture` | 对话自动捕获（插件 turn/end 上报） |
| POST | `/mcp` | MCP-HTTP（官方 SDK，Streamable HTTP；见 [`docs/mcp-http.md`](docs/mcp-http.md)） |

决策记录/答案、原文蒸馏不开放给 client（内部/后台能力）；字段级契约见 [`docs/client-api.md`](docs/client-api.md)。

**admin API**（仅后台管理员账号密码登录换发的 session）：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/admin` | 管理 GUI |
| GET/POST | `/admin/api/bootstrap/{status,init-admin}` | 首次初始化管理员 |
| POST | `/admin/api/auth/{login,logout}` | 登录换发 session / 登出 |
| GET/POST | `/admin/api/users` | 用户管理（admin） |
| GET/POST | `/admin/api/config`、POST `/admin/api/restart` | 配置与重启（admin） |
| GET | `/admin/api/{health,stats}` | 完整健康与状态（admin） |

旧路径（`/api/*`、`/api/admin/*`、`/api/setup/*`）已删除。client 契约见 [`docs/client-api.md`](docs/client-api.md)，MCP-HTTP 契约见 [`docs/mcp-http.md`](docs/mcp-http.md)，管理台契约见 [`docs/admin-api.md`](docs/admin-api.md)；架构层面见 [`docs/design.md`](docs/design.md) §5、§7。

## 配置

优先级：命令行 > 环境变量 > 配置文件（`--config` 或 `<data-dir>/.state/service.json`）。

| 键 | 环境变量 | 默认 |
| --- | --- | --- |
| `dataDir` | `DSH_MEMORY_DATA` | `~/sg-mem` |
| `host` | `DSH_MEMORY_HOST` | `127.0.0.1` |
| `port` | `DSH_MEMORY_PORT` | `31799` |
| `embedding.enabled/baseURL/model/apiKeyEnv` | — | 关闭 |
| `llm.enabled/baseURL/model/apiKeyEnv` | — | 关闭（蒸馏用） |
| `capture.autoDistill` | — | false（捕获默认只存原文 JSONL） |

示例（`<data-dir>/.state/service.json`）：

```json
{
  "port": 31799,
  "embedding": {"enabled": false, "baseURL": "https://newapi.2sxo.com/v1",
                "model": "bge-m3", "apiKeyEnv": "NEWAPI_WENDING_API_KEY"},
  "llm": {"enabled": false, "baseURL": "https://newapi.2sxo.com/v1", "model": "deepseek-v4.1-flash-eco"},
  "capture": {"autoDistill": false}
}
```

## 验证

```bash
cd server && python3 -m unittest discover -s tests -v
```

## 许可

MIT。
