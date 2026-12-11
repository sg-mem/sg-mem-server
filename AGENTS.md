# sg-mem 后端 · agent 约束

独立记忆服务（Python 3 标准库，零依赖）。DSH 客户端在同级仓库 `dsh-sg-mem-client`（本地路径见 `AGENTS.local.md`）；设计见 `docs/design.md`，捕获见 `docs/capture.md`。

## 硬约束

1. **只有本服务写记忆库**：条目、`MEMORY.md`、决策记录、捕获 JSONL 都由服务进程写。
   客户端只在「决策记录落盘时服务不可达」兜底写 `decisions/<id>.md`。
2. **只用标准库**：不引入第三方 Python 依赖；HTTP 用 `http.server`，embedding/LLM 用
   `urllib.request`。新增依赖必须先改本节并说明理由。
3. **写操作串行 + 原子替换**：`memory_store._LOCK` 内写文件，`tmp + os.replace`；
   `MEMORY.md` 是生成物，任何变更后重建。
4. **安全**：只监听回环地址；带 token 时 `/api/*` 必须校验 `Authorization: Bearer`；
   多用户模式（`users.py`）下令牌只存 SHA-256，按用户落到 `users/<id>/`，admin 才能调 `/api/users`；
   身份参数是 `Authorization: Bearer <user_token>` + `X-SG-MEM-User-Id: <user_id>`（不匹配 403）；
   `resolve_uri` 拒绝 `..`、绝对路径、非 `.md`；`memory_forget` 必须 `confirm: true`
   且拒绝删除决策记录。
5. **捕获与蒸馏解耦**：捕获默认只落原文 JSONL（脱敏后）；蒸馏是显式开关
   （`llm.enabled` + `capture.autoDistill` 或手动 `/api/distill`），失败不影响捕获。
6. **降级不抛**：向量不可用 → 关键词检索 + `note`；蒸馏失败 → 捕获照常落盘 + `note`；
   `/health` 不因任何异常而 5xx。
7. **契约变更要同步**：`docs/design.md` §5/§7、`dsh-sg-mem-client` 的
   `lib/memory-tools.js`、`README.md`、`server/tests/test_memory.py`。

## 目录职责

- `server/memory_store.py`：存储布局、front-matter、总览、决策记录、INDEX 迁移。
- `server/search_store.py`：切词/打分/向量融合；不建倒排索引（扫几百条毫秒级）。
- `server/embeddings.py`：OpenAI 兼容 embedding + 向量缓存。
- `server/memory_server.py`：路由/鉴权/CLI；`serve()` 供测试复用。
- `server/redact.py`：捕获脱敏（尽力而为，失败放行原文并返回 warning）。
- 待补：`server/llm.py`（chat completions）、`server/distill.py`、`server/capture.py`、
  `server/mcp.py`、`server/admin.py`。

## 验证

```bash
cd server && python3 -m unittest discover -s tests -v
```

每个新端点/模块都要有对应 unittest；HTTP 用 `serve(config)` 绑定 `port: 0` 实测。
