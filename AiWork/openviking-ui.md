# OpenViking UI 功能项梳理（只读调研）

> 调研对象：`/data/ai/dsh/OpenViking`（本次仅做静态代码/文档读取，不修改仓库）
>
> 调研时间：2026-12-11
>
> 三项目（sg-mem / dsh-prime-memory / OpenViking）横向对比见 [三项目UI对比](三项目UI对比.md)。
>
> 证据来源：`README.md`、`web-studio/README.md`、`web-studio/docs/*`、`web-studio/src/routes/*`、`web-studio/src/features/*`、`frontend/README.md`、`frontend/packages/react/README.md`、`frontend/package.json`、`web-studio/package.json` 等。

## 1. 产品定位

- OpenViking 是面向 AI Agent 的开源上下文数据库（Context Database），把知识、记忆、技能统一组织为 `viking://` 虚拟文件系统，支持 `ls/tree/read/write/grep/find` 等文件式访问与检索（`README.md`）。
- 项目对外提供多种交互面：SDK/CLI/HTTP API/Agent 集成；同时提供 Web 端可视化界面用于浏览与管理上下文。
- 仓库里与“UI”直接相关的有两部分：
  - `web-studio/`：**OpenViking Web Studio**，面向使用者/管理员的 Web 控制台（真实产品页面）。
  - `frontend/`：**`@openviking/react` 组件库 + Rspress 文档站**，用于在外部应用中嵌入 OpenViking UI（组件/模块层，不是独立业务后台）。

## 2. UI / 交互入口

### 2.1 Web Studio（独立 Web 控制台，仓库内置源码）

- 定位：React/Vite 静态单页应用，用于资源管理、检索、Bot 会话、运维诊断（`web-studio/README.md`）。
- 运行前提：必须连接已运行的 OpenViking Server（默认 `http://127.0.0.1:1933`）；Studio 本身不内嵌存储/索引/检索/任务队列/VikingBot 运行时。
- 会话能力前提：需要 Server 以 `openviking-server --with-bot` 启动并代理 `/bot/v1/*`（`/bot/v1/health|chat|chat/stream|feedback`）；否则资源/检索/任务/系统状态等核心 API 可用，但会话页无真实聊天能力（返回 503）。
- 本地开发入口：`cd web-studio && npm install && npm run dev`，默认 `http://127.0.0.1:3000`；可用 `VITE_OV_BASE_URL` 指定初始服务地址。
- 部署形态：`npm run build` 产出静态 `dist/`，可独立域名部署或与 Server 同域反代（`/api/`、`/bot/`、`/health` 反代到 Server）。生产需配置 `server.root_api_key`，跨域需配置 `server.cors_origins`。
- 访问路径约定：Server 内置 Studio 从 `/studio/` 访问；Studio 内部路由支持 `/filesystem`（旧 `/playground` 兼容重定向，保留查询参数/锚点）。

### 2.2 OpenViking Studio（线上/托管入口）

- README 提供在线体验入口：`https://studio.openviking.ai`（可浏览个人记忆与资源）；并指向 `web-studio/README.md` 进行自托管。

### 2.3 前端组件库与文档站（给开发者嵌入用的 UI）

- `frontend/packages/react`（`@openviking/react`）：React 业务组件与 blocks，面向“在 OpenViking 上构建界面”的开发者（`frontend/packages/react/README.md`）。
- `frontend/docs`：Rspress 文档站，含组件/模块示例与中英文文档；`npm run dev` 后在 `/ui/`（中文）与 `/ui/en/`（英文）访问。
- 构建发布：workspace 内 `build` 构建库与静态文档；文档可作为产品文档站 `/ui/` 子目录一起发布（见 `frontend/README.md` CI/部署说明）。

### 2.4 非 Web UI 的交互界面（项目现有形态）

- CLI：`ov` 命令行（`openviking` 包内），支持 `status/add-resource/task status/ls/tree/find/grep` 等（`README.md`）。
- SDK：Python / Go / TypeScript SDK（`sdk/`）。
- HTTP API：服务端 API（`docs/en/api/*`，web-studio 通过 OpenAPI 生成客户端 `src/gen/ov-client`）。
- Agent 集成/插件：Claude Code/Codex/Cursor/TRAE/OpenCode 等记忆插件安装；以及 `bot/`（VikingBot）能力。
- Gateway：`openviking_gateway/`（网关/上游接入相关后端能力，Web Studio 有对应管理页面）。

## 3. Web Studio 功能项（页面与操作）

> 结构依据：`web-studio/src/routes/*` 路由与 `web-studio/src/features/*` 功能目录；页面按“工作台（workbench）/管理后台（admin）/连接与公共流程”归类。

### 3.1 首次接入与连接身份（公共流程）

- 首次引导 `/onboarding`：填写/确认服务地址、凭据并验证后进入；语言/主题即时生效（`docs/user-journeys.md`、`features/connection`）。
- 连接设置（工作台 `/settings`、管理后台 `/admin/settings`，同一页面）：维护连接配置、凭据、身份选择、默认入口偏好；支持连接不可用时修复配置。
- 连接配置管理：`/connections/new`、`/connections/$profileId`（以及 admin 对应路径）新增/编辑连接；支持 User Key 配置页 `/connections/user-key`。
- 身份/凭据模型：
  - 支持 User Key / Account Admin Key / Root Key；服务端解析出的角色与身份为准。
  - API Key 模式与 trusted 模式；trusted 模式下用 Root 凭据 + Account/User 断言头访问工作台数据。
  - 数据凭据（`apiKey`）与管理凭据（`adminApiKey`）分离；工作台数据请求不回退 Root Key。
- 本地存储与安全：API Key 默认存 `sessionStorage`，连接/账号/用户信息存 `localStorage`（`web-studio/README.md`）；支持加密持久化与受限环境下“仅本页内存”模式（`docs/admin-workbench-refactor.md` / user-journeys）。
- 顶部全局入口（布局）：连接配置/Account/User 选择器、工作台↔管理后台切换、Studio 偏好（默认入口/语言/主题/GitHub）、当前凭据查看复制（脱敏/显隐）。

### 3.2 用户工作台（Workbench）

1. **首页 `/home`（概览仪表盘）**
   - 展示上下文数据量（context counts）、今日 Token、今日检索次数等汇总卡片。
   - Token 趋势图（近 14 天）、上下文提交（context commits，近 365 天）面板。
   - 按当前连接/身份作用域查询；身份不可用或 metrics 未启用时显示不可用提示。

2. **文件系统 `/filesystem`（核心页面，原 `/playground` 重定向）**
   - 目录树浏览：`viking://` 资源树展开/折叠、选中目录/文件、路径归一化与祖先展开。
   - 文件预览：选中文件后右侧预览（`LazyFilePreview`），支持目录级文件识别。
   - 资源上传/导入：上传对话框（`AddResourceForm` + `UploadTaskDialog`），支持通过 URL 搜索参数 `upload=true` 触发。
   - 查找/定位：Find Palette（快速查找）。
   - 终端面板：内置 Terminal（`TerminalPanel`），可与 Agent 面板切换；面板可开合/调宽（本地存储布局状态）。
   - Agent 面板：`AgentPanel`（与会话/文件上下文联动，路由参数 `panel=agent|terminal`、`session=`）。
   - 数据管理：历史/传输/对比（`DataManagementDialog`，模式含 history/transfer/compare）；快照对比弹窗（`SnapshotComparisonDialog`）。
   - URL 状态：支持 `file/uri/panel/session/upload` 查询参数，便于深链与恢复。

3. **资源目录兼容 `/directory`**：重定向到 `/filesystem`。

4. **检索 `/retrieval`**
   - 搜索栏 + 提交；支持模式切换（`find`/检索模式，默认 `DEFAULT_RETRIEVAL_MODE`）。
   - 检索范围：scope/自定义路径（`viking://` 目标 URI）；上下文类型过滤（memory/resource/skill）；层级（L0/L1/L2）过滤。
   - 高级选项：结果数、分数阈值、标签、时间字段/起止时间、忽略大小写、是否包含 provenance、sessionId。
   - 状态保持：URL 查询参数同步、最近一次检索本地恢复；无可检索上下文时引导去上传。
   - 结果展示：`RetrievalResults` 列表/错误/加载/空态。

5. **会话 `/sessions`（Bot/Agent 对话）**
   - 会话列表 + 线程视图：左侧会话列表，右侧聊天线程（`Thread`）；移动端列表/线程切换。
   - 新建会话：创建后写入标题并跳转；支持 `Cmd/Ctrl+N` 快捷新建（开源 provider）。
   - 依赖 Bot 健康：仅在 Server 启用 `/bot/v1/*` 时具备真实对话；未启用时受限。

6. **任务 `/tasks`**
   - 任务列表（分页/筛选）：按状态（pending/running/cancelling/completed/failed/cancelled）、类型（compile/session_commit/add_resource/add_skill/connector_import/admin_reindex/snapshot_restore_reindex）查看。
   - 任务详情抽屉：`TaskDetailSheet`。
   - 操作：刷新、取消/重试等（结合任务类型与状态）；展示处理时长/平均时长等统计。
   - 队列状态卡：复用监控侧队列状态展示。

7. **监控 `/monitoring`**
   - 总览与组件状态：健康、版本、组件（queue/vikingdb/models/filesystem/lock/retrieval 等）状态卡。
   - Observer 状态展示（`ObserverStatusContent`）；异常/错误提示。
   - 入口联动：可跳转任务/检索等相关页面。

8. **请求日志 `/request-logs`**
   - 请求日志查看（路由/页面存在：`request-logs/route.tsx` + `features/workbench/request-logs`），用于排查 API 调用与服务行为（运维诊断向）。

9. **定时/监听任务 `/watches`**
   - Watch 列表：查看已配置的 watch（URI、状态等），支持启停（Switch）、触发执行、编辑、删除、刷新。
   - 新建 Watch：通过资源上传/表单流程创建（复用 AddResource/上传能力）。
   - 历史记录：查看 watch 处理历史（Sheet）；发现/同步触发后的轮询等待与提示。

10. **技能 `/skills`**
    - 技能列表/管理页面（`features/workbench/skills`），用于浏览与管理 `viking://` 下技能资源（与 OpenViking “skills” 上下文类型对应）。

11. **Compile `/compile`（上下文编译）**
    - 编译任务列表：搜索、状态筛选、分页加载、新任务刷新提示；展示源/目标/skill/状态等。
    - 新建编译：`/compile/new`（支持从任务/源/目标参数预填）。
    - 编排计划（Schedules）Tab：查看/管理编译计划（`CompileScheduleList`）。
    - 能力检测：Server/Bot 能力不足时给出提示（`CapabilityNotice`）。

12. **Agent Experience `/agent-experience`**
    - 经验列表：分页、搜索（关键词高亮）、按更新时间/查看状态展示。
    - 经验预览：抽屉预览（`ExperiencePreviewSheet`），跳转到文件系统定位。
    - 新经验提示：基于 last-seen 标记“新/未查看”。
    - 空态引导：安装/接入说明（`ExperienceSetupGuide`）与原因检查清单。

13. **VikingBot 工作台 `/vikingbot`**
    - 面向当前数据身份的 Web 对话：会话列表、新建、删除、聊天（不调用管理侧渠道/平台历史接口）。

14. **Arranger `/arranger`（Live Context/MCP 挂载编排）**
    - 资源树/目录浏览与文本文件创建/编辑保存。
    - Live Context 挂载：加载 MCP catalog 与 live mounts，按 schema 填参数挂载/卸载。
    - 图视图/检查器：Context Graph、LiveContextInspector；支持搜索、刷新、复制路径等操作（页面内工具栏）。

15. **权限管理 `/permissions`（入口重定向）**
    - `/permissions` 重定向到 `/admin/users/permissions`（资源 ACL 管理归属管理侧）。

### 3.3 管理后台（Admin，需服务端角色授权）

> 入口 `/admin`；由 `admin-boundary` + 连接角色校验控制。`/admin/index` 按角色/能力跳转到默认管理页。

1. **后台首页/导航 `/admin`**
   - 按角色展示可用管理功能；Root/Account Admin 能力不同。

2. **连接设置 `/admin/settings`**：与工作台共用连接设置页面（同组件）。

3. **OpenViking 配置 `/admin/configuration`**
   - Account 级配置入口（当前页面含“经验提取”开关 `EvolutionSettingRow`）。
   - 旧 `/admin/agent-evolution` 兼容跳转到此页。

4. **服务端配置 `/admin/configuration/server`（仅 Root）**
   - 服务端参数编辑（模型、存储、服务运行参数等；页面组件 `ServerConfigurationEditor`）。

5. **用户与权限 `/admin/users`**
   - 用户列表/分页/查询：查看用户、Key 前缀/脱敏展示、角色/用户组成员信息。
   - 用户操作：新增用户、删除用户、重置/重新生成 API Key、修改角色（USER/ADMIN）。
   - 分组/权限/记忆模板子页：`/admin/users/groups`、`/admin/users/permissions`、`/admin/users/memory-templates`（路由存在；旧 `/users/*` 兼容跳转）。
   - Root 初始化引导：Root-only 创建使用身份/配置已有 User Key（按文档流程）。
   - 账号删除入口：`DeleteAccountButton`（按权限显示）。

6. **Gateway 管理 `/admin/gateway/*`（Root/Account Admin，受网关 access 控制）**
   - 子页面：总览/启用（index）、Connect（接入指引）、Keys、Profiles、Upstreams、Requests。
   - 功能：网关启用/状态、客户端接入引导、API Key/上游/配置档管理、请求记录查看（按组件命名推断：connect/keys/profiles/upstreams/requests）。
   - 旧 `/gateway/*` 链接兼容跳转并保留子路径/查询/锚点。

7. **VikingBot 管理 `/admin/vikingbot`（仅 Root）**
   - 渠道与连接管理：飞书等渠道配置、应用凭据、运行用户、启停/删除/验证。
   - 平台会话历史查看（管理侧）。
   - 与工作台 `/vikingbot` 分离：工作台只做当前身份 Web 对话。

8. **OAuth 页面**
   - `/oauth/consent`、`/oauth/verify`（以及 admin 下对应路由）用于授权同意/跨设备验证；身份目录仅在受控场景启用。

## 4. 配置与运维相关界面

### 4.1 Web Studio 内可见的配置/运维项

- **连接与身份配置**：Server URL、API Key、Account ID、User ID、管理 Key；连接验证；多连接切换；默认入口偏好（工作台/管理后台）。
- **权限/角色控制**：Root / Account Admin / User 角色决定页面与操作可见性；trusted/api_key 模式识别。
- **服务端配置（Root）**：`/admin/configuration/server` 编辑模型/存储/服务运行参数（前端编辑器入口）。
- **Account 配置**：经验提取开关等账号级配置（`/admin/configuration`）。
- **运维诊断**：`/monitoring`（健康/组件/observer）、`/request-logs`（请求日志）、`/tasks`（任务队列与执行状态）、`/watches`（定时同步/触发历史）。
- **Gateway 运维**：`/admin/gateway` 下 keys/profiles/upstreams/requests/connect 等管理页。
- **VikingBot 运维**：`/admin/vikingbot` 渠道、凭据、运行用户、启停验证、平台历史。
- **部署相关配置**：`VITE_OV_BASE_URL`；CORS（`server.cors_origins`）；`server.root_api_key`；`--with-bot`；反代 `/api/ /bot/ /health`。

### 4.2 `frontend/`（组件库）侧的“配置/运维”能力

- 不是业务运维后台；主要是开发/发布配置：Node 版本要求、`npm run lint/typecheck/test/build`、Changesets 发版、Rspress 文档构建。
- 组件使用配置：`OpenVikingProvider`（`baseURL`/`apiKey`/身份字段等）、`locale/labels` 国际化、按组件/模块导入样式。

## 5. `@openviking/react` UI 组件/模块清单（frontend）

### 5.1 业务组件（`frontend/packages/react/src/components`）

- `file-tree`：文件树。
- `file-preview`：文件预览（依赖可选 `@ark-design/ui`）。
- `file-browser-action-bar`：文件浏览操作栏。
- `directory-tour`：目录导览。
- `command-console`：命令控制台。
- `viking-bot`：VikingBot 相关 UI 组件。
- `experience-dashboard`：经验面板。
- `wiki-dashboard`：Wiki 面板。
- `scope-switcher`：范围切换。
- `agent-connect`：Agent 连接相关。
- `auth`（组）：认证相关（如 `email-login-form` 等，按目录组织）。

### 5.2 Blocks（`frontend/packages/react/src/modules`，自带数据请求）

- `file-browser`：文件浏览器块（基于 Provider 请求 OpenViking API）。
- `console`：控制台块。
- `scope-cascade`：范围级联选择块。

### 5.3 配套

- `icons`：SVG 图标源与文件类型图标。
- `docs`：组件/模块中英文文档与 demo（Rspress）。

## 6. 备注（边界与观察）

- **是否有独立 Web UI：有。** `web-studio/` 是明确的 Web 控制台（资源/检索/会话/任务/监控/管理后台等），且 README 给出本地启动与部署方式；根 README 也链接了在线 Studio 与自托管 Web Studio。
- **Web Studio 不是全功能后端的替代**：它依赖 OpenViking Server；无 `--with-bot` 时会话能力缺失。
- **`frontend/` 不是第二套后台**：它是可复用 UI 组件库 + 文档站，供外部产品嵌入 OpenViking 能力。
- **除 Web UI 外的主交互面**：CLI(`ov`)、Python/Go/TS SDK、HTTP API、Agent 插件/集成、VikingBot。
- 本报告基于静态读码/文档归纳，未实际启动服务做页面截图或接口联调；个别页面功能描述以路由/组件命名与文档为准（已在文中标注“按组件命名推断/路由存在”）。
