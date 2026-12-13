# 对话自动捕获（sg-mem）

> 目标：DSH 里的对话不靠人记，自动变成可检索的记忆；原文可回溯，蒸馏可开关。

## 架构

```
DSH session/event ──► 客户端 lib/capture.js ──POST /api/v1/capture──► sg-mem server
                         （turn/end 聚合）                    ├─ user/<uid>/captures/YYYY-MM-DD.jsonl（脱敏原文）
                                                             └─ 可选 LLM 蒸馏 → memories/*.md
```

- **谁捕获**：DSH 客户端插件。订阅宿主的 `session/event`，按轮缓冲，`turn/end` 时聚合。
- **谁落盘**：服务端（唯一写入者）。插件只发 HTTP，不写记忆库。
- **谁脱敏**：服务端 `redact.py`（SK/AWS/Bearer/GitHub/私钥/密码等 → `[REDACTED:*]`）。
- **蒸馏**：默认关。`llm.enabled=true` 且 `capture.autoDistill=true` 才在捕获后自动跑；
  手动蒸馏走后台空间蒸馏（`POST /admin/api/spaces/{id}/distill`，产出待审批草稿）。
  client 域不开放 `/api/v1/distill`。失败只加 `note`，不影响捕获。

## 事件与消息提取

| 事件 | 用途 |
| --- | --- |
| `turn/start` | 轮次边界（游标） |
| `user/message` | 只收 `source.kind === 'user'`（跳过插件注入的上下文） |
| `assistant/message` | 只取 text block（跳过 tool_use 等） |
| `turn/end` | 聚合本轮并上报 |

消息正文 = `content` 里所有 `type:"text"` block 的拼接；单条最长 4000 字符（可配）。

## 上报契约（`POST /api/v1/capture`）

```json
{
  "sessionId": "…", "turn": 3, "cwd": "/data/ai/dsh/xxx", "title": "会话标题",
  "source": "dsh",
  "messages": [
    {"role": "user", "content": "…", "time": 1765…},
    {"role": "assistant", "content": "…", "time": 1765…}
  ]
}
```

返回 `{ok, stored, path, redacted, note?, distilled?}`。

## 存储

```
<data_root>/spaces/<space_id>/user/<uid>/captures/YYYY-MM-DD.jsonl  # 每天一个文件，一行为一轮
```

```json
{"receivedAt":"…","sessionId":"…","turn":3,"cwd":"…","title":"…","source":"dsh",
 "projectId":"github.com-sg-mem-dsh-sg-mem-client","server":"linux-dev","pwd":"/data/ai/sg-mem/dsh-sg-mem-client",
 "messages":[…],"redacted":["SK"]}
```

- 捕获文件不参与 `memory_search`（原文是证据层，不是提炼后的记忆）；
  需要时人工/脚本读 JSONL，或由后台空间蒸馏/内部流程提炼成条目（client 不开放 `/api/v1/distill`）。
- `.state/vectors.json` 不索引 captures，避免把原始对话当记忆污染检索。

## 客户端纪律

- **冷启动保护**：只捕获插件启动之后的事件（恢复会话不倒灌历史）。
- **跳过记忆库会话**：决策会话的产出由决策流程记录，不当对话捕获。
- **失败不阻断**：上报失败只 warn（60s 节流），会话照常。
- **开关**：`enabled:false`（总开关）或 `capture.enabled:false` 跳过，调用时现读、双向生效。
- **作用域**：上报体带 `pwd`（工作区根）/ `project_id` 或 `project_hint` / `server`（`machine.id`），
  服务端按 `scope.from_payload` 解析后落 `projectId`/`server`/`pwd`；`project_id` 留空时
  由 `project_hint` 推导（与 `recall`/`write` 同一份规则）。

## 服务端配置

```json
{
  "capture": {"enabled": true, "autoDistill": false, "maxMessageChars": 4000},
  "llm": {"enabled": false, "baseURL": "https://…/v1", "model": "…", "apiKeyEnv": "…"}
}
```

## 验证

```bash
cd server && python3 -m unittest tests.test_capture -v   # 落盘/脱敏/蒸馏/HTTP
node probe/probe-capture.mjs                             # 事件聚合/跳过/失败降级
```

真机：重启宿主 → 在任意会话里聊两轮 →
`curl -s 127.0.0.1:31799/health | jq .capture` 应看到 `lines` 增长，
`ls <data_root>/spaces/<space_id>/user/<uid>/captures/` 出现当天 jsonl。
