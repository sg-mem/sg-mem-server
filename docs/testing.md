# 自测与验证账号

做接口/页面验证时**一律用 demo 账号**，不要拿 `admin` / `dongasai` 等业务账号试。

| 账号 | 角色 | 用途 |
| --- | --- | --- |
| `demo` | admin | `/admin` 登录、`/admin/api/*`（空间、密钥、配置、用户、回收站） |
| `demo-client` | user | `/api/v1/*`、`/mcp`，使用自己的 API key |

## 创建 / 刷新

```bash
cd /data/ai/sg-mem/sg-mem-server

# 先停服务，迁移旧数据（只需一次；--dry-run 先看报告）
python3 -m server.tools.migrate_legacy --data-dir ~/sg-mem --dry-run
python3 -m server.tools.migrate_legacy --data-dir ~/sg-mem --apply

# 建/刷新自测账号（会重置密码并轮换 demo-client 的 key）
python3 -m server.tools.demo_accounts --data-dir ~/sg-mem --server http://192.168.4.107:31799
python3 -m server.tools.demo_accounts --show        # 只显示账号名与凭据路径，不打印密码
```

- 凭据写到 `~/.sg-mem/demo-accounts.json`（`0600`，不在仓库、不在记忆库里）；
- `demo-client` 自动带一个初始空间，key 只授权该空间（write）；
- 服务不用重启：注册表每次请求都重新读。

## 验证清单（用 demo）

```bash
CREDS=~/.sg-mem/demo-accounts.json
B=http://127.0.0.1:31799

# 管理台
curl -s -c /tmp/demo.jar -H 'content-type: application/json' \
  -d "{\"name\":\"demo\",\"password\":\"$(jq -r .admin.password $CREDS)\"}" $B/admin/api/auth/login
curl -s -b /tmp/demo.jar $B/admin/api/auth/session
curl -s -b /tmp/demo.jar "$B/admin/api/spaces?view=all"
curl -s -b /tmp/demo.jar $B/admin/api/keys
curl -s -b /tmp/demo.jar $B/admin/api/trash

# 客户端（key + 空间头；单空间 key 可省略空间头）
TOKEN=$(jq -r .client.token $CREDS)
SPACE=$(jq -r .client.spaceId $CREDS)
curl -s -X POST -H "authorization: Bearer $TOKEN" -H "x-sg-mem-space: $SPACE" \
  -H 'content-type: application/json' -d '{}' $B/api/v1/memory/list
curl -s -X POST -H "authorization: Bearer $TOKEN" -H "x-sg-mem-space: $SPACE" \
  -H 'content-type: application/json' -d '{"query":"自测"}' $B/api/v1/memory/search
curl -s -H "authorization: Bearer $TOKEN" $B/api/v1/spaces
```

## 注意

- `demo-client` 是 `user` 角色，可以登录后台（所有 active 用户都能登录），但看不到用户/回收站/
  系统设置等系统页面；
- `demo` 是 admin，`/admin/api/spaces?view=all` 能看到所有空间；
- 自测写入的条目留在 demo/demo-client 的空间里，别写进真实用户空间；
- 测试库目录：`<data>/spaces/<space_id>/user/<uid>/`；需要全新状态时换一个临时 data_dir。
