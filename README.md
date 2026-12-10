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
