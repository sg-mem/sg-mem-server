# sg-mem-server · 开发进度（Dev）

> 更新时间：2026-12-12
> 当前版本：`VERSION = "0.3.0"`（`server/memory_server.py`）
> 验证状态：`cd server && python3 -m unittest discover -s tests` → **54 tests OK**
> 代码规模：`server/*.py` 约 3600 行（13 个模块 + 单文件前端 `webui.py` 767 行）
> 定位：记忆服务端（C/S 的 S），当前仍为 Python 3 标准库、零第三方依赖，默认 `127.0.0.1:31799`，是记忆库唯一写入者；**M0 计划迁移到 FastAPI + Uvicorn + MCP 官方 SDK**，数据层仍只用标准库。

本文只记**服务端**进度与规划入口；客户端（DSH 插件 `dsh-sg-mem-client`）、CLI（`sg-mem-cli`）看各自仓库。

---

## 1. 能力总览

| 能力 | 状态 | 说明 / 入口 |
| --- | --- | --- |
| Markdown 记忆库存储 | ✅ 已实现 | `memory_store.py`：`memories/{preferences,entities,events,experiences}`、`resources/`、`decisions/`、`MEMORY.md` 自动重建、原子写 + 串行锁 |
| 记忆 CRUD | ✅ 已实现 | `/api/memory/{write,read,edit,search,list,forget,overview}` |
| 检索（关键词 + 可选向量） | ✅ 已实现 | `search_store.py` 中文二元组/英文词打分；`embeddings.py` OpenAI 兼容融合，失败降级关键词 |
| 决策记录 | ✅ 已实现 | `/api/decisions` 落 `decisions/<id>.md`；不可删（审计证据） |
| 服务器 Agent（RAG） | ✅ 已实现 | `agent.py`：`memory_reflect`、`record_answer`、admin 域 `decide`（服务端决策已移出 client API） |
| 对话捕获 | ✅ 已实现 | `capture.py` + `redact.py`：`/api/capture` 落 `captures/YYYY-MM-DD.jsonl`，脱敏后归档 |
| 蒸馏 | ✅ 已实现 | `distill.py` + `llm.py`：`/api/distill` 原文抽 1..N 条记忆；`capture.autoDistill` 开关，失败不影响捕获 |
| MCP-HTTP | ✅ 已实现 | `mcp_sdk.py` + `mcp_http.py`：`POST /mcp`（官方 SDK Streamable HTTP），8 个工具（`memory_*` × 7 + `decision_answer`）；client 域，无服务端决策工具 |
| 原生多租户 | ✅ 已实现 | `users.py`：`users.json`（`passwordHash` / `tokenHash`）、`users/<id>/` 独立库、`/admin/api/users` create/rotate/change-password/delete；无租户开关 |
| 网页管理台 | ✅ 已实现 | `webui.py` 单文件无构建：概览（含完善信息清单）、检索、Agent Bot、决策、用户、设置 |
| 首次配置引导 | ✅ 已实现（新流程） | `/admin` 内初始化管理员 → 登录 → 完善信息清单 → 设置页保存 → 自重启；`/setup` 已废弃（302） |
| 配置与服务自重启 | ✅ 已实现 | `setup.py`：`/api/admin/config` 读写、`/api/admin/restart`；配置与记忆目录分离 |
| 健康检查 | ✅ 已实现 | `/health`：公开轻量 `{ok,version}`；完整状态在 `/admin/api/health` |
| CI / 镜像 | ✅ 已实现 | `.github/workflows/ci.yml`（测试 + GHCR 多架构构建）、`Dockerfile`（python:3.12-slim + HEALTHCHECK） |
| 部署 | ✅ 已实现 | `deploy/sg-mem.service`（systemd 用户服务，`Restart=on-failure`） |
| **工程底座（M0）** | 🟡 规划中 | FastAPI + Uvicorn 替换路由层；`pydantic-settings` 配置模型；统一错误信封 + 错误码映射；`RequestContext`；MCP 官方 SDK；`TestClient` 测试。参考 [`sg-mem-六大方向`](</data/ai/sg-mem/AiWork/sg-mem-六大方向-对齐OpenViking-落地规划.md>) §0.1 / [`后台功能规划`](后台功能规划.md) §4.12 |
| **会话（session）** | ⬜ 未实现 | 见 §5 规划；当前 Bot 是单轮 |
| **任务化（task 对象/进度/取消）** | ⬜ 未实现 | capture/distill 目前是同步接口 |
| **观测（请求日志/统计时间线/metrics）** | 🟡 部分 | 只有 `/health` + 概览卡片，无请求日志与趋势 |
| **审计日志** | ⬜ 未实现 | 现只有决策记录充当证据 |
| Bot 工具循环 / 多轮 / 流式 | ⬜ 规划中 | 方案见 `docs/agent-bot.md` |

---

## 2. 模块进度（`server/`）

| 文件 | 行数 | 职责 | 状态 |
| --- | --- | --- | --- |
| `memory_server.py` | 664 | HTTP 路由、鉴权上下文、CLI 参数、进程启动 | ✅ |
| `memory_store.py` | 612 | 存储布局、front-matter、总览、决策记录、INDEX 迁移 | ✅ |
| `webui.py` | 767 | `/admin` 管理台（单文件 HTML/CSS/JS，无构建） | ✅ 持续扩展 |
| `agent.py` | 261 | `memory_reflect` / `record_answer` / admin 域 `decide` | ✅ 单轮；工具循环待做 |
| `setup.py` | 227 | 配置读写、探测（storage/embedding/llm）、应用、自检 | ✅ 被后台设置页复用 |
| `users.py` | 220 | 原生多租户注册表、双凭证哈希、按用户隔离目录 | ✅ |
| `mcp_sdk.py` / `mcp_http.py` | 196 | 官方 SDK FastMCP Streamable HTTP，8 工具 | ✅ |
| `search_store.py` | 178 | 切词/打分/向量融合 | ✅ |
| `embeddings.py` | 117 | OpenAI 兼容 embedding + 向量缓存 | ✅ |
| `capture.py` | 112 | 捕获落盘 + 统计 | ✅ |
| `distill.py` | 111 | 原文 → 记忆条目 | ✅ |
| `llm.py` | 84 | chat completions 调用 | ✅ |
| `redact.py` | 57 | 捕获脱敏（失败放行原文并给 warning） | ✅ |
| `static/bootstrap.min.css` | — | 本地静态资源（离线可用） | ✅ |

测试（`server/tests/`，58 项）：`test_memory.py`、`test_users.py`、`test_setup.py`、`test_capture.py`、`test_agent.py`、`test_mcp_http.py`。

---

## 3. 接口进度

| 方法 | 路径 | 状态 |
| --- | --- | --- |
| GET | `/` `/admin` `/health` | ✅ |
| GET | `/setup` | ✅ 已废弃 → 302 `/admin` |
| GET | `/admin/api/bootstrap/status` | ✅ 首次初始化判定 |
| POST | `/admin/api/bootstrap/init-admin` | ✅ 建管理员（已存在则 403） |
| POST | `/api/v1/memory/{write,read,edit,search,list,forget,overview}` | ✅ |
| POST | `/api/v1/memory/reflect` | ✅ agent 综合 / 降级检索 |
| POST | `/api/v1/decision/answer`、`/api/v1/decisions` | ✅（服务端决策不在 client 域） |
| POST | `/api/v1/capture`、`/api/v1/distill` | ✅ |
| GET/POST | `/admin/api/users`（仅 admin） | ✅ |
| GET/POST | `/admin/api/config`、`/admin/api/restart`（仅 admin） | ✅ |
| POST | `/mcp` | ✅ 8 工具 |
| `/api/setup/{status,test,apply,restart,selfcheck}` | 已删除（404） | ✅ |
| `/api/sessions*`、`/api/tasks*`、`/api/agent/chat`、`/api/stats/*` | 规划中 | ⬜ |

---

## 4. 里程碑进度

对照 [`AiWork/后台功能规划.md`](后台功能规划.md)：

| 里程碑 | 目标 | 状态 |
| --- | --- | --- |
| **M1 后台可用闭环** | 初始化管理员 + 登录 + 设置 + 完善信息清单、tab 交互、记忆列表/详情/删除、用户创建/令牌重置、设置校验 | 🟡 已完成初始化/登录/设置/清单/交互；**记忆列表、用户创建与令牌重置 UI、字段级校验未做** |
| **M2 记忆可运维** | 捕获浏览 + 手动蒸馏、决策列表/详情、概览时间线与健康、Bot 证据/耗时 | ⬜ 未开始 |
| **M3 完善体验** | 审计日志、备份恢复、导入导出、召回调试与质量指标 | ⬜ 未开始 |

---

## 5. 规划文档索引

### 仓库内（`docs/`）
| 文档 | 内容 | 与 Dev.md 的关系 |
| --- | --- | --- |
| [`docs/design.md`](../docs/design.md) | 总体设计：定位、存储布局、front-matter、API 契约 §5/§7、原生多租户、迁移 | 契约变更必须同步（AGENTS.md 硬约束 7） |
| [`docs/server.md`](../docs/server.md) | 运维/集成视角：启动、配置、鉴权、REST API、MCP、网页、数据布局、排障 | 面向使用者；Dev.md 只记进度 |
| [`docs/capture.md`](../docs/capture.md) | 对话捕获与蒸馏的规则与开关 | 捕获/蒸馏相关改动的依据 |
| [`docs/agent-bot.md`](../docs/agent-bot.md) | **规划稿**：服务器 agent 工具循环、工具清单、`/api/agent/chat` 草案、安全边界、实现顺序 | Bot 方向待做项 |
| [`docs/web-install.md`](../docs/web-install.md) | 当前首次配置流程（登录后台后引导）；旧 `/setup` 向导降为附录 | 已按新流程重写（2026-12-12） |

### 工作区（`AiWork/`）
| 文档 | 内容 |
| --- | --- |
| [`AiWork/后端架构更新规划.md`](后端架构更新规划.md) | **M0 独立规划**：OpenViking 借鉴对照、目标架构、client/admin 分域鉴权、新 URL 契约、依赖清单、原子步骤、风险与验收 |
| [`AiWork/后台功能规划.md`](后台功能规划.md) | 后台信息架构（概览/记忆/捕获蒸馏/决策/Bot/用户/设置/系统）、分模块功能规划、M1–M3 里程碑、设计原则 |
| [`AiWork/openviking-ui.md`](openviking-ui.md) | OpenViking Web Studio 的 UI 功能项梳理（外部参考） |
| [`AiWork/dsh-prime-memory-ui.md`](dsh-prime-memory-ui.md) | dsh-prime-memory 的 UI 功能项梳理（外部参考） |

### 跨仓库对比与规划（`/data/ai/sg-mem/AiWork/`）
| 文档 | 内容 |
| --- | --- |
| `sg-mem-server-vs-OpenViking-Server-对比.md` | 服务端逐维度对比（定位/技术栈/API/存储/认证/观测），含“当前实现 / 规划待做 / OpenViking 形态”三列 |
| `sg-mem-六大方向-对齐OpenViking-落地规划.md` | 多租户、检索、会话、任务、观测、Bot 六方向的落地步骤、接口草案、里程碑、设计约束 |
| `sg-mem-vs-OpenViking-对比.md`、`sg-mem-vs-dsh-prime-memory-对比.md` | 产品/UI 层面对比 |

---

## 6. 近期变更（git log，新→旧）

| 提交 | 内容 |
| --- | --- |
| `dbd2473` | feat: 代码变更后自动重启生效 |
| `60a26f1` | fix: 修复后台标签切换并补充完善信息清单 |
| `5a86dc8` | feat: 引入本地 Bootstrap 静态资源并整理管理台入口 |
| `024f68f` | 后台改为「初始化管理员 + 登录 + 设置」标准流程 |
| `a680591` / `262a437` | 修正残留令牌文案；首次初始化改为设置管理员密码（不再打印令牌） |
| `f53139f` | 安装向导区分内置检索与外部接口，支持自动重启跳转 |
| `3d4a937` | 分离配置与记忆目录，支持服务自重启 |
| `02aad72` / `d7f2543` / `4fd1f03` | `/` 改项目首页、配置引导、首页跳转逻辑 |
| `e234e09` | 增加 GitHub CI 与 Docker 镜像构建 |

---

## 7. 已知差距与下一步

**待清理（低风险，随时可做）**
1. `/setup_legacy_disabled` 分支与 `/api/setup/*` 兼容接口，已是死路径。
2. `users.ensure_admin()` 无调用方。
3. 文档已同步（README / design / server / web-install），代码可继续瘦身。

**按优先级推进（对应 §4 里程碑）**
0. **M0 工程底座**：OpenViking 实现研究已沉淀到 [`sg-mem-六大方向`](</data/ai/sg-mem/AiWork/sg-mem-六大方向-对齐OpenViking-落地规划.md>) §0.1；先做 FastAPI 路由分层、统一错误、`RequestContext`、MCP SDK、测试迁移，再做 M1 功能。
1. **M1 收尾**：记忆列表/详情/编辑/删除 UI；用户创建、令牌重置、禁用；设置页字段级校验与连通性探测（`/api/setup/test` 的探测能力可在设置页复用）。
2. **检索可解释**：`/api/memory/search` 补 `mode`/`scoreParts`/`truncated`，`.state/search-log.jsonl` 支持召回调试。
3. **任务化**：`.state/tasks.json` + `/api/tasks`（列表/详情/取消），`/api/distill` 支持返回 `taskId`（保留 `?wait=true`）。
4. **会话**：`sessions/<id>/{session.json,messages.jsonl}` + `/api/sessions` CRUD + `/commit` 提交成记忆。
5. **观测**：`.state/requests.jsonl`、`/api/stats/summary`、`/api/stats/timeseries`、`/metrics`。
6. **Bot 工具循环**：按 `docs/agent-bot.md` 落 `server/agent_loop.py` 与 `/api/agent/chat`。

详细步骤与验收标准见 `/data/ai/sg-mem/AiWork/sg-mem-六大方向-对齐OpenViking-落地规划.md`。

---

## 8. 验证方式

```bash
# 单测（54 项）
cd server && python3 -m unittest discover -s tests -v

# 本地启动
python3 server/memory_server.py --data-dir ~/sg-mem --port 31799

# 冒烟
curl -s http://127.0.0.1:31799/health

# 部署
cp deploy/sg-mem.service ~/.config/systemd/user/ && systemctl --user enable --now sg-mem
```

硬约束（改动前必读）：[`AGENTS.md`](../AGENTS.md) —— 数据层只用标准库、写操作串行+原子替换、只监听回环、令牌只存 SHA-256、捕获与蒸馏解耦、降级不抛；M0 引入的 Web 框架依赖仅限 `fastapi` / `uvicorn[standard]` / `pydantic-settings` / `httpx` / `mcp`；契约变更同步 `docs/design.md` §5/§7 + 客户端 `lib/memory-tools.js` + README + 测试。
