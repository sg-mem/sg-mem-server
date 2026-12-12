# 三项目 UI 对比：sg-mem / dsh-prime-memory / OpenViking Web Studio

- 梳理时间：2026-12-12
- 对比对象与版本：
  - **sg-mem**：`sg-mem-server` v0.3.0 内置管理台 `/admin`（`server/webui.py`）
  - **dsh-prime-memory**：v0.31.5 客户端 bundle（`client/src`，DSH 设置页/侧栏/输入栏）
  - **OpenViking Web Studio**：`web-studio/` 控制台（配合 OpenViking Server，本报告以 Studio 页面为主）
- 依据：本项目三份 UI 梳理（`dsh-prime-memory-ui.md`、`openviking-ui.md`）+ 各仓库 `client/src`、`web-studio/src/routes`、`server/webui.py`
- 口径：比「用户看到什么、从哪里进、怎么完成任务」，不比功能数量；页面数/代码量只做量级参考。

## 0. 结论（先看 5 条）

1. **三种产品阶段，三种 UI 形态**：
   - sg-mem = **单页运维台**（6 个视图，零构建，浏览器外挂）；
   - dsh-prime-memory = **宿主内产品面板**（13 Tab + 侧栏整页 + 输入栏控件，长在 DSH 里）；
   - OpenViking = **独立平台控制台**（工作台 + 管理后台，多身份、多连接）。
2. **入口决定体验重点**：sg-mem 的 UI 在「服务旁边」，适合查库、改配置、重启；dsh-prime-memory 的 UI 在「对话旁边」，适合会话内开关与记忆生效可见；OpenViking 的 UI 在「平台旁边」，适合资源治理与多角色运维。
3. **信息架构差一个数量级**：6 视图 vs 13 Tab + 3 入口 vs ≈14 个工作台路由 + ≈10 组管理页面。
4. **交互深度差异最大的是三处**：记忆浏览（检索结果 → 完整浏览器）、会话内控制（工具调用 → Pill）、可观测（health → 任务/监控/请求日志）。
5. **对 sg-mem 的启示**：不要 SPA 化、不要追 13 Tab；把「文件树 + 记忆浏览器 + 检索调试 + 任务/请求日志」补齐，保持左侧导航与零构建，就能覆盖当前定位下 80% 的体验缺口。

## 1. 总览矩阵

| 维度 | sg-mem | dsh-prime-memory | OpenViking Web Studio |
|---|---|---|---|
| UI 形态 | 服务内置单页管理台 | DSH 插件内嵌面板（设置/侧栏/输入栏三入口） | 独立 React SPA 控制台 |
| 载体 | 浏览器打开 `/admin` | DSH Web GUI 内的 slot 挂载 | 独立域名/`/studio/`，连 OpenViking Server |
| 是否需要宿主 | 只需 sg-mem 服务 | 必须 DSH 0.1~0.2 | 必须 OpenViking Server；会话还需 `--with-bot` |
| 导航结构 | 左侧导航 2 组 6 项 | 顶部 13 Tab + 侧栏记忆库 + 输入栏浮层 | 顶部全局栏 + 工作台/管理后台两大分区 |
| 页面/视图量 | 6 | 13 Tab + 查询/图 2 模式 + Pill | ≈14 工作台路由 + ≈10 组管理页面 |
| UI 代码量 | 806 行（单文件） | ≈22.5k 行 / 41 个 tsx | ≈143k 行 / 90 个路由文件 |
| 构建方式 | 零构建（HTML 字符串 + 原生 JS） | esbuild 打单 bundle | Vite + TanStack Router |
| 设计系统 | 手写 CSS 变量 + 本地 Bootstrap | 宿主 UI primitives + 内联样式/主题令牌 | Tailwind v4 + Base UI + TanStack + CodeMirror/React Flow |
| 主题 | 单一浅色 | 浅/深/跟随 | 浅/深（连接设置与偏好） |
| 语言 | 中文 | 10 语 locale | 中文/英文 |
| 首次引导 | 初始化管理员 + 概览「完善信息」清单 | 首次引导面板 + 费用提示 + DRSC 横幅 | Onboarding + 连接配置 + 身份选择 |
| 权限可见性 | 登录门禁；用户/设置仅 admin | 高权限开关（`memoryMutate`）控制危险动作 | Root/Account Admin/User 角色决定页面与操作 |
| 移动端 | 侧栏折叠为顶部导航 | 随宿主 | 响应式（会话列表/线程切换等） |

> 量级参考：sg-mem UI 约为 dsh-prime-memory 的 1/28、OpenViking 的 1/177。不是完成度问题，是定位问题。

## 2. 入口与座位

| 入口 | sg-mem | dsh-prime-memory | OpenViking |
|---|---|---|---|
| 浏览器直连 | `/admin`（登录/初始化门禁） | 无独立 Web 页 | Studio 独立 SPA |
| 宿主设置 | 无（DSH 侧只有插件设置页：地址/token） | `settings.section` 顶层「记忆」 | `/admin/settings` 连接设置 |
| 宿主侧栏 | 无 | `sidebar.panellist` + `main` 记忆库整页 | 无（自身侧栏导航） |
| 会话输入区 | ○ 规划（客户端 Pill 或命令） | `conversation.input.left` Pill + 浮层 | 无（会话在 `/sessions` 页内） |
| 深链 | 无（tab 状态不进 URL） | `open-explorer` 事件（entry/2d/3d + recordId + ack） | 大量 URL 参数（filesystem: file/uri/panel/session/upload；retrieval 全参数同步） |
| 命令/快捷键 | 无 | 随宿主（插件不注册全局快捷键） | 部分页面快捷键（新建会话等） |

**一句话**：sg-mem 的入口是“打开一个网页”；dsh-prime-memory 是“工作流里的一个控件”；OpenViking 是“登录一个平台”。

## 3. 信息架构

**sg-mem**（左侧导航，2 组 6 项）：

```text
/admin
├─ 工作台
│  ├─ 概览        统计卡片 + 完善信息清单
│  ├─ 记忆检索    关键词/问题检索 → 结果 → 查看全文
│  ├─ Agent Bot   服务端 agent 问答（降级为检索证据）
│  └─ 决策        服务器端决策（选项 → 理由 → 落库）
└─ 管理
   ├─ 用户        列表/创建/轮换/删除（admin）
   └─ 设置        存储/检索/LLM/Agent/捕获 → 保存并重启
```

**dsh-prime-memory**（三入口、13 Tab）：

```text
DSH 设置 → 记忆（13 Tab）
├─ 概览 / 记忆 / 冲突 / 场景 / Hall / Room / 图谱
└─ 画像 / 成本 / 日志 / 来源 / 外部记忆 / 技能

DSH 侧栏 → 记忆库（ExplorerPage）
├─ 查询：记录列表 + 条目展开（就地，不自动跳图）
└─ 图：2D（G6）/ 3D（Scene3D）+ 右侧关联详情

DSH 输入栏 → Pill 浮层（WingWheel）
├─ 会话闸：启用 / 关闭 / 排除
├─ 档位：日常 / 智能 / 工作
├─ 注入：跟随全局 / 开 / 关（只写）
├─ 八边形域轮：8 角锁定 / 中心全域
└─ 会话信息：召回命中、攒批进度、记忆数
```

**OpenViking Web Studio**（工作台 + 管理后台）：

```text
Studio
├─ 连接/引导：onboarding、connections、settings
├─ 工作台
│  ├─ home（概览仪表盘：上下文量/今日 Token/检索次数/趋势）
│  ├─ filesystem（viking:// 目录树 + 预览 + 上传 + 终端/Agent 面板 + 数据管理）
│  ├─ retrieval（模式/范围/类型/层级/阈值/时间/标签/sessionId + 结果）
│  ├─ sessions（会话列表 + 线程）
│  ├─ tasks（状态/类型/详情/取消/重试）
│  ├─ monitoring（健康/组件/observer）
│  ├─ request-logs（请求日志）
│  ├─ watches（定时/监听：启停/触发/编辑/历史）
│  ├─ skills / compile / agent-experience / vikingbot / arranger / memories
└─ 管理后台
   ├─ configuration（账号级）/ server（Root）
   ├─ users（用户/组/权限/记忆模板）
   ├─ gateway（connect/keys/profiles/upstreams/requests）
   └─ vikingbot 渠道 / oauth
```

## 4. 功能覆盖矩阵

> ✓ 有完整页面/交互；◐ 部分（只在 API、子面板或只读展示）；○ 规划中/应做；— 无。

| 功能域 | sg-mem | dsh-prime-memory | OpenViking |
|---|---|---|---|
| 首屏概览/仪表盘 | ✓ 卡片 | ✓ 统计瓦片 | ✓ 趋势/热力 |
| 目录/文件树浏览 | ○ 规划（文件即库，P0 必修） | —（记录列表，无文件树） | ✓ filesystem |
| 记忆条目列表 | ◐ 仅检索结果 | ✓ 记录 Tab | ✓ memories/files |
| 条目详情/全文 | ✓ 查看全文 | ✓ 展开详情 | ✓ 文件预览 |
| 在线编辑 | ○ 规划（P0：正文 + front-matter） | ◐ 退场/恢复；正文靠 md 投射 | ✓ 文件/Arranger 编辑 |
| 基础检索 | ✓ | ✓ | ✓ |
| 高级过滤 | ○ 规划（P0：type/tags/路径/时间/来源/置信度） | ✓ 类型/场景/Hall/Room/孤儿/退场 | ✓ 类型/层级/时间/标签/scope |
| 检索解释/调试 | ○ 规划（P0：explain + 调试页） | ◐ 召回追踪日志 | ✓ provenance/统计 |
| 关系图/图谱 | ○ 规划（P1：links 驱动的 2D 邻域图） | ✓ 图谱 Tab + 2D/3D Explorer | ✓ Arranger Context Graph |
| 会话/多轮 | ○ 规划（P1：agent-bot 多轮 + sessionId） | ◐（会话在宿主，Pill 只控制） | ✓ sessions/vikingbot |
| 会话内记忆控制 | ○ 规划（**客户端**：捕获/召回开关 + 工作区覆盖） | ✓ Pill | — |
| 任务队列 | ○ 规划（P0：runtime.db tasks + 任务页） | ◐ 重建/回填进度内嵌 | ✓ tasks |
| 监控/健康 | ◐ `/health` + 计数 | ◐ 概览统计 + DRSC 横幅 | ✓ monitoring |
| 请求日志 | ○ 规划（P0：runtime.db + 列表/详情） | ◐ 系统/召回/蒸馏追踪 | ✓ request-logs |
| 定时/监听 | ○ 规划（P1：runtime.db watches + 调度器） | — | ✓ watches |
| 成本/用量 | ○ 规划（P1：runtime.db usage + 成本页） | ✓ 成本 Tab | ✓ home 统计 |
| 用户管理 | ✓ 列表/创建/轮换/改密码/删除（admin API） | —（按工作区，不是租户） | ✓ users/groups |
| 权限/ACL | — | —（仅高权限开关） | ✓ permissions/ACL |
| 服务端配置 | ✓ 设置 + 重启 | ◐ 蒸馏/嵌入设置 | ✓ Root server config |
| 导入/导出/备份 | ○ 规划（P0：全库 zip + 备份/恢复 + 导入预览） | ◐ md 投射/快照 | ✓ 数据管理/pack |
| 技能/编译 | ○ 规划（技能 P1；编译 P2） | ✓ 技能 Tab | ✓ skills/compile |
| 外部来源 | — | ✓ 来源/外部记忆 | ✓ connectors/watches |
| 主题 | — | ✓ 浅/深/跟随 | ✓ 浅/深 |
| 多语言 | ○ 规划（P1：zh / en） | ✓ 10 语 | ✓ 中/英 |
| 移动端 | ◐ 导航折叠 | ◐ 随宿主 | ✓ 响应式 |
| 深链/URL 状态 | — | ◐ Explorer 事件 | ✓ 查询参数全量 |

## 5. 四个典型场景的对比

### 5.1 「找一条记忆」

- **sg-mem**：概览/检索 → 输入关键词 → 结果卡片（片段）→ 查看全文。没有列表、筛选、分页；找库靠搜索。
- **dsh-prime-memory**：设置「记忆」Tab → 类型/场景/Hall/Room/退场筛选 + 关键词 → 卡片展开详情（证据链/来源）；或侧栏 Explorer 查询模式。
- **OpenViking**：filesystem 按 `viking://` 树定位，或 retrieval 按范围/层级/时间精确检索；结果可直接跳文件预览。

### 5.2 「看这条记忆和谁有关」

- **sg-mem**：只有 `links` 字段与决策关联，UI 不展示图。
- **dsh-prime-memory**：图谱 Tab（全图/邻域）+ Explorer 2D/3D，点节点看实体与来源记录。
- **OpenViking**：Arranger 的 Context Graph + Live Context 挂载检查器；filesystem 目录结构本身即关系。

### 5.3 「对话时让记忆生效」

- **sg-mem**：当前无自动注入；规划中的**服务端 agent-bot**（工具循环 + sessionId/history + steps/citations）承担多轮检索与处理，模型主动调工具。
- **dsh-prime-memory**：Pill 控制档位/注入/域锁定；`agent/pre-step` 自动注入并在会话流显示「上下文注入 · memory」。
- **OpenViking**：会话在 `/sessions`，Bot 侧自动管理上下文；无“输入栏级”记忆开关。

### 5.4 「出问题怎么排」

- **sg-mem**：`/health` + 概览计数 + 服务日志（文件/终端）。
- **dsh-prime-memory**：日志 Tab（系统/召回/蒸馏追踪）+ 成本 Tab + DRSC 横幅 + 重建/回填进度。
- **OpenViking**：monitoring（组件/observer）+ request-logs + tasks + watches 历史。

## 6. 视觉与设计系统

| 维度 | sg-mem | dsh-prime-memory | OpenViking |
|---|---|---|---|
| 布局 | 左导航 + 右内容；移动端折叠顶部 | 设置页 Tab 栏 + 卡片；Explorer 全屏；Pill 浮层 | 顶部全局栏 + 侧栏；工作台/管理双分区 |
| 组件来源 | 手写 HTML/CSS + Bootstrap 静态 | 宿主 primitives + 自绘组件 | Tailwind + Base UI + TanStack + CodeMirror/React Flow |
| 主题 | 单浅色，CSS 变量 | 浅/深/跟随，主题令牌注入 | 浅/深，偏好持久化 |
| 动效 | 无（CSS 过渡） | Pill 粒子场/域轮换挡/浮层 clamp | 页面级过渡、图表/画布交互 |
| 信息密度 | 中（表单+卡片） | 高（13 Tab + 密集设置项） | 高（平台级，表格/树/画布并存） |
| 可访问性 | 基础语义标签 | 随宿主 | 组件库层（Base UI） |

## 7. 技术实现

| 维度 | sg-mem | dsh-prime-memory | OpenViking |
|---|---|---|---|
| 渲染 | 服务端拼 HTML 字符串，浏览器原生 JS | React 组件树，esbuild 单 bundle | React SPA，Vite + TanStack Router |
| 数据通道 | `fetch` → REST（Bearer token） | 宿主 RPC（`dsh-memory/*`） | OpenAPI 生成客户端 → REST |
| 状态管理 | 全局变量 + DOM 操作 | React state + 模块单例（intent/entry-state） | TanStack Query/Form/Table |
| 鉴权 | 密码登录 + token localStorage | DSH 会话内（无独立登录） | API Key/Root/Admin/User，sessionStorage/localStorage |
| 构建/部署 | 零构建，随服务发布 | 插件包内 `dist/client.js` | 独立静态 `dist/`，可同域反代 |
| 扩展方式 | 改 `webui.py` | 加 Tab/组件 + RPC | 加路由/feature + 组件库 |

## 8. 差距与借鉴（sg-mem 视角）

### 8.0 为什么文件树是 sg-mem 的必修课

sg-mem 的核心理念是「**文件记录记忆**」：数据目录本身就是产品形态，不是某个数据库的导出物。

```text
<data>/
├─ MEMORY.md            总览（生成物，只读）
├─ AGENTS.md            记忆员规范（可编辑）
├─ memories/
│  ├─ preferences/      偏好
│  ├─ entities/         实体
│  ├─ events/           事件
│  └─ experiences/      经验
├─ resources/           工作产出与资料
├─ decisions/           决策记录（只读、拒删）
├─ captures/            对话原始 JSONL（只读预览）
└─ .state/              配置/向量缓存（默认隐藏）
```

- **对比 OpenViking**：OV 是「虚拟文件系统 + 索引」，树是 `viking://` URI 的视图；sg-mem 是**真实文件系统**，树即数据，没有第二份真相。文件树不是“抄 OV 的 filesystem”，而是把核心理念产品化。
- **对比 dsh-prime-memory**：它为检索质量牺牲了文件树（记录列表 + 图谱）；sg-mem 反过来——**文件树是主入口，检索是加速器**。
- **用户价值**：按目录定位记忆、看到 front-matter、直接打开 Markdown、按项目/主题批量整理；与 git/编辑器/grep 的工作方式一致。

设计要求（按顺序落地）：

1. **只读优先**：左树右预览（Markdown 渲染或纯文本），`.state` 默认隐藏；展开才加载子目录，单目录分页。
2. **写操作收敛**：记忆条目**在线编辑**（正文 + front-matter，乐观锁）→ 原子写 + 重建 `MEMORY.md` + 失效向量缓存；`MEMORY.md` 只读；`decisions/` 只读；`captures/` 只读（可看末尾 N 行）。
3. **路径安全**：只允许库内相对路径，拒绝 `..`、绝对路径、符号链接；原生多租户下根目录由认证上下文决定，接口不接受任意根。
4. **一致性**：URI 即路径，重命名/移动要同步 links 与检索缓存；外部改动后重新扫描。
5. 运行数据不入树：用户/token、向量与索引、日志、请求数据属于**运行数据**，后续统一进 sqlite3 运行库（Python 标准库，不破坏零依赖）；文件树只展示记忆内容（jsonl 原文 + md 记忆/文档）。

6. **不做**：不做任意文件上传/二进制预览/在线 IDE；树只服务记忆库。

> 过滤设计：列表与检索共用过滤栏（类型 / 标签 any\|all / 路径前缀 / 更新时间 / 来源 / 置信度），状态同步 URL；点树目录 = 设 `path_prefix`。过滤先行、打分在后，纯过滤时不需要 query。

### P0（不改架构，直接提升）

1. **记忆库文件树 + 记忆浏览器 + 在线编辑**：左树右预览（目录树/面包屑/Markdown 预览），叠加列表视图（分页/类型/时间）与详情（front-matter/路径/更新时间）；**在线编辑**正文与 front-matter（Markdown 源码 + 表单，不引入编辑器库），保存走全量替换 + 乐观锁；删除走 `forget`。这是「文件记录记忆」的直接体现，优先级高于任何高级面板。
2. **高级过滤**：列表与检索共用过滤栏——类型、标签（any/all）、路径前缀、更新时间范围、来源、置信度；`path_prefix` 与文件树联动（点目录即过滤），过滤状态写 URL 便于分享/刷新恢复。
3. **检索解释/调试**：`explain=true` 返回 `scoring / keywordRaw / bm25 / vectorScore / vectorCoverage / matchedFields / ranks / filtersApplied / latencyMs`；后台「检索」页做三路对比（关键词 / 向量 / 融合）、命中字段、过滤条件回显与「为什么没召回」（被过滤 / 低于阈值 / 无向量）；最近检索可回放。对应 dsh 召回追踪、OV retrieval 详情。
4. **请求日志/最近活动**：中间件写 `runtime.db` 的 `requests` 表（requestId/路由模板/状态/耗时/用户/错误码，默认不存 body/query/token/IP）；后台「请求日志」页支持筛选、慢请求高亮、详情抽屉，并能关联到同 requestId 的检索日志与任务。对应 OV request-logs、dsh 日志 Tab。
5. **导入/导出/备份**：全库导出 zip（manifest + sha256）、按筛选导出、导入预览与冲突策略（skip/overwrite/new-id）、每日自动备份 + 手动恢复（恢复前自动快照）。导出不含 token/密钥；导入拒绝运行数据。
6. **保持左侧导航与零构建**：6 项扩到 8~10 项即可，不要 SPA 化。

### P1（需要少量后端配合）

5. **任务页**：capture/distill/rebuild 的进度与取消（对齐 dsh 的重建/回填进度、OV 的 tasks）。
6. **成本/用量**：蒸馏/agent/embedding 的调用数、输入输出与思考 token、耗时，按模型/来源/天聚合；`runtime.db` 的 `usage` 表 + 后台成本页（趋势/明细/估算费用）。
7. **设置分组与自检**：把现有设置拆「基础/检索/模型/捕获/服务」，每项带连通性测试（对齐 dsh 的嵌入/通道设置、OV 的 server config 分组）。
8. **首次引导后端化**：「完善信息」清单状态由后端返回 ok/warn/missing，而不是前端猜（对齐 dsh GuidePanel、OV onboarding）。
9. **多语言（zh/en）**：后台文案、日期/数字格式、错误提示；`t(key)` + `data-i18n`，切换即时生效并持久化；错误响应加 `code` 供前端映射。
10. **关系图（2D 邻域图）**：`links` 驱动，选条目看 1–2 跳邻域；点击跳详情、按类型过滤、可切「标签弱边」；不做 3D、不做图数据库、不做 LLM 自动抽实体。

11. **会话与多轮（agent-bot）**：`/api/agent/chat` 工具循环（maxSteps/citations/steps）+ `sessionId/history` 多轮；会话与消息入 runtime.db；管理台 Agent Bot 步骤折叠、引用跳转、新对话。
12. **会话内记忆控制（客户端）**：捕获开关（`turn/end` 是否上报）、召回/注入开关（自动注入是否生效）、工具可见性；优先级「会话级覆盖 > 工作区 `.ag-mem/config.json` > 全局设置」；设置页可视化，后续可做输入栏 Pill/命令。
13. **任务队列**：`runtime.db` 的 `tasks` 表 + 单进程 worker；列表/详情/进度/取消/重试；导入、导出、备份、恢复、重建、重嵌、蒸馏统一任务化。
14. **定时/监听**：`runtime.db` 的 `watches` 表 + 内置调度器；每日备份/清理、定期重嵌、记忆写入触发蒸馏；启停/手动触发/历史。
15. **技能（P1）**：`<data>/skills/` 下与 DSH 同格式的 `SKILL.md`；后台列表/查看/编辑/新建/导出到 DSH 技能目录；候选审阅可选。

### P2（视定位再决定）

16. **编译**：按过滤条件选源 + 模板（摘要/周报/wiki），由 agent-bot 读取并生成 `resources/compiled/` 下的 Markdown，带 `sources` 来源链接；走任务队列与定时任务。依赖 agent-bot 先落地。

### 明确不学

- 13 Tab 全量照搬（信息架构成本高、多数 Tab 与 sg-mem 定位无关）；
- 独立 SPA + 设计系统重写；
- 多连接/多身份凭据模型（sg-mem 是单服务、原生多租户 token）；
- 10 语全量国际化（先做 zh/en，其他按需再加）；
- 3D 图谱、Canvas 编辑器、CodeMirror 集成。

## 9. 一页速查

| 问题 | sg-mem | dsh-prime-memory | OpenViking |
|---|---|---|---|
| UI 在哪 | 服务 `/admin` | DSH 设置/侧栏/输入栏 | 独立 Studio |
| 谁用 | 服务管理员/用户 | DSH 使用者 | 平台用户/租户管理员 |
| 强项 | 简单、零构建、改配置快 | 会话内控制、记忆可见、图谱 | 全生命周期、治理、可观测 |
| 弱项 | 浏览/筛选/观测薄 | 无租户体系、无平台治理 | 重、依赖服务与模型 |
| 复杂度 | 806 行 | 22.5k 行 | 143k 行 |
| 文件树 | ○ 规划（主入口） | — | ✓ |
| 对 sg-mem 的价值 | — | 交互范式参考（Pill/Records） | 信息架构参考（导航/检索/任务） |

## 附录：事实出处

- sg-mem：`server/webui.py`（806 行；`data-tab` 6 项：概览/记忆检索/Agent Bot/决策/用户/设置）、`server/memory_server.py`
- dsh-prime-memory：`client/src/panel.tsx`（`TABS` 13 项）、`client/src/entry.tsx`（settings.section / conversation.input.left / sidebar.panellist+main）、`client/src/explorer/ExplorerPage.tsx`（查询/图，默认 3D）、`client/src/pill/WingWheel.tsx`（会话闸/档位/域轮）、`locale/*.json`（10 语）
- OpenViking：`web-studio/src/routes/*`（home/filesystem/retrieval/sessions/tasks/monitoring/request-logs/watches/skills/compile/agent-experience/vikingbot/arranger/memories + admin/*）、`web-studio/package.json`（TanStack/Base UI/Tailwind/CodeMirror/React Flow）、`web-studio/README.md`
- 关联文档：`AiWork/dsh-prime-memory-ui.md`、`AiWork/openviking-ui.md`、`AiWork/后台功能规划.md`

> 说明：OpenViking 页面能力来自 `web-studio/src/routes` 与功能目录的静态梳理，未逐页启动联调；矩阵中的 ◐ 表示“存在但不在主路径/仅子面板”。
