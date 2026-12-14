# 网页端首次配置（登录后台后引导设置）

> 状态：**当前流程**（2026-12-12）。**`/setup` 独立安装向导已废弃**，替代方案是：
> 打开 `/admin` → 初始化管理员 → 登录 → 后台概览页「完善信息」清单逐项引导到「设置」页 → 保存即生效。
>
> - `/setup` 现在直接 **302 跳 `/admin`**，不再渲染向导页。
> - `/api/setup/*` 已删除（404）；新流程用 `/admin/api/bootstrap/*` 与 `/admin/api/config`。
> - `/admin` 自 v0.5.0 起是构建好的 Vue SPA（源码 `web/`）：页面是前端路由，刷新/深链可用；
>   镜像部署已带产物，源码直跑需先 `cd web && npm ci && npm run build`（否则 `/admin` 返回 503 构建提示）。
>   流程与接口不变，设置页保存后由前端遮罩 + 轮询 `/health` 确认重启完成。

## 1. 为什么改

| 旧（`/setup` 四步向导） | 新（后台内引导） |
| --- | --- |
| 独立页面，装完才进后台 | 只有一个入口 `/admin`，装与用在同一界面 |
| 向导一次性四步，配置错了要重进 | 「完善信息」清单常驻概览，随时看还缺什么、点「去设置」直达 |
| 独立安装流程 | 用管理员账号登录态调用 `/admin/api/config`（仅 admin） |
| 装完才见到后台 | 登录后立刻看到真实数据（本地概览/统计/检索） |
| 保存后要自己判断是否生效 | 保存即触发服务自重启，页面自动刷新回到概览 |

核心原则：**不再有第二个配置入口，也不再有第二套配置格式** —— 后台「设置」页写的就是服务启动时读的那份 `service.json`。

## 2. 首次使用流程

```
打开 /admin（或直接打开 /admin/setup）
  ├─ 还没管理员？ → 页面显示「初始化管理员」（用户名 + 密码）
  │     POST /admin/api/bootstrap/init-admin
  ├─ 已有管理员，打开 /admin/setup？ → 显示「初始化已完成」说明页 + 去登录 / 进入管理台
  └─ 已有管理员，打开 /admin？ → 登录（管理员密码，或用户令牌）
        │
        ▼
  概览页「完善信息」清单（6 项，见 §3）
        │ 点某项的「去设置」
        ▼
  设置页填表 → 保存
        │ 自动 POST /admin/api/restart
        ▼
  服务自重启 → 页面 2.5s 后自动刷新 → 概览清单勾选状态更新
```

判定依据：

- `GET /admin/api/bootstrap/status` → `{ok, hasAdmin, setupCompleted}`；`hasAdmin=false` 时后台只显示初始化表单。
- 初始化成功后用刚填的**管理员账号 + 密码**登录（`runtime.db` 里建 `role: admin` 账号，密码只存 hash；
  API key 只用于 client API，不能登录后台；后台登录对任意 active 用户开放）。
- 已存在管理员时 `POST /admin/api/bootstrap/init-admin` 返回 403「管理员已初始化，请直接登录」。
- 已初始化后打开 `/admin/setup` 不再重定向，而是显示「初始化已完成」说明页（去登录 / 进入管理台 + 忘记密码的兜底命令）。

**忘记后台密码**（唯一无需登录的兜底路径，在服务器上执行）：

```bash
python3 -m server serve --data-dir ~/sg-mem --reset-admin-password admin
# 按提示输入两次新密码；只改登录密码，已有 API key 不受影响
```

也可非交互：`--password '<新密码>'` 或环境变量 `SG_MEM_ADMIN_PASSWORD`（注意 `--password` 会出现在进程列表里，仅建议本地用）。
重置后管理台**不需要重启**即可用新密码登录（注册表每次请求都重新读取）。

## 3. 「完善信息」清单

概览页顶部常驻，标题带完成度（如 `4/6 已完成`）；未完成项显示「去设置」按钮，点击直接切到设置页并定位。

| # | 检查项 | 通过条件 | 未通过时提示 | 必填 |
| --- | --- | --- | --- | --- |
| 1 | 管理员已初始化并登录 | 健康检查返回当前用户 | 后台已可用 | 是 |
| 2 | 存储目录已设置 | `dataDir` 非空 | 请在设置中填写记忆库目录 | 是 |
| 3 | 检索方式已确认 | 未启用向量，或 `embedding.baseURL` + `model` 均已填 | 默认内置关键词检索，无需外部模型 | 是 |
| 4 | LLM 已配置 | `llm.baseURL` + `llm.model` | 未配置不影响存储/检索，但 Agent Bot 与自动蒸馏不可用 | 否 |
| 5 | Agent Bot 已确认 | 未启用，或 LLM 已配置 | 未启用；可在设置中开启（需要 LLM） | 否 |
| 6 | 对话捕获已确认 | `capture.enabled !== false` | 对话捕获已关闭 | 否 |

可选项目未配置时显示 ⬜ 而不是 ⚠️，避免误导成"必须填"。

## 4. 设置项说明

设置页（`/admin` → 设置）分基础与可选两块，全部写 `service.json`：

| 设置项 | 字段 | 默认 | 说明 |
| --- | --- | --- | --- |
| 存储目录 | `dataDir` | 启动参数 `--data-dir` 决定 | 数据根目录；每个空间是 `<data>/spaces/<space_id>/`，空间内分 `user/<uid>/` 与 `public/` |
| 检索方式 | `embedding.enabled` + `baseURL` + `model` | 关闭 | 关闭＝本程序内置关键词检索（零外部依赖）；开启＝OpenAI 兼容 `/embeddings`（可指向本机 Ollama/LM Studio，也可远程） |
| LLM | `llm.baseURL` / `model` / `apiKey` 或 `apiKeyEnv` | 关闭 | 用于 Agent Bot、自动蒸馏；密钥建议填环境变量名 |
| Agent Bot | `agent.enabled`（地址/模型回退 `llm`） | 关闭 | 开启后 `/agent/chat` 走工具循环（检索/读取/列表…），失败降级为检索；写工具另需 `agent.writeEnabled=true` 并在 `agent.tools` 里列出 |
| 对话捕获 | `capture.enabled` | 开 | 捕获只落脱敏原文 JSONL |
| 自动蒸馏 | `capture.autoDistill` | 关 | 需要 LLM；失败不影响捕获 |
| 管理员账号 | `adminName` / `adminPassword` | 不改 | 填写则更新当前管理员账号/密码 |

术语统一：

- **内置检索**＝本程序自带关键词检索，无模型、无外部服务。
- **向量检索**＝OpenAI 兼容 embedding 接口，地址可以是本机服务，也可以是远程 API。
- **LLM**＝OpenAI 兼容 chat 接口；本程序**不内置模型推理**。

## 5. 保存与生效

`POST /admin/api/config`（仅 admin）：

1. 合并写入配置文件（默认 `~/.sg-mem/service.json`，可用 `--config` 指定）；
   未在表单出现的字段（未知键）**保留**。
2. 有 `adminName`/`adminPassword` 时同步更新管理员账号。
3. 返回后页面立即调用 `POST /admin/api/restart` 触发进程自重启，2.5 秒后 `location.reload()`。

当前进程不热载配置：保存后必须重启才生效（systemd 部署时也可靠 `systemctl --user restart sg-mem`）。
重启后回到概览页看清单与 `/health` 即可确认。

## 6. 配置完成自检

| 检查 | 做法 | 期望 |
| --- | --- | --- |
| 服务存活 | `GET /health` | `ok: true`，版本正确 |
| 读写检索通路 | 检索页搜一条已知记忆；或写入一条 `note` 再搜 | 能搜到，`mode` 为 `keyword` 或 `hybrid` |
| 向量生效 | 检索响应 `mode` 含 `vector`/`hybrid` | 开启 embedding 后应出现；否则看 `note` 里的降级原因 |
| Agent 生效 | Agent Bot 页提问 | 回答上方出现「工具调用 N 次」；未配置时为 `mode: retrieval` + 证据 |
| client/admin 隔离 | 用 API key 调 `/admin/api/users` | 401 |

## 7. 与旧向导的接口对照

| 旧向导用法 | 现在怎么做 |
| --- | --- |
| `GET /setup` 打开向导 | 已删除（404），直接访问 `/admin` |
| `POST /api/setup/status` | `GET /admin/api/config`（admin session） |
| `POST /api/setup/test`（探测 storage/embedding/llm） | 保存后在检索页/Agent Bot 页实测；完整状态 `GET /admin/api/health` |
| `POST /api/setup/apply` | `POST /admin/api/config {...}` |
| `POST /api/setup/restart` | `POST /admin/api/restart` |
| `POST /api/setup/selfcheck` | §6 手工自检清单 |

> `/api/setup/*` 已全部删除（404）；首次初始化走 `/admin/api/bootstrap/*`。

## 8. 不做的事

- 不在网页里下载/管理模型权重（交给 Ollama 等外部服务）。
- 不在设置页改其他用户的令牌（用户管理仍在「用户」页 / `/admin/api/users`）。
- 不做 HTTPS/公网暴露建议；默认只监听回环，绑局域网时首次配置请尽快完成。
