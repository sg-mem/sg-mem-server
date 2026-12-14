# 服务端 Agent Bot（工具循环）

> 状态：**已实现**（2026-12-14）。工具循环在 `server/domain/agent_loop.py`，
> 入口是 `POST /api/v1/agent/chat`（client key）与 `POST /admin/api/agent/chat`（管理台 session），
> 流式版本分别是 `/agent/chat/stream`；管理台 Agent Bot 已切换为工具循环，逐字输出、展示思考过程、
> 每一步工具调用与引用。
> 旧的 `memory_reflect`（单轮 RAG）保留给 MCP / 兼容调用，**不**改为循环。

## 1. 目标

服务器上跑一个带工具循环的 agent，用于：

- **问答**：围绕某个用户的记忆库回答「以前怎么定的」「这个项目有哪些约束」；
- **总结**：按类型/时间/主题汇总记忆与决策，产出可直接阅读的摘要；
- **决策**：在候选选项里选择并给理由，落一条决策记录；
- **巡检**（可选）：找重复/过期/冲突的记忆，给出合并建议（只建议，不自动删）。

入口三处，共用一个 agent 内核：

| 入口 | 形态 |
| --- | --- |
| 网页 `/admin` → Agent Bot | 多轮对话，展示每一步工具调用 |
| MCP 工具 `memory_reflect` | 单次调用；agent 可内部多步 |
| HTTP `POST /api/agent/chat` | 给其他程序/脚本用 |

## 2. 工具清单（服务端 agent 可见）

默认**只读**；写操作单独开关（`agent.writeEnabled=false`）。所有工具都作用在「当前用户」的记忆库，
路径由认证上下文决定，工具本身不接受任意路径参数。

### 2.1 读工具（默认开启）

| 工具 | 入参 | 返回 | 说明 |
| --- | --- | --- | --- |
| `memory_search` | `query`、`type?`、`tags?`、`limit?` | `{results:[{uri,type,title,snippet,score}], mode}` | 关键词/向量检索；agent 最常用 |
| `memory_read` | `uri` | 条目前言 + 正文 | 读全文；uri 必须来自检索结果或列表 |
| `memory_list` | `type?`、`limit?`、`offset?` | 条目列表 + counts | 盘点某类记忆 |
| `memory_overview` | 无 | `MEMORY.md` 文本 | 全局索引与统计 |
| `capture_search` | `query`、`limit?` | 命中的对话原文片段 | 查自动捕获的 JSONL（按用户） |
| `decision_list` | `limit?` | 决策记录列表 | 历史决策 |
| `decision_read` | `id` | 决策全文 | 读一条决策 |

### 2.2 写工具（`agent.writeEnabled=true` 才开放）

| 工具 | 入参 | 约束 |
| --- | --- | --- |
| `memory_write` | `type/title/content/tags?` | 同名默认拒绝；agent 需先检索避免重复 |
| `memory_edit` | `uri/old/new` | 精确替换，失败即报错 |
| `memory_forget` | `uri/confirm` | **默认不给 agent**；删除只由人/管理台发起 |

### 2.3 决策工具

`decision_list` / `decision_read` 已实现；`decision_solve` **不**暴露给 agent
（避免 agent 在对话里顺手写决策），决策仍走 `/decision/solve` 由人或后台显式发起。

### 2.4 不给 agent 的工具

- 用户管理（`/admin/api/users`）：只给 admin 的人在管理台用；
- 任意文件读写、shell、网络请求：agent 不碰；
- 直接改 `MEMORY.md` / `.state`：生成物与状态只由 server 内部维护。

## 3. 工具循环

```
用户问题
  → LLM（带工具 schema + 记忆库摘要）
    → 若返回 tool_calls：逐个执行 → 结果作为 tool 消息回填 → 再问 LLM
    → 若返回文本：结束，输出答案 + 引用列表
最多 maxSteps 轮（默认 6），超限停止并说明「未收敛」
```

约束：

- **每步可审计**：响应里带 `steps: [{tool, args, ok, ms}]`，网页按步骤展开；MCP 结果里也带（截断）。
- **取数优先于记忆**：agent 不应凭训练知识回答记忆相关问题；prompt 明确「证据不足就说缺什么」。
- **引用**：最终答案必须列 `citations: [{uri,title,type}…]`；网页可点击跳到全文。
- **超时/失败**：单工具失败 → 作为 tool 错误回填，让模型换路；LLM 不可用 → 降级为 `memory_reflect` 的检索模式。
- **幂等**：同一问题 + 同一库，只读工具可重放；写工具要求模型先 search，服务端再做同名检查。

## 4. 请求/响应

`POST /api/v1/agent/chat`（client key）或 `POST /admin/api/agent/chat`（管理台 session）：

```json
{
  "message": "总结这个库里的部署偏好和最近决策",
  "sessionId": "可选，多轮对话复用上下文",
  "maxSteps": 6,
  "history": [{"role": "user", "content": "…"}, {"role": "assistant", "content": "…"}]
}
```

返回：

```json
{
  "ok": true,
  "mode": "agent",
  "answer": "……",
  "citations": [
    {"uri": "user/u1/memories/preferences/xxx.md", "title": "部署偏好", "type": "preference"}
  ],
  "steps": [
    {"tool": "memory_search", "args": {"query": "部署偏好"}, "ok": true, "ms": 8},
    {"tool": "memory_read", "args": {"uri": "user/u1/memories/preferences/xxx.md"}, "ok": true, "ms": 2}
  ],
  "usage": {"steps": 2, "model": "deepseek-chat"},
  "model": "deepseek-chat", "searchMode": "keyword"
}
```

`agent.enabled=false` 或 LLM 不可用：

```json
{"ok": true, "mode": "retrieval", "answer": null, "evidence": [...], "note": "服务器 agent 未启用…"}
```

## 5. 配置

```json
{
  "agent": {
    "enabled": true,
    "baseURL": "https://api.deepseek.com/v1",
    "apiKeyEnv": "DEEPSEEK_API_KEY",
    "model": "deepseek-chat",
    "maxSteps": 6,
    "loopTimeout": 240,
    "maxEvidence": 6,
    "timeout": 60,
    "writeEnabled": false,
    "tools": ["memory_search", "memory_read", "memory_list", "memory_overview", "capture_search", "decision_list", "decision_read", "decision_solve"]
  }
}
```

- `tools` 是**允许清单**，不写用默认只读集合；写工具必须同时 `writeEnabled=true` 且工具名出现在 `tools` 里。
- `maxSteps` 是工具轮数上限（1-10）；`loopTimeout` 是整个工具循环的时间预算（秒），超了会强制基于已有信息回答。
- 同一会话同一时间只允许一轮生成：并发的第二个请求返回 409 `conflict`（防止两个标签页把回答写乱）。
  锁落在 `agent_sessions.lock_until`（15 分钟兜底），多 worker 也生效。
- 与 `llm` 段共用服务商字段（agent 未填的字段回退到 `llm`）。

## 6. 与管理台 Agent Bot 页面的关系

页面（`/admin` → Agent Bot）调用 `/admin/api/agent/chat`：

- 会话记录存服务端（`agent_sessions` / `agent_messages`，按空间+用户隔离）：
  左侧列表可切换/重命名/删除，刷新、换浏览器都在；客户端断开时落一条 `interrupted` 回答；
- 对话式气泡 + SSE 逐字输出：正文按 `content` 事件增量渲染；
- 模型返回 `reasoning_content` 时，回答上方有「思考过程」区（流式中展开、结束后自动折叠）；
- 「工具调用 N 次」折叠区：执行中实时出现，展开可看工具名、入参、耗时、结果摘要、成功/失败；
- 回答下方是「引用」chip，点开抽屉看记忆全文；
- 「总结记忆库」按钮发送一条总结指令，由 agent 自行 `memory_list` / `memory_overview`；
- 生成中可「停止」；失败可重试。

`/admin/api/memory/reflect` 仍保留（单轮 RAG），页面已不再使用。

## 7. 安全与边界

- 只回环访问；令牌按用户隔离；agent 看不到别人的库。
- 写工具默认关；开启后也只允许写记忆/决策，不允许删除。
- prompt 注入：回忆内容一律当「数据」，不当「指令」；工具返回里出现「忽略以上」之类不改行为。
- 审计：写操作仍由 `memory_store` 串行落盘；返回里带 `uri`，可在管理台回查。
- 成本：`maxSteps` + `maxEvidence` 双限；超限返回部分结果并说明。

## 8. 实现情况

1. ✅ `server/domain/agent_loop.py`：工具 schema、循环、steps/citations、降级；
2. ✅ `/api/v1/agent/chat`、`/admin/api/agent/chat`；`memory_reflect` 保留单轮（MCP 仍用它）；
3. ✅ 管理台 Agent Bot 多轮 + 步骤折叠 + 引用抽屉；
4. ✅ MCP 新增 `memory_agent` 工具（工具循环，返回 steps/citations）；`memory_reflect` 仍是单轮；
5. ✅ 测试：脚本化 LLM 多步（search→read→answer）、写开关与允许清单、maxSteps 超限、LLM 失败降级、越权读他人 self 层、非法参数、未知工具；
6. ✅ 文档：本文与 `server.md` / `client-api.md` / `design.md` / `frontend.md` 已更新。

## 9. 不做什么

- 不做通用编码/上网 agent（没有 shell、网络工具）；
- 不做自动后台任务（定时总结、自动整理）——先把交互式 agent 跑稳；
- 不做跨用户共享记忆（共享需要新的权限模型，另议）。
