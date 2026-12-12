# sg-mem-server · 开发进度（Dev）

> 更新时间：2026-12-13
> 当前版本：`VERSION = "0.6.0"`（`server/memory_server.py`）
> 验证状态：`python3 -m unittest discover -s server/tests -v` → **157 tests OK**（17 个测试文件）
> 代码规模：`server/*.py` + `server/routers/*.py` 约 8800 行（不含前端 `web/`）
> 定位：记忆服务端（C/S 的 S），是记忆库唯一写入者；FastAPI + Uvicorn 提供 REST，MCP 官方 SDK 提供 `/mcp`，数据层仍以标准库 + SQLite（`runtime.db`）为主。

本文只记**服务端**进度与规划入口；客户端（DSH 插件 `dsh-sg-mem-client`）、CLI 看各自仓库。

---

## 1. 能力总览

| 能力 | 状态 | 说明 / 入口 |
| --- | --- | --- |
| 空间模型（v0.6） | ✅ 已实现 | `db.py/registry.py/auth.py/access.py/storage.py`：用户/空间/成员/API key/grant/审计；`spaces/<space_id>/user/<uid>/`（self）+ `public/`（space）两层 |
| Markdown 记忆库存储 | ✅ 已实现 | `memory_store.py`：`memories/{preferences,entities,events,experiences}`、`resources/`、`decisions/`、`MEMORY.md`，原子写 + 串行锁 |
| 记忆 CRUD / 检索 | ✅ 已实现 | client API `/api/v1/memory/{write,read,edit,search,list,forget,overview}`；`search_store.py` 关键词 + 可选向量融合，失败降级关键词 |
| 决策记录 | ✅ 已实现 | 后台/内部流程写 `decisions/<id>.md`；client `decision/solve` 仅返回结论不落库；决策记录不可删（审计证据） |
| 服务器 Agent（RAG） | ✅ 已实现 | `agent.py`：`memory_reflect` / `record_answer` / admin 域决策；单轮为主，工具循环待增强 |
| 对话捕获 | ✅ 已实现 | `capture.py` + `redact.py`：捕获落 `captures/YYYY-MM-DD.jsonl`，脱敏后归档；`capture.autoDistill` 可选 |
| 蒸馏 | ✅ 已实现 | `distill.py` + `llm.py`：原文抽取记忆；自动蒸馏失败不影响捕获；共享层走空间蒸馏审批流 |
| MCP-HTTP | ✅ 已实现 | `mcp_http.py` + `mcp_sdk.py`：`POST /mcp`（官方 SDK Streamable HTTP），暴露记忆工具；契约见 `docs/mcp-http.md` |
| 原生多租户 / 空间权限 | ✅ 已实现 | 全局用户 + 多空间成员角色（owner/admin/writer/reader）+ `memory_access`（self/all）；key 创建时授权空间，创建后不可改授权 |
| 网页管理台（Vue SPA） | ✅ 已实现 | `web/`（Vue 3 + Vite + Element Plus）构建到 `server/static/admin/`，由服务端同源托管；概览/检索/Agent Bot/决策/用户/空间/设置等 |
| 首次配置 / 设置 / 自重启 | ✅ 已实现 | `/admin` 初始化管理员 → 登录 → 完善信息清单 → 设置保存/自重启；`/setup` 已废弃（302） |
| 健康检查 | ✅ 已实现 | `/health` 公开轻量；管理端有更完整状态接口 |
| CI / 镜像 / 部署 | ✅ 已实现 | `.github/workflows/ci.yml`、`Dockerfile`、`deploy/sg-mem.service` |
| 会话开始召回（recall） | 🟡 进行中（未提交） | 规划见 `docs/recall.md`；工作树已新增 `scope.py`、`/api/v1/memory/recall` 入口与 `search_store`/测试改动，待收口提交 |
| 人物画像（soul） | 🟡 进行中（未提交） | 规划见 `docs/soul.md`；工作树已新增 `server/soul.py`、`SOUL.md` 读写与 `/api/v1/memory/soul*` 入口，待收口提交 |
| 会话（session）对象 | ⬜ 未实现 | 见 §5 规划；当前 Bot 为单轮/轻会话形态 |
| 任务化（task 对象/进度/取消） | ⬜ 未实现 | capture/distill 仍以同步接口为主 |
| 观测（请求日志/统计/metrics） | 🟡 部分 | 有健康检查与基础状态；缺请求日志、趋势、指标导出 |
| 审计日志（通用） | 🟡 部分 | 已有 key/空间相关审计事件与决策记录；缺统一审计查询/覆盖面 |

---

## 2. 模块进度（`server/`）

| 文件/目录 | 职责 | 状态 |
| --- | --- | --- |
| `memory_server.py` | 启动入口（CLI/参数/启动） | ✅ |
| `app.py` | FastAPI 装配、鉴权中间件、路由挂载、MCP 挂载 | ✅ |
| `db.py` | `runtime.db` schema 与事务 | ✅ |
| `registry.py` | 用户/空间/成员/key/grant/审计注册表 | ✅ |
| `auth.py` | session + API key + 空间解析 | ✅ |
| `access.py` | 空间角色与记忆层授权 | ✅ |
| `storage.py` | 空间路径校验、回收站、迁移辅助 | ✅ |
| `scope.py` | 召回作用域（server/pwd/project_id）归一与匹配 | 🟡 新增未提交 |
| `memory_store.py` | Markdown 记忆存储（self/public）+ 总览/决策 | ✅ |
| `search_store.py` | 关键词 + 向量融合检索 | ✅（本轮有未提交扩展） |
| `soul.py` | 人物画像（`SOUL.md`）读写 | 🟡 新增未提交 |
| `agent.py` | 记忆反思/记录/决策相关 agent 逻辑 | ✅（本轮有未提交扩展） |
| `capture.py` / `redact.py` | 对话捕获与脱敏 | ✅ |
| `distill.py` / `llm.py` | 蒸馏与 LLM 调用 | ✅ |
| `embeddings.py` / `local_embed.py` | 向量嵌入（远端/本地） | ✅ |
| `providers.py` / `settings.py` / `config.py` | 配置与模型/向量服务商 | ✅ |
| `scheduler.py` / `cron.py` | 定时任务/调度 | ✅ |
| `mcp_http.py` / `mcp_sdk.py` | MCP-HTTP 暴露与工具定义 | ✅（本轮有未提交扩展） |
| `webui.py` | 管理台静态托管/入口辅助 | ✅（轻量） |
| `routers/` | `admin/client/spaces/keys/me` 路由层（参数校验与编排） | ✅（本轮有未提交扩展） |
| `tools/migrate_legacy.py` | 旧 `users.json + users/<id>/` 迁移 | ✅ |
| `tests/` | 单测（17 文件，157 用例） | ✅ 持续扩展 |

前端：`web/`（Vue 3 + Vite + Element Plus，`npm run lint/test/build`）。

---

## 3. 接口进度（摘要）

| 域/路径 | 状态 | 说明 |
| --- | --- | --- |
| `GET /health` | ✅ | 公开轻量健康检查 |
| `GET /admin`（SPA） | ✅ | 管理台入口（未构建时提示） |
| `/admin/api/*` | ✅ | 后台登录/用户/空间/配置/检索/决策/审计等（session 鉴权） |
| `/api/v1/memory/{write,read,edit,search,list,forget,overview,reflect}` | ✅ | client 记忆能力（API key 鉴权） |
| `/api/v1/memory/recall` | 🟡 未提交 | 会话开始召回（只读、不调 LLM、不写入） |
| `/api/v1/memory/soul`、`/api/v1/memory/soul/write` | 🟡 未提交 | 人物画像读写 |
| `/api/v1/capture` | ✅ | 对话捕获 |
| `/api/v1/decision/*` | ✅ | 决策相关（client solve 不落库） |
| `POST /mcp` | ✅ | MCP-HTTP（Streamable HTTP，JSON 响应） |
| `/api/v1/sessions*`、`/api/v1/tasks*` | ⬜ 规划中 | 会话对象/任务对象 |

---

## 4. 里程碑进度

对照 [`AiWork/后台功能规划.md`](后台功能规划.md)（按当前代码现实校准）：

| 里程碑 | 目标 | 状态 |
| --- | --- | --- |
| **M0 工程底座** | FastAPI 路由分层、MCP SDK、配置模型、统一错误/上下文、测试基线 | ✅ 主体已落地（后续仍可继续收敛一致性） |
| **M1 后台可用闭环** | 初始化/登录/设置/空间/成员/key/记忆基础管理可用 | ✅ 主体已落地，细节持续打磨（字段级校验、部分列表/运维体验仍可补） |
| **M2 记忆可运维** | 捕获浏览/手动蒸馏、决策浏览、统计时间线、Bot 证据/耗时 | 🟡 部分落地 |
| **M3 完善体验** | 审计完善、备份恢复、导入导出、召回调试与质量指标 | ⬜ 未开始 |

---

## 5. 规划文档索引

### 仓库内（`docs/`）
| 文档 | 内容 |
| --- | --- |
| [`docs/design.md`](../docs/design.md) | 总体设计：定位、空间模型、存储布局、契约 |
| [`docs/server.md`](../docs/server.md) | 运维/集成：启动、配置、鉴权、数据布局、排障 |
| [`docs/client-api.md`](../docs/client-api.md) | 客户端 REST API 契约（字段级） |
| [`docs/mcp-http.md`](../docs/mcp-http.md) | MCP-HTTP 契约与工具 |
| [`docs/admin-api.md`](../docs/admin-api.md) | 管理台 API |
| [`docs/capture.md`](../docs/capture.md) | 捕获与蒸馏规则 |
| [`docs/recall.md`](../docs/recall.md) | 会话开始召回规划（进行中） |
| [`docs/soul.md`](../docs/soul.md) | 人物画像（soul）规划/契约（进行中） |
| [`docs/agent-bot.md`](../docs/agent-bot.md) | Agent Bot 工具循环规划稿 |
| [`docs/frontend.md`](../docs/frontend.md) | 管理台前端方案 |
| [`docs/web-install.md`](../docs/web-install.md) | 首次配置/安装说明 |

### 工作区（`AiWork/`）
| 文档 | 内容 |
| --- | --- |
| [`AiWork/后台功能规划.md`](后台功能规划.md) | 后台信息架构与里程碑 |
| [`AiWork/后端架构更新规划.md`](后端架构更新规划.md) | 架构更新规划（历史 + 参考） |
| [`AiWork/检索与RAG-落地规划.md`](检索与RAG-落地规划.md) | 检索/RAG 落地规划 |
| [`AiWork/sg-mem-vs-openviking-server.md`](sg-mem-vs-openviking-server.md) | 与 OpenViking 对比 |
| [`AiWork/sg-mem-vs-dsh-prime-memory.md`](sg-mem-vs-dsh-prime-memory.md) | 与 dsh-prime-memory 对比 |

---

## 6. 近期变更（git log，新→旧）

| 提交 | 内容 |
| --- | --- |
| `c7a2525` | feat: LLM 服务商改为只读列表 + 编辑弹窗 |
| `dad47d0` | fix: 本地向量服务不再编辑模型目录，脏相对路径回退默认目录 |
| `d1815e6` | fix: 去掉「危险区」菜单，删除空间收进空间设置底部 |
| `5d81886` | fix: 密钥撤销后立即从默认列表移除并标记已撤销 |
| `f0d2de5` | style: 空间列表/我的密钥改为侧边栏菜单项 |
| `5f7bcff` | style: 放大侧边栏底部「空间列表 / 我的密钥」入口 |
| `5e1ef05` | feat: 蒸馏定时 cron 增加字段说明、常用预设与服务端校验 |
| `f391092` | feat: 支持多向量/LLM 服务商与空间可用策略 |
| `afedc20` | feat: 管理台拆分空间管理与平台管理 |
| `538d44a` | feat: 实现记忆空间（空间/成员/API key/self-public 分层/回收站/蒸馏审批） |

---

## 7. 当前差距与下一步

**当前工作树（未提交，需优先收口）**
1. `recall + soul + scope` 功能链路已在工作树中成形（`server/scope.py`、`server/soul.py`、client 路由/`search_store`/`mcp_http`/`agent`/文档/测试有改动），但尚未提交；建议按“scope+soul 原语 → recall API → MCP/agent 接入 → 前端/文档”分步提交。
2. 新能力已有部分测试触达（`test_client_api.py`、`test_spaces_api.py`、`test_agent.py`、`test_mcp_http.py`），但缺 `scope/soul/recall` 的独立定向单测；合并前建议补齐。
3. 前端有未提交改动（`web/src/views/BotView.vue`、`SpaceDetailView.vue`、`web/src/api/*`），合并前需跑 `cd web && npm run lint && npm run test && npm run build`。

**后续推进（按价值排序）**
1. **收口 recall/soul**：把会话开始召回作为客户端标准入口（只读、失败不阻塞），明确与 `memory_search` 分工；soul 保持独立于记忆条目，不进入检索/蒸馏/`MEMORY.md`。
2. **检索可解释与可调试**：补 `mode/scoreParts/truncated` 等返回字段与检索日志，支持召回质量排查。
3. **观测与审计补全**：请求日志、统计时间线、`/metrics`、统一审计查询。
4. **任务化/会话化**：为 distill/capture/长任务引入 task 对象；视需要引入 session 对象与提交成记忆流程。
5. **Bot 工具循环**：按 `docs/agent-bot.md` 落多轮/工具循环/证据展示。

---

## 8. 验证方式

```bash
# 后端测试（157 项）
python3 -m unittest discover -s server/tests -v

# 前端（有 web 改动时）
cd web && npm run lint && npm run test && npm run build

# 本地启动
python3 server/memory_server.py --data-dir /home/dongasai/sg-mem --port 31799

# 冒烟
curl -s http://127.0.0.1:31799/health
```

硬约束（改动前必读）：[`AGENTS.md`](../AGENTS.md) —— 权限统一走 `access.py`，路径统一走 `storage.py`，注册表统一走 `registry.py`；数据层只认 `space_dir` 与可见 libraries；契约变更同步 docs + 测试 + 客户端；不做兼容分支。
