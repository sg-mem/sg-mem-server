# sg-mem 后端

## 核心理念-文件记录记忆
1. 使用 jsonnl 在 data 储存中记录原始对话
2. 使用 md 在 data 储存中进行记录梳理并记录
3. 使用 md 在 data 储存中记录文档记忆

## 空间模型（v0.6+）
- 运行数据在 `<data_root>/runtime.db`：用户、空间、成员、API key、grant、审计。
- 用户规则：`users.name` 是全局唯一（忽略大小写查重）、创建后不可修改的用户名，同时就是用户 ID；
  `users.nickname` 是可修改的显示昵称，留空回退用户名。空间内个人层固定为 `user/<username>/`，
  不要用昵称当路径。历史 slug-hex 用户 ID（如 `admin-7539ca`）用
  `python3 -m server.tools.migrate_usernames --data-dir <data_root> --apply` 迁移（先停服务）。
- API key 严格按 owner 隔离：列表、reveal、轮换、撤销、改名/授权都只能由本人操作；系统管理员也不能查看或代管他人的 key（他人 key 一律 404），不能代建。
- 记忆内容在 `<data_root>/spaces/<space_id>/`：`user/<username>/`（self 层）+ `public/`（space 层）；
  `rules/` 是空间规则（经验/wiki/蒸馏模板）。
- 权限由 `space_members.role`（owner/admin/writer/reader）+ `memory_access`（self/all）决定；
  写永远只写自己的 self + public；owner/admin 可代删他人 self 并写审计。
- client 凭证是 API key（必须授权 ≥1 个空间）；后台凭证是账号密码 session（任意 active 用户可登录，
  系统接口再校验 `role=admin`）。两域不通用。
- 空间选择：`X-SG-MEM-Space` / `?space=`；单关联 key 可省略，多关联必须显式。
- 旧 `users.json` + `users/<id>/` 必须先迁移：
  `python3 -m server.tools.migrate_legacy --data-dir <data_root> --dry-run` → 停服务 → `--apply`。

## 安全不变量
- 密码只存 PBKDF2-HMAC-SHA256（`hash_password`），旧 SHA-256 只在登录成功时升级；不要用 `hash_secret` 存新密码。
- API key 严格按 owner 隔离（列表、reveal、轮换、撤销、改授权都只允许本人；系统管理员也不例外），他人 key 一律 404；不能代他人创建 key。
- 后台 `/admin/api/*` 的写请求校验 `Origin` 与 Host 一致（无 Origin 的脚本请求放行）；安全响应头统一在 `server/app.py` middleware 加。
- 管理台初始化管理员只允许真实回环地址；不要把 `ipaddress.is_private` 当回环。
- 任何空间/记忆/技能/画像读取都必须经过 `access.libraries()` / `SpaceIdentity`，不要绕开权限直接扫目录。

## 数据库记录运行数据
- rag / 用户 / 空间 / 成员 / key / 日志 / 请求数据 / 审计 / 其他运行数据
- 记忆标签/缓存（向量缓存放 `<data_root>/state/vectors/`）

## 目录结构（分层，依赖只能自上而下）
```text
server/
  __init__.py  __main__.py  app.py  memory_server.py   # 包入口 / 应用装配 / 进程入口
  api/            入口层：HTTP 路由、鉴权依赖、请求响应工具、管理台托管
  cli/            入口层：运维命令行（按域拆 *_cmd.py，app.py 装配）
  mcp/            入口层：MCP HTTP 与 SDK 适配
  services/       用例层：业务流程编排（权限、审计、组合调用）
  domain/         领域层：权限规则、作用域、捕获、蒸馏、画像、决策引擎
  repositories/   数据层：db、空间目录、记忆条目（memory_store/）、注册表（registry/）、检索、观测
  integrations/   外部适配：LLM 与向量模型
  core/           基础设施：配置、错误、进程、脱敏、定时表达式、路径锚点
  jobs/           后台任务：蒸馏定时调度
  tests/  tools/
```

> 分层细则、文件地图与「加一个功能改哪几个文件」见 `docs/architecture.md`。

## 开发命令
```bash
# 后端测试（-t . 让测试按 server.* 包导入）
python3 -m unittest discover -s server/tests -t . -v

# 前端
cd web && npm run lint && npm run test && npm run build

# 服务（开发）
python3 -m server serve --data-dir <data_root>
# 或：./sg-mem-server --data-dir <data_root> serve
```

## 代码边界
- **入口层**（`api/`、`cli/`、`mcp/`）只做参数/鉴权/响应映射，只调用 `services/`；不直连 store/registry 做业务编排。
- **用例层**（`services/`）承载业务流程；不依赖 FastAPI/Typer，入参是普通数据（`data_root`/`ctx`/`body`）。
- **领域层**（`domain/`）放业务规则；可依赖 `repositories/` 与 `integrations/`。
- **数据层**（`repositories/`）只做读写；权限统一走 `domain/access.py`，路径统一走 `repositories/storage.py`，
  注册表统一走 `repositories/registry`，SQLite 统一走 `repositories/db.py`。
- 记忆数据层（`domain/capture`、`domain/agent`、`domain/distill`、`repositories/memory_store`）只认 `space_dir`
  与可见 libraries；不要绕开 `access.libraries()` 直接扫 `user/*`。
- 包内一律用绝对导入（`from server.services import memory`），不用 `sys.path` 补丁。
- 删除 `server/users.py` 后不再有 `users.json` 读取路径（迁移工具除外）。

@AGENTS.local.md

## 自测账号
- 验证接口/页面一律用 `demo`（admin）与 `demo-client`（user，带 key），细节见 `docs/testing.md`。
- 不要拿 `admin` / `dongasai` 等业务账号做验证，也不要重置它们的密码。
