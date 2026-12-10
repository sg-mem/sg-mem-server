# 网页端安装向导（设计）

> 状态：**已实现**（2026-12-10）。`/setup` 四步向导 + `/api/setup/{status,test,apply,selfcheck}`；
> 实现范围为本文第 3–7 节，未做项见第 9 节。设计背景保留在文末。

## 1. 目标

第一次拿到 sg-mem 的人，不碰命令行、不手写 JSON，打开浏览器就能完成：

1. 选**储存目录**（单用户 / 多用户）；
2. 选**嵌入模型**（默认本地嵌入，可关闭或换远端 OpenAI 兼容端点）；
3. 配 **LLM 模型**（服务商、地址、模型名、密钥）；
4. 打开**功能开关**（对话捕获、自动蒸馏、服务器 agent、管理台）；
5. 一键写入配置、启动生效，并跑一遍**自检**。

产物只有一份：服务端 `.state/service.json`。向导不发明第二套配置格式，写的就是服务启动时读的那份。

## 2. 现状与差距

| 能力 | 现状 |
| --- | --- |
| 运行期管理台 `/admin` | 已实现：令牌登录、概览、检索、Agent Bot、服务器决策、用户列表 |
| MCP-HTTP `/mcp` | 已实现：initialize/ping/tools/list/tools/call，8 个工具 |
| 多用户 | 已实现：`users.json` + `users/<id>/` + admin API |
| 对话捕获 / 蒸馏 | 已实现：JSONL + 可选 LLM 蒸馏（默认关） |
| 服务器 agent（`memory_query` / `decision_solve`） | 已实现：检索 + LLM，未配置时降级为检索/明确报错 |
| 引导式安装 `/setup` | 已实现：储存目录 / 嵌入模型 / LLM / 开关，检测 + 应用 + 自检 |

差距只有一层「配置入口 + 检测 + 应用」：把现在需要手改 `service.json` / 命令行参数的步骤搬到网页。

## 3. 向导页面（`/setup`）

### 3.1 入口与安全

- 服务启动后打印 `setup → http://127.0.0.1:31799/setup`。
- **只在服务未完成初始化时开放**：`service.json` 里没有 `setup.completedAt` 时 `/setup` 返回向导；
  完成后 `/setup` 302 到 `/admin`（需要重装可用 `--reset-setup` 或删 `setup` 段）。
- 接受**回环地址**，或服务绑定到局域网时的**私网来源**（RFC1918）；公网来源 403。
  绑定 LAN 时请在初次安装后立即完成配置，避免同网段其他人抢先改配置。
- 安装阶段还没有用户令牌，向导 API 用一次性 `setupToken`：服务启动时生成、打印到 stderr、
  仅内存保存，页面加载时由服务端渲染进 HTML（同源，不落 URL）。

### 3.2 页面结构

单页四步 + 完成页，左侧步骤条，右侧表单；每步都有「上一步 / 下一步」，最后「应用并自检」。

```
① 储存      ② 嵌入模型      ③ LLM 模型      ④ 功能开关      ⑤ 应用/自检
```

## 4. 各步骤

### ① 储存目录

| 表单项 | 默认 | 说明 |
| --- | --- | --- |
| 模式 | 单用户 | 单用户：一个库 + 可选 token；多用户：注册表 + 每用户独立库 |
| 数据目录 | `$DSH_HOME/decision_library` 或 `~/.dsh/decision_library` | 绝对路径；不存在则创建 |
| 旧库迁移 | 自动检测 | 目录里已有 `MEMORY.md`/`decisions/` 且选多用户时，提示「迁移为第一个用户的库」 |

检测项：目录可写、磁盘剩余、是否已有库、是否已有 `users.json`。

### ② 嵌入模型（默认本地）

| 选项 | 值 | 说明 |
| --- | --- | --- |
| 默认：本地嵌入 | provider=local，`baseURL=http://127.0.0.1:11434/v1`，`model=bge-m3` | 走本机 Ollama / llama.cpp 的 OpenAI 兼容 `/embeddings`；不联网、不额外密钥 |
| 远端嵌入 | `baseURL` + `model` + `apiKey` | 任意 OpenAI 兼容嵌入服务 |
| 关闭 | `embedding.enabled=false` | 纯关键词检索，零依赖；默认行为 |

说明：服务端是 Python 标准库实现，**不自带模型权重**；「本地嵌入」指本机已跑好的嵌入服务，
向导负责探测与写入配置，不负责下载模型。探测失败可继续（自动按关闭处理，检索仍可用）。

检测项：`POST {baseURL}/embeddings` 发一条短文本，校验返回维度与 `model`。

### ③ LLM 模型

预设服务商（下拉）：OpenAI / DeepSeek / Ollama 本地 / 自定义 OpenAI 兼容。

| 字段 | 说明 |
| --- | --- |
| `baseURL` | 例如 `https://api.deepseek.com/v1` |
| `model` | 例如 `deepseek-chat` |
| `apiKey` / `apiKeyEnv` | 直接填密钥，或填环境变量名（推荐，避免密钥进文件） |
| `maxTokens` / `timeout` | 默认 1024 / 60s |

检测项：`POST {baseURL}/chat/completions` 发一条「回复 OK」，校验 choices 非空。
该配置同时用于：服务器 agent（`memory_query`/`decision_solve`）与捕获自动蒸馏（可选）。

### ④ 功能开关

| 开关 | 默认 | 对应配置 |
| --- | --- | --- |
| 对话自动捕获 | 开 | `capture.enabled` |
| 捕获自动蒸馏 | 关（需要 LLM） | `capture.autoDistill` |
| 服务器 agent | 开（需要 LLM 检测通过） | `agent.enabled` |
| 管理台 `/admin` | 开 | `admin.enabled`（预留） |
| 多用户 | 跟随① | `multiUser` |

## 5. 应用与自检

`POST /api/setup/apply`：

1. 合并写入 `.state/service.json`（保留 `adminToken` 等未在向导出现的字段；密钥不写进 HTML 日志）；
2. 写 `setup: {version, completedAt}`；
3. 返回 `restartRequired: true`（当前进程不会热载配置；由服务管理方式决定重启命令）；
4. 页面展示重启提示与手动自检按钮。

自检（重启后由页面轮询 `/api/setup/selfcheck`）：

- `/health` 通、`agent.enabled` 与实测一致；
- 临时写一条 `_setup-check` 记忆 → 读回 → 检索命中 → 删除；
- 嵌入开启时：`/api/memory/search` 返回 `mode` 含 `vector`；
- agent 开启时：`/api/memory/query` 返回 `mode=agent`。

## 6. API 草案

| 方法/路径 | 说明 |
| --- | --- |
| `GET /setup` | 向导 HTML（未初始化时）；已完成则 302 `/admin` |
| `GET /api/setup/status` | `{completed, dataDir, multiUser, usersExist, agentReady, embeddingReady, llmReady}` |
| `POST /api/setup/test` | `{kind: "storage"\|"embedding"\|"llm"\|"agent", config}` → 检测结果 |
| `POST /api/setup/apply` | `{config}` → 写配置 + `restartRequired` |
| `POST /api/setup/selfcheck` | 跑一遍读写检索/agent 自检 |

所有 `/api/setup/*` 都要求 `setupToken`（安装期一次性令牌），完成后该令牌失效。

## 7. 配置落盘示例

```json
{
  "multiUser": true,
  "capture": { "enabled": true, "autoDistill": false },
  "embedding": {
    "enabled": true,
    "provider": "local",
    "baseURL": "http://127.0.0.1:11434/v1",
    "model": "bge-m3"
  },
  "agent": { "enabled": true, "baseURL": "https://api.deepseek.com/v1", "apiKeyEnv": "DEEPSEEK_API_KEY", "model": "deepseek-chat" },
  "setup": { "version": 1, "completedAt": "2026-12-10T22:00:00+08:00" }
}
```

## 8. 实现记录（2026-12-10）

已按以下顺序落地，53 项后端单测覆盖：

1. `server/setup.py`：状态、probe、apply、selfcheck（纯函数 + 原子写，复用现有配置合并）；
2. 路由：`/setup`、`/api/setup/*`（回环限制 + setupToken）；
3. 页面：`webui.py` 增加向导（复用现有 CSS/JS 风格）；
4. 测试：状态机（未完成→完成）、非法路径、非回环 403、probe 超时、apply 保留未知字段；
5. 文档：README「安装」段、本文件状态改为已实现；
6. 真机：`/setup` 页面、setupToken、`/api/setup/status` 已验证（`completed:false` 时向导可用）。

## 9. 不做的事

- 不下载/管理模型权重（交给 Ollama 等外部服务）；
- 不在网页里改多用户令牌（用户管理仍在 `/admin` → 用户页 / admin API）；
- 不做 HTTPS/公网暴露；服务依旧只监听回环。
