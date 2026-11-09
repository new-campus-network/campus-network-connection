# 本机管理契约 0.3.0

当前候选版本 `0.3.0`。适用PRD v5、功能框架 v5、技术框架 v7和开发框架 v3。以下保留G0联调样例，实际服务范围已扩展；Mock仅覆盖夹具行为，不模拟全部平台操作。

- `openapi.json` 定义 HTTP 路径、会话鉴权和响应外层。与 `schema.json` 一起加载，成功响应的业务数据位于 `data`。
- `schema.json` 定义严格的请求、响应、事件和 Agent 数据结构。可选扩展优先向后兼容，破坏性变更新开契约版本并同步消费者。
- `agent-tools.json` 声明工具、输入输出、场景和读取范围。A0 只读取当前场景的脱敏数据，A1 只在用户发起的当前任务内开始低流量检测。
- `fixtures.json` 提供正常、DNS 异常、门户拦截、代理异常、取消、场景过期和模型离线样本。离线结论与任务引用相同的证据 ID。

## 启动和验证

从仓库根目录使用独立 Python 3.12 环境。

```bash
python -m pip install -r contract/requirements.txt
python contract/verify.py
python contract/mock.py --fixture dns_failure
```

Mock 绑定 `127.0.0.1` 的系统分配端口。父进程可以通过 `CNM_SESSION_TOKEN` 注入随机令牌，此时 stdout 首行只返回 `{"port":12345}`。直接启动时 stdout 首行也提供生成的临时令牌。请求携带 `Authorization: Bearer <token>`。使用 Ctrl+C、SIGTERM 或父进程终止关闭服务。Mock 使用进程内状态和合成样本。

## 首条联调路径

1. 读取 `GET /v1/status` 和 `GET /v1/capabilities`，用服务返回的 `sceneRevision` 发起诊断。
2. 向 `POST /v1/tasks` 提交 `{"kind":"diagnose","sceneRevision":1,"params":{"symptom":"no_internet"}}`。以响应中的 `taskId` 订阅事件并读取任务快照。
3. UI 展示 DNS 异常和 `nextSteps`。Agent 通过 `read_task_evidence` 读取同一份快照并引用 `evidenceId`。观察和可能原因分别表达。使用 `normal` 夹具可以独立复现正常复测结果。
4. SSE 的 `id` 与事件体 `seq` 相同。重连携带 `Last-Event-ID`，用序号去重，并用快照恢复。任务终态后关闭事件流。消费者只把当前 `sceneRevision` 的结果更新到当前页面。
5. 使用 `cancel` 或 `stale_scene` 夹具获得较长的操作窗口。切换场景后，旧 revision 的新任务与预览执行请求返回 `STALE_SCENE`，进行中的模拟校园认证停止。

Mock 中诊断任务完成表示探针产出了结论，异常与正常由证据字段区分。Mock 报告与已完成诊断共用 ID，实际报告的生成与历史保存留给服务实现。模拟校园守护的预览可用 `fixture-user-approved:<previewId>` 复现确认分支。此字符串仅用于 mock。正式服务需要由受信任桥接签发确认，绑定预览、场景、网络、有效期和用户权限。Agent 工具清单没有签发或执行操作的能力。

## 实际服务范围与验证边界

实际服务已提供场景、任务、诊断/测速、校园、代理/共享、报告/历史、设置、备份/更新与Agent接口，以OpenAPI及Schema为准。新增`POST /v1/repairs/retest`关联修复与复测；`GET /v1/agent/progress`展示当前场景工具执行进度。Agent工具目录包含能力、脱敏业务状态、证据、报告、受控提案及配置导航；目录不是系统操作授权。

`python contract/verify.py`检查契约；`python -m unittest discover -s backend`检查实际服务；`python scripts/evaluate_network_agent.py`运行固定Agent评测。Mock不访问真实网络、模型或系统设置。平台权限、最终安装包、移动端签名、真实校园和两设备内网测速仍分别验收。0.3新增字段优先兼容，模型枚举约束、复测请求等变更要求同步消费者；不能把G0消费者直接当成完整兼容客户端。

1.3.0 候选版新增 GET /v1/activity，供主窗口与快捷窗口共享当前场景任务及状态；订阅导入 PreviewRequest/AgentActionProposal 允许 text 或 url 二选一，也兼容空字符串占位，至少一项非空。Clash 内容在本机解析，不进入模型请求。

1.4.0 候选版新增 `/v1/update/check`、`/v1/update/download`、`/v1/update/status`，通过公开 HTTPS 清单检查与下载适用平台包；安装沿用受确认保护的 update_apply。`POST /v1/model/test` 支持仅本次验证的 model_key/model，不持久化、不启用云端对话；`POST /v1/model/key` 为设置页显式回显已存密钥，不能用于常规快照、Agent、日志、URL或浏览器持久化存储。所有端点仍需本机会话认证。
