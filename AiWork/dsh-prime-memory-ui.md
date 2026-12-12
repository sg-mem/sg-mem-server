# dsh-prime-memory UI 功能项调研

> 调研对象：`/data/ai/dsh/dsh-prime-memory`（只读静态梳理）
> 版本/形态依据：`dsh.plugin.json`（`v0.31.5`）、`package.json`、`cordis.patch.yml`、`client/src/*`、`src/contract.ts`、`src/config.ts`、`README.md`
> 更新时间：2026-12-12（对照 v0.31.5 代码复核「13 Tab / 记忆库 Explorer / 输入栏 Pill」三处，修正旧稿与代码不一致的描述）
> 三项目（sg-mem / dsh-prime-memory / OpenViking）横向对比见 [三项目UI对比](三项目UI对比.md)。

## 1. 产品定位

- **产品名/包名**：`dsh-prime-memory`（DSH 插件）。
- **定位**：DeepSeek Harness 的**分层蒸馏记忆插件**。对话在后台自动完成 `L0 捕获 → L1 原子记忆抽取 → L2 场景整合 → L3 画像蒸馏`，并在模型每一步前自动把相关记忆注入上下文。
- **核心能力面**：
  - 自动记忆：捕获对话、抽取记忆、场景整合、画像蒸馏。
  - 自动召回：按会话/全局策略在模型步骤前注入相关记忆。
  - 可视化管理：在 DSH Web GUI 中提供设置分节、输入栏会话控件、记忆库页面（2D/3D 图谱 + 记录查询）。
  - 运维/治理：重建、反刍、回填、导出同步、冲突裁决、成本观测、日志追踪、外部来源接入等。
- **部署形态**：DSH 插件组合包（`dsh.plugin.json` + `cordis.patch.yml`），安装后自动挂载插件行；客户端 bundle 为 `dist/client.js`，宿主侧为 `dist/index.js`。

## 2. UI 入口与页面结构

### 2.1 宿主槽位/入口（`client/src/entry.tsx`）

| 入口 | 宿主座位 | UI 形态 | 说明 |
|---|---|---|---|
| 设置面板 | `settings.section`（唯一设置座位，id=`dsh-memory`，label=记忆） | 顶层“记忆”分节页 | 只挂这一处；代码明确避免同时挂 `settings.plugins.tab` / `settings.plugin.item` 导致重复出现。 |
| 会话记忆控件 | `conversation.input.left` | 输入栏左侧 `MemoryModePill`（胶囊按钮 + 浮层） | 会话级记忆档位/注入/提取/域锁定/排除等快捷控制。 |
| 记忆库入口（新宿主） | `sidebar.panellist` + `main`（同 id/key：`dsh-memory-explorer`，行序 7） | 侧栏工具行 + 主栏整页 `ExplorerPage` | 0.1.7+ 双形态；可由布局服务 `selectPanel` 打开/关闭。 |
| 记忆库入口（旧宿主回落） | `sidebar.footer.action` | 底栏按钮 + `NModal` 弹窗承载 `ExplorerPage` | ≤0.1.5 无 panellist/main 时的回落。 |
| 深链/外部打开 | `window` 事件 `dsh-prime-memory:open-explorer` | 由面板控制器回执 ack | 支持 `mode=entry/2d/3d`，由插件主人统一处理。 |

补充：
- 客户端通过 `slots` 注入挂载；`connection` 按需懒取用于 RPC（`makeRpc`）。
- 有一次性诊断：座位未声明会在 Console 警告（避免静默消失）。
- 记忆库入口可被“概览”里的 `explorerEnabled` 开关控制显示/隐藏。

### 2.2 设置页内部结构（`client/src/panel.tsx`）

- 标题：`记忆 (Memory)`；简介：L0~L3 分层蒸馏记忆。
- 顶部固定区块（按代码顺序）：
  1. **LLM 费用/端点/可联动插件提示卡**（`LlmCostNotice`，分页卡，需“我已知晓”才消失）。
  2. **“重新查看引导”按钮**（同时重置引导与费用提示）。
  3. **首次使用引导面板**（`GuidePanel`，本地跳过标记控制）。
  4. **DRSC 依赖状态横幅**（`DrscHealthBanner`，跨 tab 全局可见；ok 时可不占位）。
  5. **皮肤切换**：浅色 / 深色 / 跟随（持久化 localStorage，应用主题令牌）。
- Tab 栏（13 个，`panel.tsx` 的 `TABS` 常量固定注册、**全部渲染**）：

| # | key | 名称 | 主要内容 | 功能门控（Tab 不隐藏，内部给引导） |
|---|---|---|---|---|
| 1 | `overview` | 概览 | 开关/蒸馏/嵌入/重建/反刍/回填/统计 | — |
| 2 | `records` | 记忆 | L1 列表、筛选、详情、退场/恢复 | 写操作需 `memoryMutate` |
| 3 | `conflicts` | 冲突 | 冻结冲突队列、四种裁决 | 需 `conflictFreeze` |
| 4 | `scenes` | 场景 | L2 场景卡与正文 | `l2.enabled` |
| 5 | `rooms` | Hall | Room 大类分组、注册/改名/合并/退役 | 写操作需 `memoryMutate` |
| 6 | `room` | Room | 单 Room 视角管理 | 写操作需 `memoryMutate` |
| 7 | `graph` | 图谱 | 全图/邻域子图、实体详情 | `graphEnabled`（投影）/`toolGraph`（工具） |
| 8 | `persona` | 画像 | L3 画像只读 | `l3.enabled` |
| 9 | `cost` | 成本 | 蒸馏 token 趋势与分层统计 | 有账本即可 |
| 10 | `log` | 日志 | 系统/召回/蒸馏追踪 | `trace.enabled` |
| 11 | `connect` | 来源 | 外部来源登记与扫描预览 | `memport.enabled` |
| 12 | `ext` | 外部记忆 | 外部驱动配置/同步/导入 | 驱动可用性 |
| 13 | `skills` | 技能 | 候选/活跃技能审阅与晋升 | `skills.enabled` |

- 顺序不是随意的：「冲突」紧跟「记忆」——冻结开启后队列里是待办，藏太深等于没有（代码注释原话）。
- 面板底部：常驻 star 行（仓库链接/求星话术，可收起）。

## 3. 各页面/Tab 功能项

### 3.1 概览（OverviewTab）

**定位**：总控台（开关、蒸馏/嵌入/重建/回填运维、统计）。

- **两轴启动/运行控制（会话默认行为）**：
  - “注入的状态记忆”：总开关（映射 `recall`）；下次启动模式 `last/on/off`（`injectBootMode`）。
  - “提取的状态记忆”：总开关（同时切 `capture`+`distill`）；下次启动模式 `last/on/off`（`extractBootMode`）。
  - 细分开关：`捕获`（L0）、`蒸馏`（L1/L2/L3）。
  - 说明：滑条控制“下次启动初值”；拨定会即时同步本会话（由服务端设置逻辑处理）。
- **高权限模式**：`memoryMutate` 开关（模型写删记忆工具 + 面板删除/退场等高权限操作门）。
- **蒸馏设置区（DistillSettings）**：见第 5 节“模型/服务设置”。
- **嵌入区（EmbeddingSection）**：见第 5 节“模型/服务设置”。
- **重建面板（RebuildPanel）**：从 L0 重蒸 L1/L2/L3（确认、进度、取消、错误/二次确认）。
- **反刍整理（RuminatePanel）**：冲刷未蒸馏缓冲并执行 L1→L2→L3 + 标注重标定（确认、分阶段进度、取消）。
- **高级设置（折叠）**：
  - 外部同步运行时档位（`extSyncMode`：跟随部署/shadow-read/push-only/two-way）。
  - 推送/拉取/允许硬删（`extPushEnabled`/`extPullEnabled`/`extAllowHardDelete`，硬删二次确认）。
  - L0 捕获脱敏（只读显示部署配置 `capture.redactSecrets`）。
  - 记忆库入口显隐（`explorerEnabled`）。
  - 知识图谱投影开关（`graphEnabled`，首次开启前预估代价并确认；与“图谱工具”不同）。
  - 蒸馏外部记录隔离（`extImportIsolate`，默认开）。
  - 存量回填/进阶功能开关：关键词回填、重蒸馏整形、md 反向同步、外部记忆来源 Connect。
  - 存量回填并行度滑块（1-3，映射 `backfillConcurrency`）。
  - 工具暴露开关（控制模型可见工具组）：Room/Graph/反刍/冲突裁决/写入与删除/技能；另有图谱管理/旧名兼容组只读展示（默认关，需改配置）。
- **存量维护（BackfillSection）**：
  - Wing 回填（给未打标存量补 wing；轮询 `wing-overview.unlabeled`）。
  - 关键词回填（`keyword-backfill`，需启用；显示扫描/进度/失败/中止状态）。
  - 重蒸馏整形（`redistill-backfill`，需启用；显示写回/留原文/失败/中止）。
  - 仅当“蒸馏总开关开启”时允许执行；支持 probe 恢复轮询、中止请求。
- **底部状态区**：
  - 计数瓦片：L0 今日消息 / L1 原子记忆 / L2 场景块 / 待重试消息。
  - 明细行：数据目录、插件版本、默认档、L1 累计抽取、L3 画像字符/未生成、上次 L1/L2/L3 时间、待 L2/L3 新记忆进度、工作区身份 mode（可选）。
  - 降级提示：`stats.message !== 'running'` 时显示“记忆存储降级中”。

### 3.2 记忆（RecordsTab，L1 记忆浏览器）

- **检索与筛选**：关键词搜索（回车触发）、类型筛选（动态目录）、场景筛选、Wing(Hall 属性通道)筛选、Room tag 筛选、孤儿记忆（无 Room 绑定）筛选、退场状态筛选（全部/仅活跃/仅已退场）。
- **列表展示**：卡片列表（时间、类型、scene、wing、family、tags、内容摘要）；展开后显示详情（id、memoryId、userId、source/sessionId、validity、dedup 证据链、来源 refs、草稿/置信度等）。
- **活跃记忆反馈**：可显示召回/命中/有用次数（usageSummary）。
- **高权限操作**：
  - 顶部“高权限：开/关”（`memoryMutate`）。
  - 勾选条目并“退场勾选记忆”（软删，单次最多 200 条；可在已退场区恢复）。
- **已退场区（折叠）**：查看退场记录、恢复（reclaim）、分页加载、刷新。
- **分页/状态**：加载更多、总数、截断提示、错误提示、刷新场景/Room 选项。

### 3.3 冲突（ConflictsTab）

- **用途**：展示并裁决 `conflictFreeze` 产生的待人工裁决冲突对（补齐“可见队列”）。
- **列表信息**：待裁决总数、按类型分组（回滚/纠错/演进等语义分组）、pair id、创建时间、run id、复看次数/超时状态、推荐裁决。
- **冲突内容展示**：并排显示“LLM 建议胜方/败方”记录正文（含失效占位说明）。
- **裁决动作（四种）**：
  - 判胜方为真（败方退场，确认弹窗）
  - 判败方为真（胜方退场，确认弹窗）
  - 两者都保留
  - 稍后再看（defer，不关闭冲突，重置超时/累计复看）
- **状态**：刷新、处理中禁用、错误/结果 notice；未开启冻结时给出引导说明。

### 3.4 场景（ScenesTab，L2）

- 场景卡列表（默认收起，点击展开正文）。
- 显示 path、热度、更新时间、summary、content。
- 刷新；空态说明（累计 5 条新记忆后自动整合）。

### 3.5 Hall（RoomsTab，Room 分类管理）

- **定位**：Room 词表的大类/小类分组管理视图（UI 术语 Hall；与记忆 `metadata.hall` 域不同）。
- **查看/筛选**：按名称/别名过滤；Hall 分组折叠展开；显示每 Room 记录数、来源（预注册/自生长）、活跃/退役状态。
- **注册/收编**：注册 Room（slug/label/description）；收编自生长 Room。
- **改名/合并/归类**：行内 rename/merge 表单，先 dry-run 预览再确认执行；支持拖拽归类到 Hall（及点选兜底）。
- **编辑元信息**：修改显示名/归类说明。
- **退役/恢复**：退役 Room（可选连带退场其下记忆）；恢复。
- **记录浏览/导出**：展开 Room 查看记录（前 10 条等）；导出该 Room 记录 CSV。
- **权限门**：多数管理动作依赖高权限 `memoryMutate`。

### 3.6 Room（RoomTab，Room 级管理）

- **定位**：单 Room 视角管理（与 Hall 分离）。
- **功能**：注册/收编、改名（预览+执行）、更新显示名/说明、退役/恢复（可选连带退场记录）、展开查看 room 下记忆条目、导出记录 CSV、退场筛选与名称过滤。
- **权限门**：管理动作依赖高权限 `memoryMutate`。

### 3.7 图谱（GraphTab）

- **双视图**：全图 / 邻域子图（同一 `GraphCanvas`，数据裁剪不同）。
- **数据来源**：`dsh-memory/graph-preview`（full 一次拿种子榜+全图块+stats）；邻域由前端从 full 块 BFS 裁剪。
- **交互**：刷新；点击节点作为起点展开邻域；切换跳数；显示构建中进度（pendingJobs/total）。
- **可视化**：力导图（2D），节点按实体类型着色，支持拖拽/缩放/邻域高亮（由 GraphCanvas 实现）。
- **实体详情**：邻域态自动拉取 `graph-node-get` + `records-meta`，展示实体信息与来源记录。
- **关系清单**：起点直连关系列表（合并同对关系，显示类型/深度/因果标记等）。

### 3.8 画像（PersonaTab）

- 只读展示 L3 画像文本（字符数/未生成状态）。
- 手动刷新。
- 读取失败提示与重试。

### 3.9 成本（CostTab）

- **筛选/维度**：时间粒度（日/周/月）、层级筛选（全部/L1/L2/L3）、时间范围（含近 N 天）。
- **图表**：多模型折线趋势图（SVG，Y 轴输出 token）。
- **表格/统计**：层级×窗口统计、按模型明细、调用数/输入字符/输出 token/推理 token/均值/中位数等。
- **状态**：自动轮询刷新（5s）、错误提示。

### 3.10 日志（LogTab）

- **数据源切换**：系统日志 / 召回追踪 / 蒸馏追踪。
- **展示**：尾部最近 N 条（默认 200）日志；追踪事件格式化显示（召回命中/耗时/抑制，蒸馏层级/耗时/错误等）。
- **交互**：刷新；自动贴底到最新。

### 3.11 来源（ConnectTab，外部记忆来源/Connect）

- **用途**：登记外部记忆来源路径（路径指针，不复制正文入库）；只读扫描预览。
- **来源管理**：登记来源（id/kind/path/label）、退役/恢复。
- **扫描预览**：扫描全部来源；显示新/近重复/疑似冲突/重复计数、样本新记录、错误信息。
- **门控**：功能需 `memport.enabled`；登记/退役需高权限 `memoryMutate`。
- **边界**：实际导入由 agent 调 `memory_import`（本页不执行导入写库）。

### 3.12 外部记忆（ExtMemoryTab，外部记忆驱动）

- **用途**：管理外部记忆服务驱动（Mem0/Hindsight/OpenViking/Honcho/RetainDB/SuperMemory/Holographic/ByteRover/Mnemon-native 等）配置镜像与同步状态。
- **状态面板**：驱动列表、启用状态、同步状态/影子账/冲突队列/导入任务进度（按后端响应展示）。
- **配置写入（两段式/票据门控）**：驱动新增/编辑/移除（受 `ext-config-arm` 可用性与门控影响）；敏感字段（apiKey）不回显明文。
- **同步与导入控制**：可展示/触发探测、导入、冲突查看等（具体动作以 RPC 可用性与权限为准）；支持取消导入、续跑/重来等进度控制（`ext-import-status`）。
- **运行时开关同步显示**：外部同步模式、push/pull/hard-delete/isolate 等状态（与概览高级设置对应）。
- **安全提示**：总闸关闭时明确“无外呼/无同步”；硬删/关闸等高风险操作有确认语义。

### 3.13 技能（SkillsTab）

- **用途**：技能库（程序性记忆）人工审阅面。
- **列表/状态**：候选/活跃/已归档技能；显示覆盖会话数、证据条数、注入档位、固定状态。
- **操作**：晋升候选、归档、固定/取消固定、设置注入档（full/excerpt/hint）、立即检测历史（回灌存量）。
- **门控/提示**：`skills.enabled` 未开时显示启用引导；写操作需高权限 `memoryMutate`；自动晋升关闭时提示可手动晋升。
- **空态解释**：区分“无生产者/无 work_method 原料/未达跨会话阈值”等真实原因（避免误导）。

### 3.14 记忆库页面（ExplorerPage，侧栏整页/底栏弹窗共用）

**入口与形态**

- **0.1.7+ 双形态**：`sidebar.panellist` 工具行（行序 7）+ `main` 整页，id/key 同为 `dsh-memory-explorer`；由布局服务 `selectPanel` 打开/关闭。
- **≤0.1.5 回落**：`sidebar.footer.action` 底栏按钮 + `NModal` 弹窗承载同一个 `ExplorerPage`（不存在“老线功能缩水”）。
- **外部深链**：window 事件 `dsh-prime-memory:open-explorer`，`mode=entry|2d|3d`，可带 `recordId`；面板控制器把 `ack`（`ok/reason/detail`）写回事件，供跨 bundle 调用方同步判断（如 `dsh-brief-sidebar`）。
- **显隐**：概览「记忆库入口」开关（`explorerEnabled`）通过模块单例状态机即时生效，不重启；首读未完成前不挂载，避免“先闪出再拆掉”。

**内部布局**

- 顶部滑块：`查询` / `图`；进入默认 `查询`。
- **查询模式**：
  - `RecordPane` 占满（与设置页「记忆」Tab 同一 `list-records` 口径）。
  - 点记录**就地展开条目面板**，不自动跳图；跳图是条目面板里的显式「2D / 3D」按钮（用户裁定的跳转方式）。
- **图模式**：
  - 默认 **3D**（用户要求：进图默认 3D + 星空底）；可切 2D。
  - 2D：G6 力导星图；`egoRoot` 非空时只渲染 ≤3 跳邻域（客户端 BFS）。
  - 3D：`Scene3D` 自研投影，内部有自己的 ego 态（由 `emphasisId` 驱动，不用 2D 的 `egoRoot`）。
  - 图内搜索：实体名子串匹配 + 联想下拉，Enter 定位首个，未命中提示。
  - 右侧详情 `LinkPane`：可开关、可拖拽宽度（默认 380、最小 260、最大 55%），展示记录/实体/邻居/相关记忆四层。
  - 图例：按当前图里**真实出现**的 7 类实体着色（人/项目/组织/工具/地点/活动/概念）；颜色令牌按全表索引配，筛掉前面的类型不会让后面的串色。
  - 图统计/截断提示、刷新、错误态。

**数据源纪律**（三处固定端点，保证与设置页一致）

| 数据 | RPC | 说明 |
|---|---|---|
| 图块 | `graph-preview(mode:'full')` | 与设置页「图谱」Tab 同端点、同 caps |
| 关联 | `record-links` | 一次带回记录/实体/邻居/相关记忆四层 |
| 查询 | `list-records` | 与「记忆」Tab 同口径 |

**交互联动**

- 记录 → `record-links` → 高亮实体/打开详情；实体 → 邻域聚焦。
- 深链意图 `explorerIntent`：模块单例 + 单调 token；挂载前 `take()` 积压意图，已挂载靠 `subscribe` 当场切；`seenIntent` 防同一 token 重复应用（take 与 subscribe 可能同时到达）。

**展示约束**：整页只读——不写图、不改投影、不删记忆；写操作归各 Tab 自己。

**相关坑/文档**：3D 首帧闪烁与降级见 `docs/explorer-3d-flash-fix.md`；入口座位与挂载坑见 `docs/explorer-ui-entry-pitfalls.md`。

### 3.15 输入栏会话控件（MemoryModePill + WingWheel）

- **胶囊按钮（pill）**：`conversation.input.left` 座位；显示当前会话状态——智能/日常/工作、关闭、只写（注入关）、锁域（`记忆 · <域>`）、排除；点击展开浮层。浮层宽 196px，打开时按视口做位移 clamp，避免贴边。
- **会话闸三态（浮层顶部 segmented）**：**启用 / 关闭 / 排除**
  - `off`（关闭）：临时隐身，切回即恢复；捕获、蒸馏、召回全停。
  - `excluded`（排除）：持久阻断，该会话数据永不进入蒸馏（含全量重建/反刍也跳过），与 `off` 语义不同。
- **档位滑轨（三档，无 off）**：`日常 → 智能 → 工作`，默认智能；点阵粒子场强随档位变化（日常稀疏 / 智能满场 / 工作中强带水波）。
- **注入三态**：跟随全局 / 开 / 关；`关` = 只写（记忆照常沉淀，但不注入本会话），面文与 `off` 区分。
- **八边形域轮（WingWheel）**：
  - 固定正八边形，8 个顶点**离散换挡**（档位只能是整数 0–7，绝不停在边中）；点角/拖动松手 = 锁定该主题域，其余域由服务端硬过滤抑制。
  - 拖回中心 = 智能档（全域）；边中点留 3° 迟滞带防边界抖动，过中点即换挡（段落感）。
  - 激活块在「顶点 ↔ 中心」间阻尼滑动，无弹动/过冲。
- **边界选项**：是否包含未打标记忆（`hallIncludeUnlabeled`，默认开）、是否包含 general 跨域记忆（`hallIncludeGeneral`，默认关）。
- **会话信息区（`SessionInfoArea`）**：召回命中、攒批进度/挂起切片、本会话记忆数、消息数、检索降级注记等；浮层展开期间才轮询。
- **已移除**：`SessionRecalledArea` 不再渲染在输入区（召回展示由 brief-sidebar 接管，避免重复），组件文件保留以备回滚。
- **会话联动与稳健性**：按 `sessionId` 读 `session-mode-get` / 写 `session-mode-set`；`excluded` 是独立字段，切换不动档位，失败回滚并提示；请求序号（`seqRef`）防旧会话慢响应覆盖新会话；域显示名来自 `wing-overview` 下发的词表（服务端单一事实源），失败降级为角 id。
- **附带行为**：触发侧栏 icon patch、上下文占用 meter 接线（`meter/occupancy-indicator`）。

## 4. 关键交互与配置项

### 4.1 全局/会话控制语义（UI 可见）

- **注入（recall）**：控制是否把记忆/画像注入上下文。
- **提取（capture+distill）**：控制是否捕获对话并蒸馏为记忆。
- **会话闸（启用/关闭/排除）**：`off` 临时隐身、切回即恢复；`excluded` 持久阻断（重建/反刍也跳过）。档位滑轨只承载日常/智能/工作三档，`off` 不在滑轨里。
- **持久排除（excluded）**：标记会话数据永不进入蒸馏（含重建/反刍跳过语义），比 off 更强。
- **高权限模式（memoryMutate）**：模型写删工具与面板危险操作总闸。
- **冲突冻结（conflictFreeze）**：开启后去重冲突进入待裁决队列，不自动裁决。
- **图谱投影（graphEnabled）** vs **图谱工具（toolGraph）**：前者控制图谱生成/写投影，后者控制读图工具暴露。

### 4.2 关键运维交互

- **重建记忆**：确认后从 L0 重蒸；有进度、可取消；水位落差场景需二次 `force` 确认。
- **反刍整理**：不清库不改 L0，冲刷缓冲并做 L1/L2/L3/重标定；分阶段进度与耗时显示。
- **存量回填**：wing/关键词/重蒸馏整形三类任务；显示进度、可中止、可断点续跑（probe）。
- **外部存档（ArchiveSection，代码中存在）**：导出/对账/同步/孤儿归档/清理退役记录等 md 投射运维动作（带预算、进度、两步确认）。

### 4.3 可见性/个性化

- 皮肤：浅色/深色/跟随（localStorage）。
- 语言：UI 文案通过 `tr()`/locale 机制本地化（仓库含 `client/src/locales/*`）。
- 记忆库入口显隐：运行时开关 + 宿主座位动态注册/注销。

## 5. 与本地/远程模型或服务相关的设置（重点）

> 这一节是“模型选择/本地”语义的关键：本插件**不是内置一个本地 LLM**；它通过“宿主 LLM”或“可配置的 OpenAI 兼容 HTTP 端点”调用蒸馏模型；嵌入则支持“远程端点 / 插件托管本地模型 / 关闭”三态。

### 5.1 蒸馏 LLM 通道（`DistillSettings` -> `RouteChainEditor` + `ChannelEditor` + `BudgetInputs`）

#### A. 通道模式（`distillMode`，ChannelEditor）
- **跟随部署配置（空）**：使用部署配置（`config.llm.mode/baseURL/...`）。
- **复用宿主（host）**：复用 DSH 宿主 `ctx.llm`（与对话同 provider/model 路由，消耗宿主侧配额）。
- **直连端点（direct）**：插件原生 HTTP 直连 OpenAI 兼容端点（与宿主付费 API 解耦）。
  - 可填：`directBaseURL`（端点 URL）、`directApiKey`（API Key，写入后不回显明文，仅显示“已配置”）。
  - 仅当 `direct` 选中时显示端点/密钥编辑。
  - `direct` 未配置完整时会警告，并可能回退宿主路由链（UI 文案与 contract 注释均如此）。

**“本地”语义（蒸馏）**：UI 推荐“显式直连本地/局域网 OpenAI 兼容端点（Ollama/LM Studio/llama.cpp/vLLM/SGLang 等）”。这里的“本地”通常指**用户自己部署的本地服务端点**，不是插件内置模型。

#### B. 模型路由链（RouteChainEditor，global/L1/L2/L3）
- **范围分段**：全局默认 / L1（抽取+去重）/ L2（场景）/ L3（画像）。
- **每层实际优先级**：`运行时自定义层链 -> 部署 YAML 层链 -> 全局默认链`（逐级兜底）。
- **可编辑内容（运行时）**：
  - provider（供应商）
  - model（模型 id；可从目录选，部分场景可手输）
  - reasoningEffort（思考档位，如 off/low/high/xhigh/max 等，按模型能力显示）
  - 路由条目增删/排序（回退链）
- **状态标识**：自定义（运行时）/部署 YAML / 跟随全局。
- **用途**：把蒸馏任务按层路由到不同模型（可本地小模型、可宿主模型、可远端 API 模型），并设置回退。

#### C. 蒸馏预算/采样（BudgetInputs）
- **输出预算**：extract/dedup/l2/l3/graph 五项 token 上限（0=跟随默认）。
- **输入预算**：`distillMaxInputChars`（单次蒸馏输入字符上限，0=跟随配置）。
- **超时**：`distillTimeoutMs`（0=跟随配置）。
- **温度**：`distillTemperature`（`-1`=跟随配置；`0~2` 可设；`0` 是合法贪心解码）。
- UI 采用“草稿编辑 + blur/Enter 提交”的即时写入方式。

### 5.2 嵌入（语义检索）设置（EmbeddingSection）

#### A. 三态来源（`embedding-source-set`）
- **远程**：使用 OpenAI 兼容嵌入端点（HTTP 服务）。
- **本地**：使用插件托管的本地嵌入模型（设备上运行）。
- **关闭**：不启用语义检索（通常降级为关键词/FTS 相关能力，视系统状态）。

#### B. 远程嵌入（endpoint 配置，可编辑）
- 字段（运行时覆盖，写入 `settings-set`）：
  - `embedRemoteBaseURL`（端点 URL）
  - `embedRemoteModel`（模型名）
  - `embedRemoteDimensions`（维度，0=跟随部署）
  - `embedRemoteApiKey`（API Key，只写不回显）
  - `embedRemoteInputType`（`''/query/document`，非对称检索 input_type）
- UI 行为：URL/模型防抖提交；维度 Enter/失焦提交；API Key Enter/失焦提交后清空输入框；input_type 选择即提交。
- **“远程”语义**：是“配置的嵌入 HTTP 端点”；该端点可以是公网 API，也可以是局域网/本机上的 OpenAI 兼容服务（UI 以 URL 为准）。

#### C. 本地嵌入（插件托管本地模型）
- 展示本地模型卡片（模型名、维度、上下文、tags、磁盘占用/下载状态）。
- 支持下载/继续下载、取消下载、删除本地模型文件、应用本地模型。
- 显示运行时安装进度（`runtime-installer`，如 transformers 运行时安装阶段）与模型下载进度。
- 本地模型切换后会触发重嵌（reindex）流程；UI 显示重嵌进度与上次结果（处理数、失败、缺失前后对比）。
- **“本地”语义（嵌入）**：插件在本机下载并运行嵌入模型（本地推理），不是调用宿主对话模型，也不是远程 HTTP 嵌入。

#### D. 索引与重建状态展示
- 显示向量索引概况（L1/L0 已嵌入/总数/缺失/跳过）。
- 支持手动“重建索引”。
- 显示当前生效嵌入源与 active model/note。

### 5.3 与模型/服务相关但不属于“模型选择器”的设置

- **LLM 费用提示卡（LlmNotice）**：展示当前蒸馏通道现状（直连端点/宿主/跟随部署），强调费用风险与本地端点建议；仅展示与复制建议，不自动改配置。
- **日志/追踪**：可查看蒸馏追踪与召回追踪（用于判断模型调用效果/失败）。
- **成本看板**：按层/模型/时间观察 token 消耗（用于评估路由与模型成本）。

## 6. 代码依据（本次梳理重点文件）

- 入口与页面框架：`client/src/entry.tsx`、`client/src/panel.tsx`
- 设置页 tab：`client/src/tabs/OverviewTab.tsx`、`RecordsTab.tsx`、`ConflictsTab.tsx`、`ScenesTab.tsx`、`RoomsTab.tsx`、`RoomTab.tsx`、`GraphTab.tsx`、`PersonaTab.tsx`、`CostTab.tsx`、`LogTab.tsx`、`ConnectTab.tsx`、`ExtMemoryTab.tsx`、`SkillsTab.tsx`
- 模型/服务设置：`client/src/tabs/DistillSettings.tsx`、`RouteChainEditor.tsx`、`ChannelEditor.tsx`、`BudgetInputs.tsx`、`EmbeddingSection.tsx`、`client/src/LlmNotice.tsx`
- 运维子面板：`client/src/tabs/RebuildPanel.tsx`、`RuminatePanel.tsx`、`BackfillSection.tsx`、`ArchiveSection.tsx`
- 会话输入控件：`client/src/pill/MemoryModePill.tsx`、`WingWheel.tsx`、`modes.ts`、`SessionInfoArea.tsx`、`SessionRecalledArea.tsx`（已移出渲染、保留回滚）、`client/src/meter/occupancy-indicator.ts`
- 记忆库页面：`client/src/explorer/ExplorerPage.tsx`、`ExplorerEntry.tsx`、`entry-state.ts`、`intent.ts`、`RecordPane.tsx`、`LinkPane.tsx`、`Scene3D.tsx`、`client/src/tabs/GraphCanvas.tsx`、`client/src/tabs/graph-canvas-data.ts`
- 面板框架：`client/src/panel.tsx`（`TABS` 13 项）、`client/src/components/DrscHealthBanner.tsx`、`client/src/guide.tsx`
- 相关文档：`docs/explorer-ui-entry-pitfalls.md`、`docs/explorer-3d-flash-fix.md`、`docs/scale-ledger.md`
- 契约与配置：`src/contract.ts`、`src/config.ts`、`dsh.plugin.json`、`cordis.patch.yml`、`README.md`

## 7. 版本差异与已知坑（2026-12-12 补充）

| 事项 | 事实 |
|---|---|
| 记忆库入口版本差 | 0.1.7+ 用 `sidebar.panellist` + `main`；≤0.1.5 无这两个座位，回落 `sidebar.footer.action` 弹窗；两线共用同一个 `ExplorerPage`。 |
| 设置座位重复回归 | 曾同时注册 `settings.section` / `settings.plugins.tab` / `settings.plugin.item`，设置里出现三份「记忆」（2026-09-17 实测）。现只保留 `settings.section`，并加 3s 座位探测告警，避免“静默消失”。 |
| 入口即时显隐 | `explorerEnabled` 通过 `explorer/entry-state.ts` 模块单例即时生效（register/dispose 状态机），不需要重启；首读未确认前不挂载。 |
| 3D 默认与闪烁 | 图模式默认 3D 是用户裁定；早期首帧闪烁的修复与降级策略见 `docs/explorer-3d-flash-fix.md`。 |
| off 移出滑轨 | v5 起滑轨只剩日常/智能/工作，`off` 由浮层顶部「会话闸」三态承载；`excluded` 与 `off` 正交。 |
| 召回列表位置 | `SessionRecalledArea` 曾渲染在输入区浮层，现由 brief-sidebar 接管；组件文件保留，回滚只需恢复 `WingWheel.tsx` 的渲染行。 |
| DRSC 依赖 | 顶部 `DrscHealthBanner` 跨 Tab 全局；L0 正文已由 DRSC 插件承接，横幅异常时记忆读历史面会降级。 |
