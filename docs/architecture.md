# 后端架构与分层约定

> 面向二次开发：说明代码放在哪、依赖朝哪、加一个功能要改哪几个文件。
> 运行与接口契约分别见 [`server.md`](server.md)、[`client-api.md`](client-api.md)、[`admin-api.md`](admin-api.md)。

## 1. 分层

```text
             ┌────────────────────────────────────────┐
HTTP/CLI/MCP │ 入口层  api/  cli/  mcp/               │  参数、鉴权、响应映射
             └───────────────────┬────────────────────┘
                                 ▼
             ┌────────────────────────────────────────┐
             │ 用例层  services/                      │  业务流程、权限、审计、事务
             └───────────────────┬────────────────────┘
                                 ▼
             ┌────────────────────────────────────────┐
             │ 领域层  domain/                        │  规则与引擎（无 HTTP/CLI 依赖）
             └───────────────────┬────────────────────┘
                                 ▼
             ┌────────────────────────────────────────┐
             │ 数据层  repositories/                  │  只做读写：SQLite / 文件 / 检索
             └───────────────────┬────────────────────┘
                                 ▼
             ┌────────────────────────────────────────┐
             │ integrations/ 外部模型   core/ 基础设施 │
             └────────────────────────────────────────┘
```

依赖方向**只能向下**。`jobs/`（后台调度）与 `services/` 同级使用下层。
唯一例外是装配根：`app.py`、`memory_server.py`、`cli/app.py` 可以把各层接起来。

| 层 | 目录 | 可以依赖 | 禁止 |
| --- | --- | --- | --- |
| 入口 | `api/` `cli/` `mcp/` | services、core、少量装配用的 domain/repositories | 写业务流程、直接拼 SQL/扫目录 |
| 用例 | `services/` | domain、repositories、integrations、core | `import fastapi`/`typer`、读 `Request` |
| 领域 | `domain/` | repositories、integrations、core | 依赖 services/入口层 |
| 数据 | `repositories/` | core、integrations | 依赖 services/domain/入口层 |
| 外部适配 | `integrations/` | core | 依赖上层 |
| 基础设施 | `core/` | 无（`paths.py` 只依赖标准库） | 依赖业务层 |

## 2. 文件地图

```text
server/
  __init__.py            版本号（唯一来源）
  __main__.py            python -m server 入口
  app.py                 FastAPI 装配：middleware、异常信封、路由与 MCP 挂载
  memory_server.py       进程入口：uvicorn、SIGHUP 重启、PID、重置管理员密码

  api/                   HTTP 入口
    client.py admin.py spaces.py keys.py me.py skills.py   路由（薄）
    auth.py              session / API key 双域鉴权依赖
    http_utils.py        json_body / result_response
    ui.py                /admin 托管 SPA 产物

  cli/                   运维 CLI（Typer）
    __init__.py          注册命令
    app.py               Typer 实例、全局选项、main()
    common.py            选项/配置/表格/空间与身份 helper
    serve_cmd.py init_cmd.py user_cmd.py key_cmd.py space_cmd.py memory_cmd.py admin_cmd.py

  mcp/                   MCP 入口
    http.py              POST /mcp（Streamable HTTP）
    sdk.py               FastMCP 工具定义

  services/              用例层
    memory.py capture.py agent.py skills.py spaces.py users.py keys.py admin_ops.py setup.py common.py

  domain/                领域层
    access.py            角色、记忆层、条目授权（权限唯一入口）
    scope.py             召回作用域归一
    skills.py            技能命名/正文/证据/质量门/权限
    skill_agent.py       skill_crystallizer（公共/个人两通道工具循环）
    capture.py distill.py soul.py agent.py agent_loop.py  # agent_loop：工具循环（schema/执行/降级）

  repositories/          数据层
    db.py                runtime.db schema 与事务
    storage.py           空间目录、回收站、迁移（路径唯一入口）
    search_store.py      关键词 + 向量融合检索
    agent_sessions.py    Agent 会话与消息（runtime.db）
    observability.py     LLM/嵌入调用日志与统计
    memory_store/        Markdown 条目（types/templates/markdown/paths/files/read/overview/layout/repo）
    skill_store/         技能文件（layout/meta/read/search/repo/usage；两层）
    registry/            用户/空间/成员/key/审计（types/common/audit/rows/users/spaces/members/keys）

  integrations/          providers.py llm.py embeddings.py local_embed.py
  core/                  config.py settings.py errors.py process.py cron.py redact.py paths.py
  jobs/                  scheduler.py（蒸馏 + 技能结晶 + usage 清理）
```

## 3. 加一个功能的固定路径

以「客户端查询某空间统计」为例：

1. **数据层**：需要新查询就在 `repositories/` 加函数（只读写，不判断权限）。
2. **领域层**：涉及规则（谁能看、哪些层可见）放 `domain/`。
3. **用例层**：在 `services/` 增加一个函数，参数是 `data_root`/`ctx`/`body`，内部做权限、审计、组合。
4. **入口层**：HTTP 在 `api/` 加路由、CLI 在 `cli/*_cmd.py` 加命令，二者都只调同一个 service 函数。
5. **测试**：`server/tests/` 加用例，跑 `python3 -m unittest discover -s server/tests -t .`。

## 4. 既有红线

- 权限只走 `domain/access.py`，路径只走 `repositories/storage.py`，注册表只走 `repositories/registry`，SQLite 只走 `repositories/db.py`。
- 记忆数据层只认 `space_dir` 与 `access.libraries()` 返回的可见库，禁止直接扫 `user/*`。
- 包内一律绝对导入（`from server.services import memory`）；不用 `sys.path` 补丁，不写相对路径跨层。
- 后端只负责记忆库读写与鉴权，前端（`web/`）独立构建，产物放 `server/static/admin/`。

## 5. 命令速查

```bash
python3 -m unittest discover -s server/tests -t . -v   # 全量测试
python3 -m server --help                               # CLI
python3 -m server serve --data-dir ~/sg-mem            # 开发期启动
./sg-mem-server --data-dir ~/sg-mem stats --json       # 免安装入口
python3 -m server.tools.migrate_legacy --data-dir ~/sg-mem --dry-run   # 旧数据迁移
```
