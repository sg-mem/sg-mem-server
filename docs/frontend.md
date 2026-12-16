# 管理台前端改造方案（Vue 3 + Element Plus，代码分离 / 部署同源）

> 状态：**已实施（v0.5.0，2026-12-12）**。现行管理台是 `web/` 下的 Vue 3 SPA，
> 由 [`server/api/ui.py`](../server/api/ui.py) 在 `/admin` 同源托管；
> 实施中的取舍与验证见文末「§15 实施记录」。
>
> 相关文档：[管理台 API 契约](admin-api.md) · [服务端与部署](server.md) · [网页端首次配置](web-install.md) · [总体设计](design.md)

## 0. 一句话

把 `/admin` 从「Python 里内嵌 685 行 HTML + 原生 JS + Bootstrap」改为 **`web/` 目录下的 Vue 3 SPA**，
由同一个 FastAPI 进程在 `/admin` 同源托管，后端只改挂载与鉴权细节，API 语义不动。

## 1. 现状（改造前事实）

| 项 | 现状 | 位置 |
| --- | --- | --- |
| 后端框架 | FastAPI 单进程（`uvicorn`） | `server/app.py` |
| 管理台页面 | 685 行 Python 字符串内嵌 HTML，`<script>` 内原生 JS，无构建 | `server/api/ui.py` |
| 样式 | 本地 Bootstrap 单文件 + 手写 CSS 变量 | `server/static/bootstrap.min.css` |
| 交互形态 | 侧栏 + 6 个 `data-tab` 区块，`hidden` 切换，无路由 | `server/api/ui.py` |
| 鉴权 | `sg_mem_admin` HttpOnly Cookie **和** `localStorage` 里的 Bearer 同时可用 | `server/api/admin.py`、`server/api/auth.py` |
| 接口 | `/admin/api/*` 纯 REST，统一 `{ok,…}` / `{ok:false,error}` 信封 | `server/api/admin.py` |
| 契约文档 | 已有端点表 + 字段说明 | [`admin-api.md`](admin-api.md) |
| 构建 | 无（镜像只装 Python 依赖） | `Dockerfile` |
| 测试 | 58 项 `unittest`，覆盖后端，无前端测试 | `server/tests/` |

关键判断：**后端已经具备前后端分离所需的全部条件**——接口边界清晰、鉴权独立、错误信封统一、契约有文档。
前端改造不需要重写任何业务接口。

## 2. 目标与非目标

### 2.1 目标

1. 前端源码独立成 `web/`，独立依赖与独立构建（Vite），不再以 Python 字符串维护页面。
2. 使用 Vue 3 + TypeScript + Element Plus 重建现有 6 个页面与登录/初始化流程。
3. 页面变**真路由**：刷新保持当前页、支持深链与浏览器前进后退。
4. 鉴权统一走 **HttpOnly Cookie**（同源），去掉 `localStorage` 存 session 的做法；Bearer 仅保留给运维脚本。
5. 部署保持**单进程同源**：`/admin` 由 FastAPI 托管 SPA 构建产物，不新增 Node 运行时。
6. 视觉与信息架构保持不变（现有 6 页 + 完善信息清单），改造不夹带 UI 重设计。

### 2.2 非目标

- ❌ 不把前端拆成独立服务/独立域名（理由见 §3）。
- ❌ 不引入 SSR / Nuxt，不做 PWA。（2026-12-15 变更：管理台已支持多语言，见下方「多语言」补记）
- ❌ 不改 client API（`/api/v1/*`）与 MCP 契约。
- ❌ 不重命名 `/admin/api/*` 路径（`docs/admin-api.md` 的契约保持有效）。
- ❌ 不做视觉重做：配色、圆角、阴影沿用现有 CSS 变量的观感。

## 3. 形态与边界：代码分离，部署同源

```
                     浏览器
                       │  https?://host:31799/admin/…
                       ▼
        ┌───────────────────────────────┐
        │ FastAPI（单进程）              │
        │  /admin, /admin/{path} → SPA   │   ← index.html / assets 静态文件
        │  /admin/api/*          → REST  │   ← 现有接口，语义不变
        │  /api/v1/*             → client│
        │  /mcp                  → MCP   │
        └───────────────────────────────┘
                       │
                       ▼
             记忆库目录（Markdown）
```

为什么不拆成两个服务/两个域名：

| 拆分方式 | 代价 |
| --- | --- |
| 前端独立域名或独立端口 | `SameSite=Strict` 的 Cookie 不会随跨站请求发送，必须改 `SameSite=None; Secure`（要求 HTTPS），还要把 CORS 从 `allow_origins=["*"]` 改成白名单 + `allow_credentials=True` |
| 前端独立 Node 进程 | 多一个常驻进程、多一份部署与升级流程；本项目是单人维护的自托管服务，收益为零 |
| **同源托管（本方案）** | 无 CORS、无跨站 Cookie 问题、一条命令部署、故障面最小 |

因此「前后端分离」的落地口径是：**源码与构建分离（`web/` + `server/`），运行期同源。**

## 4. 技术栈

| 层 | 选型 | 说明 |
| --- | --- | --- |
| 框架 | Vue 3.5，`<script setup>` + TypeScript | 组合式 API，管理台规模下最直接 |
| 构建 | Vite 7（`@vitejs/plugin-vue`） | 产物为纯静态 SPA |
| 路由 | Vue Router 4，`createWebHistory('/admin/')` | 刷新/深链友好；与 Vite `base: '/admin/'` 对齐 |
| 状态 | Pinia | `session`（当前用户/登录态）、`ui`（侧栏折叠等） |
| 数据请求 | axios + `@tanstack/vue-query` | 查询缓存/失效交给 vue-query；写操作仍用 axios 封装 |
| UI 组件 | **Element Plus** + `@element-plus/icons-vue` | 用户已确认；表格/表单/弹窗最省事，中文生态成熟 |
| 类型 | `openapi-typescript` 从 `/openapi.json` 生成 | 从 FastAPI 自动导出，避免手写接口类型 |
| 样式 | Element Plus CSS 变量覆盖 + 少量全局 CSS | 沿用现有 `--accent/--bg/--line` 观感，**不引入 Tailwind** |
| 校验 | Element Plus 表单规则（必要处加 `zod`） | 密码长度、必填项与后端规则一致 |
| 测试 | Vitest + `@vue/test-utils`；E2E 可选 Playwright | 至少覆盖 api 层与路由守卫 |
| 规范 | ESLint（`eslint-plugin-vue` + TS 配置）+ Prettier | 与 CI 集成 |
| 运行时 | Node 22 LTS（仅构建期） | 与镜像多阶段构建一致 |

选型取舍：不引入 Tailwind/自研组件体系——管理台以表格与表单为主，Element Plus 直接覆盖，
避免为 6 个页面维护一套基础组件；不引入 TanStack Router——Vue 生态里 Vue Router 足够，
且路由文件式生成对 6 个页面没有收益。

## 5. 目录结构与分层约束

```
web/
  index.html
  package.json
  vite.config.ts
  tsconfig.json
  openapi.json              # 构建前从服务导出，不入库
  src/
    main.ts
    App.vue
    api/                    # 唯一允许发 HTTP 的层
      client.ts             # axios 实例、baseURL、withCredentials、401 拦截
      session.ts users.ts config.ts memory.ts decisions.ts bot.ts settings.ts
      types.gen.ts          # openapi-typescript 产物
    router/
      index.ts              # 路由表 + base
      guards.ts             # 登录态守卫、初始化守卫
    stores/
      session.ts            # 当前用户、hasAdmin、setupCompleted
      ui.ts                 # 侧栏、重启遮罩状态
    layouts/
      AdminLayout.vue       # 侧栏 + 顶栏 + <RouterView>
    views/
      SetupView.vue LoginView.vue OverviewView.vue SearchView.vue
      BotView.vue DecisionView.vue UsersView.vue SettingsView.vue
    components/
      SetupChecklist.vue RestartOverlay.vue EntryCard.vue SearchResult.vue …
    composables/
      use-health-poll.ts use-restart.ts use-error-toast.ts
    styles/
      theme.css             # Element Plus 变量映射
  tests/
```

分层规则（与 `web-studio/docs/frontend-structure.md` 同一思路，规模更小）：

- `views` → `stores` / `composables` / `api`；`components` 不直接发请求，接收 props / 抛事件。
- `api/` 只做 HTTP 与类型，不写业务判断；错误统一在 `client.ts` 拦截器里转成 `ApiError`。
- 路由文件只做装配与守卫，不写页面逻辑；页面入口在 `views/`。
- `stores` 不 import axios，只调 `api/`。

## 6. 路由与页面映射

现有 6 个页签 + 登录/初始化拆成以下路由（base `/admin/`）：

| 路由 | 页面 | 现有实现 | 主要接口 | 验收点 |
| --- | --- | --- | --- | --- |
| `/admin/setup` | 初始化管理员 | `#gate` 内表单 | `GET …/bootstrap/status`、`POST …/bootstrap/init-admin` | 已有管理员时自动跳登录 |
| `/admin/login` | 登录 | `#gate` 内表单 | `POST …/auth/login` | 成功后进概览；失败显示后端 message |
| `/admin` | 概览 | `#overview` | `GET …/stats`、`…/health` | 刷新仍停留在概览；完善信息清单状态正确 |
| `/admin/search` | 记忆检索 | `#search` | client `…/memory/search`、`…/memory/read` | 关键词/类型/用户切换；全文查看 |
| `/admin/bot` | Agent Bot | 对话式多轮 | `POST …/agent/chat`（工具循环，带 `history`） | 会话列表（服务端持久化，可切换/改名/删除）、气泡对话、SSE 逐字输出、思考过程折叠、工具步骤折叠（含结果摘要）、引用全文抽屉、停止/重试/重新生成/编辑、导出 Markdown |
| `/admin/decision` | 决策 | `#decision` | `POST …/decision/solve` | 结果含 evidence/confidence，落盘可查 |
| `/admin/users` | 用户 | `#users` | `GET/POST …/users` | create 返回的一次性密码/token 有明确提示 |
| `/admin/settings` | 设置 | `#settings` | `POST …/config`、`…/restart` | 保存后遮罩 + 轮询 `/health` 恢复 |

守卫规则：

1. 无 `hasAdmin` → 只允许 `/setup`。
2. 有 `hasAdmin` 且未登录 → 只允许 `/login`，其余重定向 `/login?redirect=<原路径>`。
3. 已登录访问 `/login`、`/setup` → 重定向 `/admin`。
4. 任何接口返回 401 → 清空本地登录态 → 跳 `/login`（保留 redirect）。

## 7. 接口与鉴权契约

### 7.1 鉴权（本次唯一的行为变化）

| 项 | 现行 | 改造后 |
| --- | --- | --- |
| 浏览器端凭证 | `localStorage` 里的 Bearer，同时带 Cookie | **只依赖 `sg_mem_admin` Cookie**（HttpOnly / SameSite=Strict / Path=/） |
| 请求方式 | `Authorization: Bearer <session>` | `axios` 开 `withCredentials: true`，同源自动带 Cookie |
| 脚本/运维 | Bearer | **保留**：`verify_admin` 继续接受 Bearer，不变 |
| CSRF | — | 同源 + SameSite=Strict；后台写请求再校验 `Origin` 与 Host 一致（无 Origin 的脚本请求放行） |
| 会话过期 | 8h、进程重启即失效 | 不变（后端不改） |

### 7.2 新增：会话探测端点

```
GET /admin/api/auth/session        # 无需登录也返回 200
{"ok":true,"hasAdmin":true,"setupCompleted":true,
 "user":{"id":"…","name":"admin","role":"admin"},"expiresAt":1735689600}
未登录时 user 为 null、expiresAt 为 null。
```

用途：刷新页面时一次请求确定「是否有管理员 / 是否已登录」，替代现在「先试调 `/health` 猜登录态」的做法；
实现上复用 `verify_admin` 的可选版本（`try_verify_admin`），不改现有强制鉴权的行为。

### 7.3 类型生成

FastAPI 自带 `/openapi.json`，构建前导出到 `web/openapi.json`，再用 `openapi-typescript` 生成 `src/api/types.gen.ts`：

```bash
# 不依赖运行中的服务：用临时配置直接导出
python3 - <<'PY'
import json, tempfile, sys
sys.path.insert(0, "server")
from app import create_app
cfg = {"data_dir": tempfile.mkdtemp()}
open("web/openapi.json", "w").write(json.dumps(create_app(cfg).openapi(), ensure_ascii=False, indent=2))
PY
cd web && npx openapi-typescript openapi.json -o src/api/types.gen.ts
```

必要时（实施阶段）给 `users`、`config` 等返回 `dict` 的端点补 `response_model`，
让生成的类型可用；接口字段本身不变。

## 8. 后端改动清单

| 文件 | 改动 | 风险 |
| --- | --- | --- |
| `server/api/ui.py` | 删除内嵌 `HTML`，改为 `mount_studio(app, dist_dir)`：解析 dist 路径、注册 `/admin` 与 `/admin/{path}` 回退、做 `is_relative_to` 越界校验 | 低 |
| `server/api/admin.py` | `/admin`、`/admin/` 返回 `dist/index.html`；新增 `GET /api/auth/session`；`/page` 的 302 保留 | 低 |
| `server/app.py` | 启动时调用挂载函数；无产物时记录日志并让 `/admin` 返回构建提示页 | 低 |
| `server/static/bootstrap.min.css` | 删除（改由 Element Plus 承担） | 低 |
| `server/api/auth.py` | 新增 `try_verify_admin`（不抛异常版本），供 session 探测复用 | 低 |
| `Dockerfile` | 增加 `node:22` 构建阶段，产物拷入 `server/static/admin/` | 中（镜像构建时间 +1 分钟） |
| `.gitignore` | 加 `web/dist/`、`server/static/admin/`、`web/node_modules/`、`web/openapi.json` | 低 |
| `.github/workflows/ci.yml` | 增加前端 job：`npm ci && npm run lint && npm run test && npm run build`；Docker job 依赖它 | 低 |
| `Makefile`（可选） | `make web-dev` / `make web-build` 便捷入口 | 低 |

**路由顺序陷阱**：SPA 回退路由（`/admin/{path:path}`）必须在所有 `/admin/api/*` 路由注册**之后**再注册，
否则 `GET /admin/api/users` 会被回退吞掉、返回 `index.html`。实现时在 `include_router` 之后追加。

**产物目录约定**：`/admin` 优先读环境变量 `SG_MEM_WEB_DIR`，否则读 `server/static/admin/`。
`web/vite.config.ts` 的 `build.outDir` 直接指向 `../server/static/admin`（`emptyOutDir: true`），
一次 `npm run build` 即可被服务端读到，省掉拷贝步骤；Docker 内同样成立。
无产物时 `/admin` 返回 503 + 一行说明（`cd web && npm ci && npm run build`），而不是 404 空白。

## 9. 开发与部署

### 9.1 本地开发（热更新）

```bash
# 终端 1：后端
python3 -m server serve --data-dir /tmp/sgm && echo "http://127.0.0.1:31799/admin"
# 终端 2：前端
cd web && npm ci && npm run dev   # http://127.0.0.1:5173/admin/
```

`vite.config.ts` 代理：

```ts
export default defineConfig({
  base: '/admin/',
  server: {
    proxy: { '/admin/api': { target: 'http://127.0.0.1:31799' } },
  },
})
```

经 Vite 代理转发后仍属同源，`Set-Cookie` 与 `withCredentials` 行为与生产一致。

### 9.2 构建与镜像

```dockerfile
FROM node:22-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build            # 输出到 /web/dist，下一步拷入镜像

FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY server/ ./server/
COPY --from=web /web/dist ./server/static/admin/
...
```

- 产物入库：**不入库**（`.gitignore`）；只在镜像/CI 里构建。
- 直接 `python3 -m server serve` 运行且没有产物时，`/admin` 返回构建提示页，`/health`、REST、MCP 全部不受影响。
- 版本：本改造建议作为 **v0.5.0**，`server/app.py` 的 `VERSION` 同步。

## 10. 里程碑与验收

| 阶段 | 内容 | 验收（必须实测） |
| --- | --- | --- |
| **P0 骨架 + 登录** | `web/` 工程、布局、`SetupView`/`LoginView`、`session` store、401 拦截、Vite 代理 | 初始化 → 登录 → 刷新仍登录；退出后访问 `/admin` 跳登录；错误密码显示后端 message |
| **P1 概览 + 设置** | `OverviewView`（stats/health + 完善信息 6 项清单）、`SettingsView`（config 读写）、重启遮罩 + health 轮询 | 清单 6 项判定与 `web-install.md` 一致；保存后重启、页面自动恢复；重启期间提示清晰 |
| **P2 其余四页** | 检索、Agent Bot、决策、用户 | 与现有页面逐项功能对齐（含 create 一次性密码/token 提示、search 全文查看、decision evidence） |
| **P3 收口** | 删除内嵌 HTML 与 Bootstrap；Docker/CI；`/admin/page` 保留 302；文档同步 | `docker build` 通过；`/admin` 深链刷新正常；58 项后端测试全绿；`docs/*` 与实现一致 |
| **P4（可选）** | 请求日志查看、检索历史、深色主题、Playwright 冒烟 | 按需排期，不阻塞 P3 验收 |

每阶段提交前跑：

```bash
python3 -m unittest discover -s server/tests -t . -v          # 后端 58 项
cd web && npm run lint && npm run test && npm run build  # 前端
```

## 11. 风险与对策

| 风险 | 影响 | 对策 |
| --- | --- | --- |
| 前端被拆到独立域名 | Cookie 不随请求发送，登录态直接失效 | 方案层面禁止；CORS 维持现状不动 |
| `/admin/api/*` 被 SPA 回退吞掉 | 接口返回 `index.html`，前端解析失败 | 回退路由最后注册；加一条针对 `/admin/api/users` 的测试 |
| `/admin/api/restart` 重启期间页面 502/断连 | 用户以为保存失败 | 遮罩 + `/health` 轮询（间隔 500ms、上限 30s）+ 恢复后自动刷新 |
| session 是内存态，重启即失效 | 刷新后回到登录页 | 预期行为；守卫统一处理并提示「服务已重启，请重新登录」 |
| 无 Node 的机器无法构建 | `/admin` 不可用 | 产物随镜像分发；裸跑时返回构建提示页而非 404 |
| 旧链接 `/admin/page` | 书签失效 | 保留现有 302 到 `/admin` |
| Cookie 在 `http://IP:31799` 下被拒 | 登录后立即掉线 | 现有 Cookie 未设 `Secure`，http 下可用；实施时用 IP 访问回归一次 |
| OpenAPI 导出依赖 app 可导入 | 类型生成失败阻塞构建 | 导出脚本用临时 data_dir；失败时允许退化为手写类型 |
| Element Plus 体积 | 首屏变重 | 按需引入（`unplugin-vue-components`）；首屏只加载布局与登录 |

## 12. 需要同步更新的文档

实施完成（P3）时一并改，避免文档描述落后于代码：

| 文档 | 改动 |
| --- | --- |
| `docs/admin-api.md` | 新增 `GET /admin/api/auth/session`；说明前端改用 Cookie、Bearer 仅脚本 |
| `docs/server.md` | 目录树加 `web/`；`webui.py` 职责改为「SPA 静态托管」；`/admin` 路由说明 |
| `docs/design.md` | §2.1「管理 GUI」与 §5 路由表补充「Vue SPA，同源托管」 |
| `docs/web-install.md` | 流程不变；补「前端产物由镜像提供，源码运行需先构建」一句 |
| `README.md` | docs 目录清单加入本文件；快速开始补前端构建命令 |

## 13. 工作量

| 阶段 | 估时 |
| --- | --- |
| P0 骨架 + 登录 | 0.5–1 天 |
| P1 概览 + 设置（含重启遮罩） | 0.5–1 天 |
| P2 其余四页 | 1–1.5 天 |
| P3 构建/CI/文档/回归 | 0.5 天 |
| **合计** | **约 3 个工作日**（不含 P4） |

## 14. 待确认项

1. 「概览」是否保留全部 6 项完善信息清单的现有文案与 `⚠️/⬜` 判定（建议保留，仅换实现）。
2. 用户页 create 后的一次性密码/token，是否需要一个「复制 + 明确一次性」的弹层（建议要）。
3. 是否需要深色主题（P4；当前不做）。
4. E2E 是否纳入 CI（建议先只做登录 + 概览两条 Playwright 冒烟，放 P4）。

## 15. 实施记录（v0.5.0，2026-12-12）

### 15.1 落地内容

| 层 | 实际内容 |
| --- | --- |
| 前端工程 | `web/`：Vue 3.5 + TypeScript + Vite 7 + Vue Router 4 + Pinia + Element Plus + axios |
| 页面 | `/admin/setup`、`/admin/login`、`/admin`（概览）、`/admin/search`、`/admin/bot`、`/admin/decision`、`/admin/users`、`/admin/settings` |
| 状态与接口 | `src/api/`（axios + 401 广播 + 错误收敛）、`src/stores/session.ts`、`src/router/`（登录/初始化守卫） |
| 后端托管 | `server/api/ui.py`：`resolve_web_dir()` + `mount(app)`；`SG_MEM_WEB_DIR` → `server/static/admin/`；无产物 503 提示页 |
| 后端接口 | 新增 `GET /admin/api/auth/session`、`POST /admin/api/memory/{search,read,reflect}`；`AdminSessions` 记录登录用户快照 |
| 构建 | `npm run build` → `vue-tsc --noEmit && vite build`，产物直接输出到 `server/static/admin/` |
| 镜像/CI | Dockerfile 增加 `node:22-alpine` 构建阶段；CI 增加 `web` job（lint/test/build），docker job 依赖它并在冒烟里校验 `/admin` 含构建后的 `index.html` |
| 清理 | 删除 `server/api/ui.py` 内嵌 HTML 与 `server/static/bootstrap.min.css`、`/static/*` 路由 |

### 15.2 与方案的差异（均已验证）

1. **路由 base 用 `/admin`（不带尾斜杠）**，Vite `base` 仍为 `/admin/`。这样 `/admin` 与 `/admin/users` 两种地址都能被正确解析（方案写的 `createWebHistory('/admin/')` 会让不带斜杠的 `/admin` 解析失败）；已加 `tests/router-base.test.ts` 三条断言。
2. **未引入 `@tanstack/vue-query`**：8 个页面都是「进入拉一次 + 手动刷新」，Pinia + 普通 async 组合式函数足够，少一层依赖与心智负担；将来需要缓存失效策略再加。
3. **类型手写而非 `openapi-typescript`**：后端多数端点返回 `dict`，生成结果会退化为 `any`，收益有限；首版用 `web/src/api/types.ts` 与 `docs/admin-api.md` 对照维护，等后端补 `response_model` 后再接入代码生成。
4. **Element Plus 全量引入**（非按需）：产物 `index.js` 约 1.1 MB / gzip 373 KB，内网管理台可接受；后续可换 `unplugin-vue-components` 按需引入。
5. **新增 3 个 admin 域记忆接口**（方案未列）：实测旧页面用 admin session 调 `/api/v1/memory/*` 必然 401（`verify_client` 只认用户 token），检索与 Agent Bot 实际不可用。改为 `/admin/api/memory/*`，作用于服务自身记忆库，与 client API 的用户隔离路径分开。
6. **`/` 首页保留服务端直出**，仅去掉 Bootstrap 引用；未并入 SPA（首页是项目介绍，与后台职责不同）。
7. **前端不加 Tailwind**：Element Plus CSS 变量 + 少量全局样式，`src/styles.css` 里映射主题色，保持原有观感。

### 15.3 验证结果

| 项 | 结果 |
| --- | --- |
| 后端单测 | `python3 -m unittest discover -s server/tests -t .` → **67 项全绿**（新增 `test_webui.py`：SPA 托管/深链/资源缓存/越界/404 JSON/会话探测/admin 记忆接口） |
| 前端 lint | `npm run lint`（ESLint 9 + vue + TS）通过，`--max-warnings=0` |
| 前端单测 | `npm run test` → 15 项通过（api 客户端错误映射/401 广播/连接失败、session store、路由 base、`/admin/setup` 各状态渲染） |
| 前端构建 | `npm run build`（`vue-tsc --noEmit` + Vite）通过 |
| 接口冒烟（curl） | `/admin` 200 且引用 `/admin/assets/*`；`/admin/users` 深链 200；assets 带 `immutable`；`/admin/api/users` 未登录 401 JSON；`/admin/api/auth/session` 匿名/登录后正确；admin 检索/读全文/reflect 可用；决策在无 LLM 时返回可读错误；home 无 Bootstrap 引用 |
| 浏览器 E2E | **未执行**（环境无法下载 Playwright Chromium，且本机 Docker daemon 不可用，镜像构建同样未在本机验证）；页面行为由 jsdom 单测 + 构建产物 + curl 覆盖，真机验收建议首次部署时人工点一遍登录→概览→设置重启 |
| 镜像构建 | `Dockerfile` 多阶段未在本机实际构建（daemon 不可用）；CI 里由 `docker` job 负责，冒烟包含 `/admin` 产物检查 |

### 15.4 遗留（P4）

- 深链刷新/登录跳转的真机回归（无浏览器环境下未做）。
- 请求日志页、检索历史、深色主题。
- Playwright 冒烟纳入 CI（登录 + 概览 + 设置重启）。
- Element Plus 按需引入、`manualChunks` 拆包（当前单 chunk 警告）。
- 后端补 `response_model` 后接入 `openapi-typescript`。

### 15.5 修复：`/admin/setup` 已初始化时不可访问（2026-12-12）

现象：直接打开 `/admin/setup` 会被路由守卫送到登录页（已登录时送到概览），看起来像页面不存在。
根因是守卫把 `setup` 当成「未初始化专用页」：`hasAdmin=true` 时未登录 → 重定向 `login`，已登录 → 重定向 `overview`，登录页底部「打开初始化」链接因此变成死循环入口。

改法（不动后端接口）：

- 守卫：`/setup` 在任何状态都放行；`!hasAdmin` 时仍然强制去 `setup`，已登录访问 `/login` 仍回概览。
- `SetupView`：`session.hasAdmin` 为真时渲染「初始化已完成」说明页——未登录给「去登录」，已登录给「进入管理台」，并说明配置与改密在登录后的「设置 / 用户」页。
- 测试：新增 `web/tests/setup-route.test.ts`（真实 router + 真实视图 + jsdom 挂载，覆盖未初始化/已初始化未登录/已初始化已登录/`/admin` 去登录页/已登录访问登录页），并加一条 `SG_MEM_LIVE_BASE` 下的对运行中服务实测；`test_webui.py` 深链接用例补 `/admin/setup`。

验证：前端 lint/构建通过、15 项单测通过；`SG_MEM_LIVE_BASE=http://192.168.4.107:31799` 实测通过（真实会话 `hasAdmin:true` → 页面渲染「初始化已完成」）；线上 `/admin/setup` 200 且返回的 `SetupView-*.js` 含新文案；后端 67 项单测通过。

### 15.6 设置页分页改造 + 语义检索（本地 ONNX 嵌入）2026-12-12

用户反馈两点：设置页把所有配置堆在一页（「没有区分，用 tab 区分多种设置」）；「语义检索」要按参考做成「关闭 / 本地 / 远程」三态，本地至少支持三个模型。

前端：

- `/admin/settings` 改为 **6 个页签**：存储、语义检索、LLM 与 Agent、采集、管理员、服务；页签与地址栏 `?tab=` 双向同步，概览页「去设置」按检查项直接落到对应页签。
- 语义检索页：`el-segmented` 三态（关闭 / 本地 / 远程）；本地列出目录模型（维度、上下文、体积、池化方式、标签、下载/删除/选用、下载进度条）；远程是端点 / 模型 / API Key + 检测；「检测」走 `POST /admin/api/config/probe`。
- 服务页单独放版本、数据目录、配置路径、用户数、记忆条目和「仅重启服务」。
- 「使用中」判定修正：只有后台**确实启用本地且模型就是它**才显示；配置里残留的未下载模型不再被标成使用中（用户实测发现的问题）。

后端：

- 新增 `server/integrations/local_embed.py`：白名单 model catalog（repo + revision + 每文件 sha256）、断点续传 + 重试 + 校验下载、onnxruntime 推理（BGE CLS / Gemma 均值池化 + L2 归一化）、`HARD_CAP_TOKENS=1536` 截断。
- `embeddings.py` 按 `provider` 分派 local/remote；向量缓存键加 `local:`/`remote:` 前缀，避免本地 id 与远程模型名撞车。
- 新增 admin 接口：`GET /admin/api/embedding`、`POST /admin/api/embedding/{download,remove}`、`POST /admin/api/config/probe`。
- 配置新增 `embedding.provider` / `embedding.modelDir`（默认 `<data>/.models`）；可选依赖 `onnxruntime`、`tokenizers`、`numpy` 写进 `requirements.txt`。

模型目录（7 个，量化 ONNX 体积）：bge-small-zh-v1.5（512/512/24MB）、embeddinggemma-300m（768/2048/316MB）、bge-m3（1024/8192/560MB）、jina-embeddings-v2-base-zh（768/8192/156MB）、bge-large-zh-v1.5（1024/512/312MB）、harrier-oss-v1-270m（640/32768/344MB）、granite-embedding-97m-multilingual-r2（384/32768/98MB）。

验证：

- 后端 `python3 -m unittest discover -s server/tests -t .` → **89 项全绿**（新增 `test_local_embed.py`：目录锁、缺文件检测、sha256 下载校验、admin 接口、真实推理 512/768 维、混合检索命中「端口」条目且写出 vectors.json）。
- 真机实测：`bge-small-zh-v1.5` 下载 24.5MB/14s、推理 512 维 192ms；`jina-embeddings-v2-base-zh` 154MB 下载 + 768 维推理 570ms；`search_store.search` 在本地向量下 `mode=hybrid`。
- 前端 lint / 20 测试（新增设置页 7 条：页签、深链接、语义检索三态、模型列表、使用中判定）/ build 通过。
- 线上 `GET /admin/api/embedding` 返回 5 个模型与 `modelDir=/home/dongasai/sg-mem/.models`。

## 16. 记忆空间改造（v0.6.0，2026-12-12）

### 16.1 新增路由与页面

| 路由 | 页面 | 主要接口 | 说明 |
| --- | --- | --- | --- |
| `/admin/spaces` | 我的空间 | `GET/POST /admin/api/spaces` | 管理员可看全部；普通用户只看自己的 |
| `/admin/spaces/:id` | 空间详情 | `GET/PATCH/DELETE /spaces/{id}`、members、stats、rules、soul、skills | 概览/人物画像（含历史版本/回滚）/成员/设置/技能/空间规则/危险区 |
| `/admin/keys` | 我的密钥 | `GET/POST /keys`、rotate/reveal/revoke | 只展示/管理当前登录用户自己的 key（管理员也不展示他人 key）；创建时逐空间勾选 read/write，必须选一个；secret 可随时「查看密钥」复制（旧 key 需轮换后才有明文） |
| `/admin/account` | 账号 | `GET /me`、`POST /me/password` | 资料与改密码（不影响 key） |
| `/admin/trash` | 回收站（管理员） | `GET /trash`、restore/purge | 恢复/彻底删除 |
| `/admin/users` | 用户（管理员） | `/users` | 新建用户返回一次性密码 + 初始空间；启停/改密/删除 |
| `/admin/settings` | 系统设置（管理员） | `/config`、`/embedding` | 保持原 6 个页签 |

空间详情「技能」页签（`web/src/components/SkillsPanel.vue`）：

- 团队技能 / 我的技能两个子页；列表支持搜索、状态筛选、待审核角标。
- 详情抽屉：当前发布 vs 待审核草稿、版本时间线、证据、审核记录、近 30 天使用。
- 操作：提交审核、发布、驳回、回滚、归档、编辑草稿、拆分；团队层多选后可合并。
- 设置弹窗：`skills` 全部字段（自动结晶、个人通道、冷却、门槛、模型）。
- 所有写操作都走后端权限；非审核人按钮不显示（服务端仍会 403 兜底）。

### 16.2 空间选择与请求头

- `stores/space.ts` 保存 `spaces` 与 `currentId`，`currentId` 持久化到 `localStorage`；
- `api/client.ts` 请求拦截器对非 `/auth`、非 `/bootstrap` 请求自动加 `X-SG-MEM-Space`；
- 顶栏空间下拉切换后刷新页面；菜单按角色生成（普通用户不显示用户/回收站/系统设置）；
- 路由 `meta.requiresAdmin` 守卫，非管理员访问系统页回概览。

### 16.3 现有页面调整

- 概览：改为「当前空间」概览（条目/成员/文件/捕获）+ 管理员系统状态；
  普通用户不再请求 `/admin/api/health`（系统接口会 403）。
- 检索 / Agent Bot / 决策：接口路径不变，因拦截器自动带空间头而作用在当前空间；
  条目展示可带 `layer/author`。
- 用户页：改为注册表字段（空间数/key 数/状态），去掉「轮换用户 token」，
  改为「禁用/启用」；创建用户只展示一次性密码与初始空间，key 由用户自己在「我的密钥」建。

### 16.4 验证

- 后端 `python3 -m unittest discover -s server/tests -t .` → **116 项全绿**（新增 registry/storage/client API/spaces API/migration 测试）；
- 前端 `npm run lint` / `npm run test`（23 项）/ `npm run build` 通过；
- 迁移工具在真实数据副本上 `--apply` 后，用 TestClient 验证登录、空间列表、client 读写、回收站均可用。

## 17. 空间管理与平台管理拆壳（v0.6.1 UI，2026-12-12）

用户要求把「单个空间的管理」和「平台管理」在导航上彻底分开，并明确当前空间。

### 17.1 双布局

| 壳 | 路由 | 左上角 | 左侧菜单 | 右上角 |
| --- | --- | --- | --- | --- |
| 空间壳 `AdminLayout` | `/`、`/search`、`/bot`、`/decision`、`/spaces*`、`/keys`、`/account` | 当前空间下拉（名称/角色/记忆范围） | 工作台（概览/检索/Bot/决策）+ 当前空间管理（空间信息/成员与权限/空间设置/空间规则/人物画像/蒸馏审批/危险区） | 平台管理（仅系统管理员）+ 用户菜单（我的空间/我的密钥/账号/退出） |
| 平台壳 `PlatformLayout` | `/platform/**` | 「平台管理」标识 | 平台概览/空间管理/用户管理/回收站/审计日志/系统设置 | 返回空间 + 退出 |

- 平台路由整体 `meta.requiresAdmin`，普通用户访问会被守卫送回空间概览；后端系统接口仍有独立 403 校验。
- `/spaces/:id?tab=...` 只服务当前空间管理；tab 与地址栏双向同步，左侧菜单高亮对应项。
- 空间切换：顶栏下拉切换后，空间详情页原地换 id；其它页面刷新数据。
- 「我的空间 / 我的密钥 / 账号」不再占左侧菜单，收进右上角用户菜单，避免与空间管理功能混在一起。

### 17.2 新增页面

- `PlatformOverviewView`：用户/空间/key/回收站计数、运行信息、最近审计。
- `AuditView`：审计日志（可按空间 ID 过滤），展示动作/操作者/空间/目标/详情。
- `PlatformLayout`：平台壳。
- `SpacesView` 支持 `platform` 模式：全平台空间列表（owner、状态、进入空间），不显示「新建/设为当前」。

### 17.3 验证

- 前端 `npm run lint`、`npm run build` 通过；`npm run test` → 25 项通过（1 项按环境跳过），新增「管理员可进入平台管理」「普通用户访问平台被送回空间概览」两条路由测试。
- 运行中的管理台已重新构建并由服务托管；`/admin`、`/admin/platform` 均 200（SPA 回退）。

## 18. 多模型服务商（v0.6.1，2026-12-12）

### 18.1 系统设置

- 「语义检索」页：向量服务商表（本地/远程、名称、模型、端点/模型目录、Key、启用、默认），
  可增删多个；下方是本地模型目录（下载/删除）。
- 「LLM 与 Agent」页：LLM 服务商表（名称、端点、模型、Key、启用、默认），可增删多个；
  Agent 开关使用默认 LLM，空间可在「模型服务」里另选。
- 默认服务商在表中用「默认」标签标记，其他行可「设为默认」。
- Key 输入框留空表示保留已保存的 key，页面只显示 `hasApiKey`，不返回明文。
- 保存服务商不再重启服务（热生效）；只有监听地址/数据目录变化才提示重启。

### 18.2 空间「模型服务」

空间详情新增「模型服务」页（左侧当前空间管理菜单）：

- 成员可看当前生效的向量/LLM 服务；
- 空间 owner/admin 可在平台允许范围内选择生效服务并保存；
- 系统管理员额外看到「平台允许的服务商」勾选（不勾 = 允许全部已启用），保存写入
  `spaces.provider_policy_json`；空间可用列表为空时空间无法选，但不会静默改回全局默认。

### 18.3 验证

- 后端 `python3 -m unittest discover -s server/tests -t .` → **136 项全绿**（新增 `test_providers.py`：
  注册/默认值/space policy/active 越界/Key 掩码）。
- 前端 lint/build 通过；`npm run test` → 25 项通过（1 项按环境跳过），设置页测试已改为多服务商 UI。


## 多语言（2026-12-15 实施）

- 语言包：`zh-CN`（源语言/默认）、`zh-TW`、`en-US`、`hi-IN`、`es-ES`、`fr-FR`；
  字典在 `web/src/i18n/locales/*.json`，界面文案键为 `m.<hash>`，由 `web/src/i18n/index.ts` 提供 `t()`。
- 语言切换：顶栏/登录页/初始化页的 `LocaleSwitcher`；偏好写入 `localStorage['sg-mem.locale']`，
  登录后同步到 `users.locale`（`PATCH /admin/api/me/locale`），加载会话时以账号为准。
- Element Plus 组件语言由 `App.vue` 的 `<el-config-provider>` 跟随切换；`<html lang>` 同步更新。
- 弹窗/提示等接口错误文案由服务端按 `Accept-Language` 渲染（错误目录在 `server/core/i18n_messages.json`）。
- 空间可设「内容语言」（`settings.language`，默认 `auto`），只影响蒸馏/决策/画像合并/Agent 生成的默认语言，不影响界面语言。
