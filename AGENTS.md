# sg-mem 后端

## 核心理念-文件记录记忆
1. 使用 jsonnl 在 data 储存中记录原始对话
2. 使用 md 在 data 储存中进行记录梳理并记录
3. 使用 md 在 data 储存中记录文档记忆

## 空间模型（v0.6+）
- 运行数据在 `<data_root>/runtime.db`：用户、空间、成员、API key、grant、审计。
- 记忆内容在 `<data_root>/spaces/<space_id>/`：`user/<uid>/`（self 层）+ `public/`（space 层）；
  `rules/` 是空间规则（经验/wiki/蒸馏模板）。
- 权限由 `space_members.role`（owner/admin/writer/reader）+ `memory_access`（self/all）决定；
  写永远只写自己的 self + public；owner/admin 可代删他人 self 并写审计。
- client 凭证是 API key（必须授权 ≥1 个空间）；后台凭证是账号密码 session（任意 active 用户可登录，
  系统接口再校验 `role=admin`）。两域不通用。
- 空间选择：`X-SG-MEM-Space` / `?space=`；单关联 key 可省略，多关联必须显式。
- 旧 `users.json` + `users/<id>/` 必须先迁移：
  `python3 server/tools/migrate_legacy.py --data-dir <data_root> --dry-run` → 停服务 → `--apply`。

## 数据库记录运行数据
- rag / 用户 / 空间 / 成员 / key / 日志 / 请求数据 / 审计 / 其他运行数据
- 记忆标签/缓存（向量缓存放 `<data_root>/state/vectors/`）

## 开发命令
```bash
# 后端测试
python3 -m unittest discover -s server/tests -v

# 前端
cd web && npm run lint && npm run test && npm run build

# 服务（开发）
python3 server/memory_server.py --data-dir <data_root>
```

## 代码边界
- 路由只做参数校验与编排；权限统一走 `access.py`，路径统一走 `storage.py`，注册表统一走 `registry.py`。
- 数据层（`memory_store/search_store/capture/agent/distill`）只认 `space_dir` 与可见 libraries；
  不要绕开 `access.libraries()` 直接扫 `user/*`。
- 删除 `server/users.py` 后不再有 `users.json` 读取路径（迁移工具除外）。

@AGENTS.local.md

## 自测账号
- 验证接口/页面一律用 `demo`（admin）与 `demo-client`（user，带 key），细节见 `docs/testing.md`。
- 不要拿 `admin` / `dongasai` 等业务账号做验证，也不要重置它们的密码。
