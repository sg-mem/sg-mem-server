# 对话自动捕获（sg-mem）

> 目标：对话不靠人记，自动变成可回溯的原文；原文与元数据分层，蒸馏可开关。
> 结构版本：`sgm.capture/v2`（2026-12，封闭开发，不读旧 `captures/YYYY-MM-DD.jsonl`）。

## 架构

```
DSH session/event ──► dsh-sg-mem-client lib/capture.js ──┐
                                                         ├─ POST /api/v1/capture ─► sg-mem server
其它 agent（自行接入）──► sg-mem captures <file.jsonl> ─┘        ├─ user/<uid>/captures/<server>/<Y>/<M>/<D>/<agent>/<session>.jsonl
                                                                  ├─ 同名 .meta.json（文件级元数据）
                                                                  └─ 可选 LLM 蒸馏 → memories/*.md
```

- **谁捕获**：DSH 插件订阅宿主 `session/event`；其它 agent 用 CLI 自行调用（不挂宿主钩子）。
- **谁落盘**：服务端（唯一写入者）。客户端只发 HTTP，不写记忆库。
- **谁脱敏**：服务端 `redact.py`（SK/AWS/Bearer/GitHub/私钥/密码等 → `[REDACTED:*]`）。
- **蒸馏**：默认关。`llm.enabled=true` 且 `capture.autoDistill=true` 才自动跑；失败只加 `note`。
- **不索引**：captures 不进 `memory_search` / `.state/vectors.json`；原文是证据层。

## 目录结构

```text
<data_root>/spaces/<space_id>/user/<uid>/captures/
  <server_id>/
    <YYYY>/
      <MM>/
        <DD>/
          <agent>/
            <session>.jsonl      # 一行一轮（sgm.capture/v2）
            <session>.meta.json  # 文件级元数据
```

示例：

```text
.../user/admin-7539ca/captures/linux-dev/2026/12/15/lead/session-fdff6ea2-….jsonl
.../user/admin-7539ca/captures/linux-dev/2026/12/15/lead/session-fdff6ea2-….meta.json
```

规则：

- 日期按 `occurredAt`（轮次发生时间）转**服务端时区**；缺失回退 `receivedAt`。跨天同一 session 会拆到两个日目录。
- `server_id` = payload `server`（客户端 `machine.id`，缺省 hostname；CLI 缺省机器 hostname）；缺失回退 `unknown-server`。
- 每段路径做 slug：保留 `[a-z0-9.-]`、其他字符换 `-`；被改写/截断时追加 `<sha256(原值)[:8]>`；拒绝 `.`/`..`/空段。**原始值完整写在记录里**。
- agent 取 `agent.name`（宿主显示名/团队名）→ `agent.preset` → `agent.id` → `source`；DSH 当前没有团队显示名时用 `agentPreset`。
- `agent.kind` 取 DSH `session.header.origin`（`subagent/side/rewind`），否则 `primary`。

## 上报（`POST /api/v1/capture`）

```json
{
  "sessionId": "session-…", "turn": 3, "cwd": "/data/ai/sg-mem",
  "pwd": "/data/ai/sg-mem", "title": "会话标题", "source": "dsh",
  "server": "linux-dev",
  "project_id": "github.com-…",
  "occurredAt": "2026-12-15T16:51:40+08:00",
  "sessionCreatedAt": 1765764000000,
  "agent": {
    "id": "session-…", "name": "lead", "preset": "lead", "kind": "subagent",
    "origin": "subagent", "parentSessionId": "session-parent", "delegationDepth": 1
  },
  "client": {"name": "@dongasai/dsh-sg-mem-client", "version": "0.6.6",
             "host": "dsh", "hostname": "linux-dev", "platform": "linux"},
  "model": {"provider": "deepseek", "model": "deepseek-chat"},
  "turnMeta": {
    "startedAt": "2026-12-15T16:51:40+08:00",
    "endedAt": "2026-12-15T16:51:58+08:00",
    "durationMs": 18000, "steps": 2, "reason": "completed",
    "interrupted": false,
    "usage": {"inputTokens": 1200, "outputTokens": 300, "totalTokens": 1500}
  },
  "messages": [
    {"id": "msg_…", "seq": 12, "role": "user", "content": "…", "time": 1765764000000},
    {"id": "msg_…", "seq": 14, "role": "assistant", "content": "…", "time": 1765764018000}
  ]
}
```

- `sessionId`、`messages` 必填；`messages` 非空数组。
- 新字段全部可选；缺 `agent` 时 `agent.id=sessionId`、`agent.name=source`、`agent.kind=primary`。
- 未知顶层字段会收进 `record.metadata`（`--meta` 传入的自定义元数据也能保留）。
- 服务端按 `capture.maxMessageChars` 截断，消息补 `chars/truncated/sha256`；`time` 归一为 ISO。
- 返回：

```json
{"ok": true, "stored": 2, "recordId": "cap_…",
 "path": "user/<uid>/captures/linux-dev/2026/12/15/lead/session-….jsonl",
 "metaPath": "...meta.json", "redacted": ["SK"], "projectId": "…", "spaceId": "sp_…"}
```

- 路径是相对空间根的路径（不返回本机 `data_root`）；开启 `autoDistill` 多带 `distilled`；捕获关闭/缺 `sessionId` → 400 + `{ok:false,note}`。

## 行记录（JSONL 一行 = 一轮）

```json
{
  "schema": "sgm.capture/v2",
  "recordId": "cap_…",
  "receivedAt": "2026-12-15T16:52:04+08:00",
  "occurredAt": "2026-12-15T16:51:40+08:00",
  "day": "2026-12-15",
  "author": "admin-7539ca",
  "authorName": "admin",
  "server": {"id": "linux-dev", "hostname": "linux-dev", "platform": "linux"},
  "agent": {"id": "session-…", "name": "lead", "preset": "lead", "kind": "subagent",
            "origin": "subagent", "parentSessionId": "session-parent",
            "delegationDepth": 1, "source": "dsh"},
  "session": {"id": "session-…", "title": "会话标题", "titleSource": "client",
              "createdAt": "2026-12-15T16:40:00+08:00", "turn": 3,
              "cwd": "/data/ai/sg-mem", "pwd": "/data/ai/sg-mem",
              "projectId": "github.com-…"},
  "client": {"name": "@dongasai/dsh-sg-mem-client", "version": "0.6.6", "host": "dsh"},
  "model": {"provider": "deepseek", "model": "deepseek-chat"},
  "turn": {"startedAt": "…", "endedAt": "…", "durationMs": 18000, "steps": 2,
           "reason": "completed", "interrupted": false,
           "usage": {"inputTokens": 1200, "outputTokens": 300, "totalTokens": 1500}},
  "messages": [
    {"role": "user", "content": "…", "chars": 2, "truncated": false,
     "sha256": "…", "id": "msg_…", "seq": 12, "time": "2026-12-15T16:51:40+08:00"}
  ],
  "stats": {"messages": 2, "chars": 170, "estimatedTokens": 58,
            "redacted": {"SK": 1}},
  "redacted": ["SK"],
  "source": "dsh",
  "capture": {"mode": "auto", "maxMessageChars": 4000, "redaction": "server"},
  "metadata": {"traceId": "trace-1"}
}
```

- `title` 为空时服务端用首条 user 消息前 24 字，并记 `titleSource: "first_user_message"`。
- `messages[].id` 优先宿主消息 id；缺省用 `seq:<事件序号>`。

## 文件级元数据（`<session>.meta.json`）

```json
{
  "schema": "sgm.capture.file/v2",
  "file": "session-….jsonl",
  "serverId": "linux-dev",
  "day": "2026-12-15",
  "agent": {"id": "session-…", "name": "lead", "preset": "lead", "kind": "subagent"},
  "session": {"id": "session-…", "title": "会话标题", "cwd": "...", "projectId": "..."},
  "client": {"name": "..."},
  "createdAt": "…", "updatedAt": "…",
  "firstOccurredAt": "…", "lastOccurredAt": "…",
  "turns": 5, "messages": 10, "chars": 4321, "estimatedTokens": 1203,
  "turnsByReason": {"completed": 4, "aborted": 1},
  "redacted": {"SK": 1},
  "bytes": 8192
}
```

- 写入时（同一文件锁内）先追加 JSONL 一行，再原子重写 meta（tmp + fsync + replace）。
- 读 meta 时校验 `bytes` 与文件大小；缺失/过期/损坏会自动从 JSONL 重建。列表、筛选、计数只看 meta。
- 同文件写用线程锁 + `fcntl.flock`（跨进程）保护；不同 session 落不同文件可并行。

## 读取

- `list_captures(space_dir, user_ids, day=, server=, agent=, session_id=, limit=)`：
  先按 `server/日期/agent/session` 定位文件（读 meta 过滤），再按需读命中 JSONL 返回轮次；
  返回项带 `serverId/agent/session/turnMeta/stats/path` 等元数据。
- `count_captures`：返回 `lines/turns/files/messages/servers/agents`。
- agent 工具的捕获检索走 `iter_capture_files(recent_days=7)`，不再假设 captures 目录下直接是 `.jsonl`。
- 后台接口 `POST /admin/api/spaces/{id}/captures` 支持 `day/server/agent/sessionId` 过滤。

## CLI（用户自行接入）

```bash
sg-mem captures session.jsonl \
  --meta '{"sessionId":"my-session-1","agent":{"id":"codex-main","name":"codex"},"server":"my-box"}'

sg-mem captures session.jsonl --meta-file meta.json
sg-mem captures session.jsonl --meta-file meta.json --dry-run   # 只打印请求体，不上报
```

会话文件 JSONL 支持两种形状（同一文件不要混用）：

1. 消息对象：`{"role":"user","content":"…","time":1765…}`（`content` 可为字符串或 `[{type:"text",text}]`；也接受 `text`）；按 user 消息切轮。
2. 轮次对象：`{"turn":1,"occurredAt":"…","turnMeta":{…},"messages":[{role,content}]}`。

`--meta` 必填且必须含 `sessionId`；`agent`/`server`/`title`/`cwd`/`pwd`/`project_id`/`occurredAt`/`turnMeta`
等字段会原样进入上报体；`source` 默认 `cli`、`captureMode` 默认 `cli`，`client` 默认
`@dongasai/sg-mem-cli`。未知字段由服务端收进 `record.metadata`。
CLI 是显式命令，不挂 agent 钩子；每个轮次一个 `POST /api/v1/capture`。

## 客户端纪律（DSH 插件）

- **冷启动保护**：只捕获插件启动之后的事件（恢复会话不倒灌历史）。
- **跳过记忆库会话**：决策会话的产出由决策流程记录，不当对话捕获。
- **失败不阻断**：上报失败只 warn（60s 节流），会话照常。
- **开关**：`enabled:false`（总开关）或 `capture.enabled:false` 跳过，调用时现读。
- 上报体带 `pwd`（工作区根）/ `project_id` 或 `project_hint` / `server`（`machine.id`）；
  服务端按 `scope.from_payload` 解析后落 `session.projectId/pwd` 与 `server.id`。
- 客户端还会带 `agent`（session header 的 preset/origin/parentSession/delegationDepth）、
  `client`（版本/平台/主机名）、`occurredAt`、`sessionCreatedAt`、`turnMeta`、`model`、消息 id/seq。

## 服务端配置

```json
{
  "capture": {"enabled": true, "autoDistill": false, "maxMessageChars": 4000},
  "llm": {"enabled": false, "baseURL": "https://…/v1", "model": "…", "apiKeyEnv": "…"}
}
```

## 验证

```bash
cd sg-mem-server && python3 -m unittest server.tests.test_capture -v
cd dsh-sg-mem-client && node probe/probe-capture.mjs
cd sg-mem-cli && npm test
```

真机：重启 DSH 后在会话里聊两轮 → `ls` 新层级目录出现 `<server>/<Y>/<M>/<D>/<agent>/<session>.jsonl` 与 `.meta.json`；
管理台空间详情的「对话捕获」页可按 server/agent/session 筛选，`stats.captures.lines/files` 随捕获增长
（`/health` 只返回服务状态；计数在空间详情/概览接口与 `count_captures` 里）。
