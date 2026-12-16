# 技能（Skill）系统

> 技能 = 可复用的操作流程：何时使用、步骤、验证、注意事项。
> 与记忆分开：技能不是 `memory.type`，也不进 `rules/`；只有 `published` 版本对客户端生效。
> 设计背景见 [`../AiWork/skill-system-design.md`](../AiWork/skill-system-design.md)。

## 1. 两层与生命周期

| 层 | 目录 | 谁能看 | 谁能发布 |
|---|---|---|---|
| `space`（团队） | `public/skills/` | 空间全体成员（published） | owner/admin |
| `self`（个人） | `user/<uid>/skills/` | 本人（published）；owner/admin 后台只读 | 本人 |

```text
draft → in_review → published → archived
  └──────── reject ──▶ rejected
```

- 一个技能同一时刻最多一个 `published`、一个未结草稿（`draft`/`in_review`）。
- 发布版本不可变；修改只能新建版本；回滚 = 用旧版本内容生成新版本。
- 草稿/待审核不进客户端；团队草稿仅 owner/admin，个人草稿仅本人（管理者也不可见）。
- 只归档不物理删除；空间删除时随目录清理。

要点：

- 写入前密钥脱敏（`redact`），命中记入版本 `redacted`。
- 每个版本记录 `rulesVersion`（`rules/skills.md` 的 sha256）、模型与 prompt 版本。
- 版本文件 `versions/vN.md` 写入后不再修改；`meta.json` 是状态真源。

## 2. 存储布局

```text
spaces/<space_id>/
  public/skills/<name>/
    meta.json
    versions/v1.md
  user/<uid>/skills/<name>/
    meta.json
    versions/v1.md
  rules/skills.md            # 结晶规则（空间可改）
```

`meta.json`：

```json
{
  "schema": 1,
  "layer": "self",
  "ownerUserId": "u-1",
  "name": "my-flow",
  "title": "我的流程",
  "description": "什么时候用",
  "tags": ["ops"],
  "createdAt": "...",
  "updatedAt": "...",
  "current": 1,
  "versions": [
    {"version": 1, "status": "published", "hash": "sha256:…", "confidence": 0.8,
     "evidence": [{"uri": "user/u-1/memories/experiences/x.md", "sessionId": "s1",
                   "summary": "…", "at": "..."}],
     "mergedFrom": [], "splitFrom": null, "redacted": []}
  ]
}
```

- 证据只允许本层 URI：团队 `public/...`，个人 `user/<owner>/...`。
- 读取时校验版本文件 hash；不一致返回 `skill_corrupted`，不返回可疑内容。

## 3. 客户端 API（只读 published）

与 client API 一致：API key、`POST` + JSON、统一信封。

### 3.1 search

```json
{"query":"发布 回滚","layer":"all","limit":8,"tags":["release"]}
```

- `layer`：`all`（默认，本人 self + 空间 space）/ `self` / `space`。
- 只搜已发布；同名跨层各出一条，用 `layer` 区分。
- `total` 是参与打分的已发布技能数。

### 3.2 read

```json
{"name":"release-check","layer":"space"}
```

- `layer` 省略时先找本人 self，再找 space；返回体带实际 `layer`。
- `content` 是正文（不含 front-matter）；`evidence` 只给 `uri/summary/at`。
- 不存在/未发布/无权看该层 → `404 skill_not_found`。

### 3.3 list

```json
{"layer":"all","limit":20,"offset":0,"tag":"release"}
```

### 3.4 recall 扩展

`POST /api/v1/memory/recall` 新增：

| 字段 | 默认 | 说明 |
|---|---|---|
| `includeSkills` | false | 显式开启 |
| `skillsLimit` | 3 | 1–10 |
| `skillsBudgetChars` | 800 | 100–2000，独立预算 |

返回新增 `skills[]`、`skillText`、`skillsTruncated`。召回只给摘要，正文用 `skills/read` 按需取；
同名 self 优先并去重。

## 4. 管理端 API

路径：`/admin/api/spaces/{space_id}/skills…`；`{layer}` ∈ `self`/`space`。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/skills?layer=all&userId=&status=&q=&limit=&offset=` | 列表（含未发布，仅审核人可见） |
| GET | `/skills/{layer}/{name}?userId=` | 详情 + 版本 + 当前/草稿正文 + 证据 + 使用统计 + 审核记录 |
| GET | `/skills/{layer}/{name}/versions/{version}` | 指定版本正文 |
| PUT | `/skills/{layer}/{name}/versions/{version}` | 编辑草稿/待审核（`in_review` 编辑后回落 `draft`） |
| POST | `…/versions/{version}/submit` | 提交审核（跑质量门） |
| POST | `…/versions/{version}/publish` | 发布（旧版本归档） |
| POST | `…/versions/{version}/reject` | 驳回，`reason` 必填 |
| POST | `/skills/{layer}/{name}/rollback` | `{toVersion, reason}`，生成新版本 |
| POST | `/skills/{layer}/{name}/archive` | 归档，`reason` 必填 |
| POST | `/skills/crystallize` | `{layer,userId?,dryRun?}` 手动结晶 |
| POST | `/skills/merge` | 合并（只产草稿） |
| POST | `/skills/split` | 拆分（只产草稿） |
| GET/PATCH | `/skills/settings` | 结晶设置 |
| GET | `/skills/{layer}/{name}/export?version=` | 导出 `SKILL.md`（普通成员仅可导出已发布版本） |

权限：

- 团队层：读=成员；写/审核/合并/拆分=owner/admin。
- 个人层：本人全权；owner/admin 只能看已发布、强制归档，不能代发/编辑/导出。

合并/拆分只创建草稿，不自动发布、不修改/删除源技能；卡片发布后由审核人手动归档源技能。

## 5. 自动结晶

- 调度器每 60 秒检查：公共通道（`public/` 经验/决策/wiki）+ 个人通道（每个成员自己的 `self` 记忆）。
- 触发条件：有新证据、过冷却（公共 `minIntervalHours` 默认 6；个人 `selfMinIntervalHours` 默认 24）、
  过失败退避；`schedule` 非空时只在 cron 点检查。
- 个人通道每轮最多 `selfMaxUsersPerRun` 个用户（公平轮转）。
- 工具：`skill_list / skill_read / memory_search / memory_read / skill_create_draft /
  skill_update_draft / skill_record_evidence / skill_submit_for_review`。
- 不允许发布/驳回/回滚/归档/合并/拆分；这些只属于人。
- 证据不足只保留 draft，不提交；达门槛自动 `in_review`。

空间设置（`space.settings.skills`）：

```json
{
  "enabled": true, "auto": true, "schedule": "",
  "minIntervalHours": 6, "selfEnabled": true,
  "selfMinIntervalHours": 24, "selfMaxUsersPerRun": 5,
  "minEvidence": 2, "minDistinctSessions": 2, "minConfidence": 0.6,
  "maxDraftsPerRun": 10, "maxEvidencePerRun": 30, "model": ""
}
```

`enabled` 只控制结晶开关；已发布技能不受影响。`selfEnabled` 单独控制个人通道。

## 6. 生效与“有效”

- 生成门：本层证据 ≥ `minEvidence`、可推导会话时 distinct session ≥ `minDistinctSessions`、
  `confidence ≥ minConfidence`、四段式合规、无密钥。
- 发布门：owner/admin（团队）或本人（个人）人工审核。
- 使用门：`skill_usage` 记录 `recall`/`read`（近 30 天），90 天无使用且发布超过 90 天提示归档。
- 不提供 feedback 端点；有效性靠服务端可观测信号 + 人工审核。

## 7. CLI 与运维

```bash
python3 -m server --space <sp_id> skills list [--layer self|space] [--user <uid>] [--status draft]
python3 -m server --space <sp_id> skills read --layer space --name release-check [--version 2]
python3 -m server --space <sp_id> skills crystallize --layer space|self [--user <uid>] [--dry-run]
python3 -m server --space <sp_id> skills verify
python3 -m server --space <sp_id> skills export --layer space --name release-check --out out/SKILL.md
```

- `runtime.db` 的 `skill_usage` 只保留 180 天，由调度清理。
- 空间备份包含两层技能；`skill_usage` 丢失不影响正确性。
- 旧空间/旧成员在下次访问时由 `ensure_space_layout` / `ensure_member_layout` 幂等补齐目录与
  `rules/skills.md`。
