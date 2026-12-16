"""空间与记忆库的 Markdown 模板（README/AGENTS/rules/规则模板）。"""

from __future__ import annotations


MEMORY_MD_HEADER = """# 记忆库 MEMORY

> 长期事实、偏好、事件、经验与决策都落在本库；正文按类型分目录，`MEMORY.md` 只是总览。
> 想找东西：让 Agent 调 `memory_search` / `memory_list`，或直接打开对应目录。

"""


SPACE_AGENTS_MD = """# 空间作业规范

你在一个 sg-mem **记忆空间**里。空间内分两层：

- `user/<user_id>/`：成员个人层（self），个人记忆/资料/决策/捕获；
- `public/`：空间共享层，团队共享记忆、资料、决策与蒸馏产物。

规则：

- 只写自己的 `user/<自己>/` 与 `public/`；不改他人个人层（owner/admin 代删除外）。
- 公共区以蒸馏出的经验/文档为主，不是个人记忆的垃圾桶。
- 经验与文档的结构见 `rules/experience.md`、`rules/wiki.md`。
"""


SPACE_README_MD = """# 空间说明

这里是 sg-mem 记忆空间的内容根。建议写清：

- 这个空间用来做什么、边界是什么；
- 目录约定（个人层 `user/<uid>/`、共享层 `public/`）；
- 与团队/项目相关的长期约定。

成员与权限以运行数据库为准，不要写在本文件里；密钥、口令一律不要写入。
"""


RESOURCE_POLICY_MD = """# 资料归档规范（可选）

- 个人资料放 `user/<uid>/resources/`；
- 明确要共享的资料放 `public/resources/`；
- 未分类先放 `resources/inbox/`，整理后再归档到 `notes/`、`docs/`、`repos/` 等；
- 长文档/知识页放 `public/resources/wiki/`，短经验放 `public/memories/experiences/`。
"""


RULES_README_MD = """# 空间规则

本目录是空间的规则与模板，由 owner/admin 维护；蒸馏与共享都以这里为准。

- `experience.md`：短经验模板（Situation / Approach / Reflect）；
- `wiki.md`：长文档模板；
- `distill.md`：经验与文档的边界、来源要求、审批与自动发布。

规则优先级：`rules/` > `RESOURCE_POLICY.md` > 服务内置默认。
"""


RULES_EXPERIENCE_MD = """# 经验条目模板（短经验）

经验 = 1–3 屏能读完、可直接照做的结论。必须包含且只包含以下三段：

## Situation

触发条件：什么场景/什么信号下应该想起这条经验。

## Approach

做法：IF / THEN / ELSE 的短句，最多 8 条。

## Reflect

反思：禁止项、边界、踩过的坑。

写作要求：短句、可执行；不要贴大段代码或聊天记录；超过 1–3 屏请改写为 wiki 文档。
"""


RULES_WIKI_MD = """# Wiki 文档模板（长文档）

长文档用于需要完整背景、流程、示例的知识页。必须包含：

## 目的

这篇文档解决什么问题、给谁看。

## 范围与前提

适用/不适用范围、依赖、前置条件。

## 正文

按小节展开；可多级标题。

## 来源

列出蒸馏/写作依据的记忆 URI 或资料。

## 变更记录

- YYYY-MM-DD：变更内容与原因。
"""


RULES_DISTILL_MD = """# 蒸馏规则

- 输入：全体成员的 `user/<uid>/` 记忆 + `public/` 现有内容。
- 边界：短经验写 `public/memories/experiences/`，长文档写 `public/resources/wiki/`。
- 必须带 `sources`（原记忆 URI）与 `derived: true`；缺来源拒绝写入。
- 产物状态：draft → pending → published / rejected。
- 审批：owner/admin；writer 可发起，但不能批准自己的产物。
- 自动发布：`distill.autoPublishHours`（0=不自动）从 pending 起算；驳回优先，不自动发布。
- 规则本身变更需 owner/admin，并记 `rulesVersion`（文件 sha256）。
"""


RULES_SKILLS_MD = """# 技能结晶规则

- 输入：space 通道读 `public/` 经验/决策/wiki；self 通道只读该用户自己的 `user/<uid>/` 记忆。
- 只写可复用流程；一次性任务、纯事实、个人偏好不写成技能。
- 四段式：何时使用 / 步骤 / 验证 / 注意事项；步骤至少 2 条、能照着做。
- 写清前置条件与验证方式；不写“根据情况处理”这类空话。
- 不得包含密钥、令牌、私人路径、聊天原文。
- 已有同名/同类技能优先更新，不重复新建；证据不足不新建。
- 审批：团队技能 owner/admin；个人技能本人；自动结晶不自动发布。
"""


STATE_GITIGNORE = "*\n!.gitignore\n"
