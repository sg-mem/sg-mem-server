# sg-mem（简单记忆）· 记忆服务

**sg-mem** 是一个独立运行的本地记忆服务：Markdown 记忆库 + 关键词/向量检索 +
对话自动捕获 + 可选 LLM 蒸馏，对 DSH 插件与任何 MCP 客户端提供统一接口。

它是 C/S 里的 **S**：DSH 侧客户端在 [`dsh-sg-mem-client`](../dsh-sg-mem-client) 仓库，
其他 agent 直接接本服务的 MCP-HTTP。

```
DSH 插件 ──REST──► sg-mem 服务 ──► 记忆库目录（Markdown）
其他 agent ──MCP-HTTP──┘
```

## 快速开始

```bash
python3 server/memory_server.py --data-dir /data/ai/dsh/decision_library --port 31799
curl http://127.0.0.1:31799/health
```

零依赖：只用 Python 3 标准库（无需 pip install）。

## 目录

```
server/
  memory_server.py   HTTP 路由 / 鉴权 / CLI（/health、/api/memory/*、/api/decisions、/api/capture、/api/distill、/mcp、/admin）
  memory_store.py    Markdown 存储 + MEMORY.md + 决策记录
  search_store.py    关键词 + 可选向量融合检索
  embeddings.py      OpenAI 兼容 embedding
  redact.py          捕获脱敏
  tests/             python3 -m unittest
docs/
  design.md          架构 / 数据模型 / REST 与 MCP 契约
  capture.md         对话自动捕获
```

## 记忆库布局

```
<data_dir>/
  MEMORY.md              总览（服务重建）
  AGENTS.md              记忆员规范
  memories/{preferences,entities,events,experiences}/
  resources/
  decisions/             决策记录（插件写）
  captures/              对话捕获 JSONL（自动捕获，服务写）
  .state/                vectors.json / service.json / legacy-INDEX.md
```

## 启动方式

手工：

```bash
# 只给本机
python3 server/memory_server.py --data-dir ~/.dsh/decision_library --port 31799
# 绑定局域网地址（示例）
python3 server/memory_server.py --host 192.168.4.107 --data-dir /data/ai/dsh/decision_library --port 31799
```

推荐交给 systemd（退出/重启机器后自动拉起）：

```bash
cp deploy/sg-mem.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now sg-mem
```

## 网页管理台与安装向导

- 运行期管理台：`http://127.0.0.1:31799/admin`（令牌登录，含检索、Agent Bot、服务器决策、用户列表）。
- MCP-HTTP：`POST /mcp`（8 个工具，见 `docs/design.md` §7）。
- 服务端 agent bot 的工具规划：见 [`docs/agent-bot.md`](docs/agent-bot.md)（**规划稿**）。
- 安装向导：`http://127.0.0.1:31799/setup`（储存目录 / 嵌入模型 / LLM / 开关；仅回环、一次性 setupToken），
  说明见 [`docs/web-install.md`](docs/web-install.md)。

## 多用户（v0.3）

`multiUser: true` 时每个用户有独立令牌与独立记忆库：

```
<data>/users.json                 用户注册表（只存 token 的 SHA-256）
<data>/users/<id>/                该用户的 MEMORY.md / memories / decisions / captures
```

```json
{"multiUser": true, "adminToken": "adm_…", "capture": {"enabled": true}}
```

- 启动时若注册表为空，自动建 `admin` 账号，**明文令牌只在 stderr 打印一次**。
- 管理 API（仅 admin）：`GET /api/users`；`POST /api/users {"action":"create","name":"…","role":"user|admin"}`；
  `{"action":"rotate","id":"…"}`；`{"action":"delete","id":"…"}`（不能删最后一个 admin，目录保留归档）。
- 记忆 API：`Authorization: Bearer <用户令牌>`，只读写该用户目录；无令牌 401。
- `/health` 不带令牌只报 `auth: required`；带用户令牌报该用户统计（含 `user`）。
- 单用户模式（默认 `multiUser:false`）与 v0.2 完全一致。

## API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/health` | 健康、条目统计、向量/捕获状态 |
| POST | `/api/memory/{write,read,edit,search,list,forget}` | 记忆 CRUD 与检索 |
| POST | `/api/decisions` | 决策记录落盘 |
| POST | `/api/capture` | 对话自动捕获（插件 turn/end 上报） |
| POST | `/api/distill` | 用 LLM 把原文蒸馏成记忆 |
| POST | `/mcp` | MCP-HTTP（JSON-RPC） |
| GET | `/admin` | 管理 GUI |

契约细节见 [`docs/design.md`](docs/design.md) §5、§7。

## 配置

优先级：命令行 > 环境变量 > 配置文件（`--config` 或 `<data-dir>/.state/service.json`）。

| 键 | 环境变量 | 默认 |
| --- | --- | --- |
| `dataDir` | `DSH_MEMORY_DATA` | `~/.dsh/memory-library` |
| `host` | `DSH_MEMORY_HOST` | `127.0.0.1` |
| `port` | `DSH_MEMORY_PORT` | `31799` |
| `token` | `DSH_MEMORY_TOKEN` | 空（不鉴权） |
| `embedding.enabled/baseURL/model/apiKeyEnv` | — | 关闭 |
| `llm.enabled/baseURL/model/apiKeyEnv` | — | 关闭（蒸馏用） |
| `capture.autoDistill` | — | false（捕获默认只存原文 JSONL） |

示例（`<data-dir>/.state/service.json`）：

```json
{
  "port": 31799,
  "embedding": {"enabled": false, "baseURL": "https://newapi.2sxo.com/v1",
                "model": "bge-m3", "apiKeyEnv": "NEWAPI_WENDING_API_KEY"},
  "llm": {"enabled": false, "baseURL": "https://newapi.2sxo.com/v1", "model": "deepseek-v4.1-flash-eco"},
  "capture": {"autoDistill": false}
}
```

## 验证

```bash
cd server && python3 -m unittest discover -s tests -v
```

## 许可

MIT。
