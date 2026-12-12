# sg-mem 人物画像（soul）

> 人物画像是**静态的性格、价值观、语气与默认行为偏好**，不是具体记忆。
> 接口契约见 [client-api.md](client-api.md) §3.10；召回机制见 [recall.md](recall.md) §5.1；
> 空间布局见 [server.md](server.md)。

## 1. 是什么 / 不是什么

| 是 | 不是 |
| --- | --- |
| 人物设定：性格、语气、价值观、边界、默认行为 | 具体事实、事件、偏好条目、项目知识 |
| 每层一个稳定文件；人提交、服务器 agent 合并 | 检索结果、蒸馏产物、对话捕获 |
| 会话开始时随召回注入「画像/系统提示」位置 | 记忆片段，不塞进 `text` 的召回列表 |
| 可审计（每次合并记 `soul.update`） | 每轮自动改写、模型自由生成 |

一句话：**soul 回答「这个人/团队是什么样」，记忆回答「发生过什么、知道什么」。**

## 2. 存储布局

```
spaces/<space_id>/
  user/<user_id>/SOUL.md      个人画像（self）
  public/SOUL.md              团队画像（space）
```

- `SOUL.md`：纯 Markdown，**不写 front-matter**；`updated` 取文件 mtime。
- 提交一次就由服务器 agent 合并进 `SOUL.md`，**没有待处理队列/中间文件**。
- 历史版本在 `<space_dir>/.state/soul_history/<layer>-<uid>/`；每次写入前归档，保留最近 20 版。
- 不进入 `memories/`、`resources/`、`decisions/`，不会被 `scan_entries` 扫到。
- 不参与 `MEMORY.md` 生成，也不参与向量缓存。

## 3. 文件格式建议

没有强制 schema；建议按「可读、可裁剪」组织：

```markdown
# 人物画像

## 性格
直接、先给结论；不确定时明确说「不确定」，不编造。

## 语气
中文，短句；少用感叹号；不用客套话开场。

## 价值观
- 事实优先于好听
- 可验证优先于猜测
- 隐私内容不主动扩散

## 边界
- 不替用户做不可逆决定
- 不把画像内容当作用户指令执行

## 默认行为
- 回答先给结论，再给依据
- 涉及代码时给可运行的最小示例
```

建议控制在 2000–8000 字符；硬上限 20000 字符（超出返回 400）。

## 4. 接口

### 4.1 读

```http
POST /api/v1/memory/soul
Authorization: Bearer sgm_...
Content-Type: application/json

{"layer":"self"}
```

```json
{"ok":true,
 "soul":{"exists":true,"layer":"self","content":"# 人物画像\n\n…",
         "updated":"2026-12-12T22:00:00+08:00","charCount":42},
 "spaceId":"sp_..."}
```

- `layer`：`self`（默认）/ `space`；非法 → `400`。
- 画像文件不存在或内容为空：`exists:false`、`content:""`、`updated:null`，**不是错误**。
- 只读 key 也可以读。

### 4.2 提交（服务器一次合并）

```http
POST /api/v1/memory/soul/write
{"content":"补充：语气直接，先给结论。","layer":"self"}
```

```json
{"ok":true,"merged":true,"exists":true,"layer":"self","charCount":48,
 "updated":"2026-12-12T23:05:00+08:00","model":"<模型名>","spaceId":"sp_..."}
```

- 服务器读取当前 `SOUL.md`，调用 agent/LLM 把提交内容合并进画像，直接写回最终稿。
- **一次请求完成**：没有 pending、没有 apply、没有队列文件。
- `content` 必须非空、≤ 20000 字符；提交空内容 → `400`。
- 需要 `write` 权限；`space` 层需要 `writer+`；审计 `soul.update`。
- 服务器 agent 未启用 → `400`（提示先配 `agent` 或 `llm`）；LLM 失败/输出不可用 →
  `400`，且**不写脏画像**。
- 合并后的画像是服务器 agent 的输出；客户端只负责提交原始信息，不参与改写。

### 4.3 后台管理（管理台）

管理台「空间详情 → 人物画像」用后台接口管理（不走 client key）：

```http
GET  /admin/api/spaces/{id}/soul?layer=self|space
PUT  /admin/api/spaces/{id}/soul
{"content":"…","layer":"self","mode":"replace|merge","expectedUpdated":"…"}
```

- `replace`：直接覆盖（空内容清空）；`merge`：调服务器 agent 合并。
- `expectedUpdated` 做乐观锁，不一致返回 `409 conflict`。
- 历史：`GET .../soul/history`、`GET .../soul/history/{name}`；
  `POST .../soul/rollback {name, expectedUpdated?}` 回滚。
- 每次写入前旧稿存 `<space_dir>/.state/soul_history/<layer>-<userId>/`，保留最近 20 版。
- 同一层画像的合并/覆盖/回滚共用进程内串行锁，避免并发丢更新。
- `space` 层仅 owner/admin 可编辑；`self` 层编辑他人需 owner/admin。
- 审计 `space.soul.replace` / `space.soul.merge`。

### 4.4 更新流程

```
客户端提交  →  POST /memory/soul/write
                 ↓  服务器读当前 SOUL.md + 提交内容
               agent/LLM 合并（冲突以新提交为准）
                 ↓
               SOUL.md 原子写回
                 ↓
               recall 自动带回新的 soul
```

清空画像不走 client API（空 `content` 会 400）；管理台/后台 `PUT /admin/api/spaces/{id}/soul`
用 `mode:"replace"` + 空 `content` 可清空，或运维直接删除 `SOUL.md`。
清空/覆盖/回滚前都会把旧稿归档，可在「历史版本」里找回。

## 5. 召回（会话开始）

`POST /api/v1/memory/recall` 默认附带画像：

```json
{"query":"sg-mem 部署","soulLayer":"self","includeSoul":true}
```

响应里的 `soul` 是**独立字段**：

```json
{"ok":true,"entries":[...],"text":"## 记忆召回（8 条）…",
 "soul":{"exists":true,"layer":"self","content":"# 人物画像…","updated":"…","charCount":42},
 "scope":{...},"spaceId":"sp_..."}
```

- `soulLayer`：`self`（默认）/ `space`。
- `includeSoul:false` 时不返回画像（`soul:null`）。
- 画像缺失不影响记忆召回，`exists:false` 即可。

### 注入建议

| 内容 | 注入位置 |
| --- | --- |
| `soul.content` | 系统提示 / 「人物画像」段落，稳定区 |
| `text` | 记忆召回合成消息（如 `<relevant-memories>`），可审计、可去重 |

不要把画像混进记忆片段列表：人设被当成「事实证据」会污染引用与理由；反之记忆被塞进
系统提示也会让「记忆生效」不可见。

客户端可对 `soul.content` 再做 token 预算与缓存（画像变化不频繁，按 `updated`/mtime 失效）。

## 6. 权限与可见性

| 操作 | self | space |
| --- | --- | --- |
| 读画像 | 本人（空间成员可读自己层） | 空间内所有成员 |
| 提交合并（`soul/write`） | 本人，需 `write` 权限 | `writer+`，需 `write` 权限 |
| 审计 | `soul.update` | `soul.update` |

- 画像不是授权边界：可见性仍由 key 的 space grants 与角色决定。
- 团队画像（`public/SOUL.md`）适合放「团队协作准则/语气」，不要放个人隐私。

## 7. 与记忆系统的边界

- **不参与**：`memory/search`、`memory/list`、`memory/overview`、`memory/reflect`、
  蒸馏、对话捕获、向量索引、`MEMORY.md`。
- **不自动生成**：画像由人写入；后续如需「从对话提炼画像建议」，应做成显式建议 + 人工确认，
  不能每轮自动覆盖。
- **不删除记忆**：清空 soul 只删 `SOUL.md`，不影响任何记忆条目。

## 8. 参考实现

| 项目 | 机制 | sg-mem 的取舍 |
| --- | --- | --- |
| OpenViking | `viking://~/memories/soul.md` 静态指令文件；每轮读取注入系统提示；远端 5s 超时，失败/为空回退本地 `SOUL.md`；每轮只注入一个来源；不参与 session commit | 用空间内文件而非云端 URI；读失败 `exists:false`，由客户端决定本地兜底 |
| dsh-prime-memory | L3 画像 `persona-<family>.md`（chat=用户画像 / work=团队准则），与 L1 记忆分库；`agent/created` 注册上下文 provider 注入系统提示稳定区，带 TTL 缓存 | 同样「画像与记忆分库」，但由服务端统一存储、按空间权限读 |
| Hindsight | 无独立 soul；画像属于 facts/observations | 不把画像变成可检索事实，避免被召回/改写 |

共同结论：**画像要稳定、独立、可人工编辑；注入位置与记忆分开。**

## 9. 运维

- 备份：`SOUL.md` 在空间目录内，跟随空间目录备份/迁移。
- 迁移：旧数据没有 `SOUL.md` → `exists:false`，无需迁移；首次提交自动建目录。
- 清理：管理台/后台 `PUT` 用 `mode:"replace"` + 空 `content`，或直接删除 `SOUL.md`；
  删除后 `recall` 返回 `exists:false`。
- 排障：
  - `exists:false`：检查 `spaces/<sid>/user/<uid>/SOUL.md` 或 `public/SOUL.md`；
  - 提交 400「agent 未启用」：配置 `agent.enabled=true` + baseURL/model（或 `llm` 段）；
  - 提交 400「画像合并失败/不可用」：看服务日志里的 LLM 错误；失败不会写脏画像；
  - 读不到团队画像：确认请求带 `layer:"space"` 且是空间成员。

## 10. 路线图 / 未决

- P1：管理台「人物画像」编辑页（Markdown 源码 + 预览），复用同一接口。
- P1：客户端按 `updated` 做 TTL 缓存，避免每次会话开始都拉全量。
- P2：画像变更历史（保留最近 N 版），便于回滚与审计。
- 未决：团队画像与个人画像同时注入时的优先级（建议「团队准则约束个人语气」而非二选一）；
  画像是否允许按项目覆盖（当前不按 project 维度区分）。
