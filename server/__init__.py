"""sg-mem 记忆服务后端。

分层（依赖只能自上而下，禁止反向）：

    api/ cli/ mcp/     入口层：HTTP / 命令行 / MCP 协议适配，只做参数与响应映射
    services/          用例层：业务流程编排（权限、事务、审计、组合调用）
    domain/            领域层：权限规则、作用域、捕获、蒸馏、画像、决策引擎
    repositories/      数据层：SQLite、空间目录、记忆条目、注册表、检索、观测
    integrations/      外部适配：LLM 与向量模型
    core/              基础设施：配置、错误、进程、脱敏、定时表达式
    jobs/              后台调度

进程入口：``python -m server``（等价 ``python -m server.cli``）。
"""

__version__ = "0.6.0"
