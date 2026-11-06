# 本地诊断服务联调

从仓库根目录运行。目标环境为 Python 3.12。本轮 macOS 验证使用独立的 CPython 3.12.16 环境。

```sh
python -m pip install -r contract/requirements.txt certifi
python -m backend.service
```

桌面桥接应在启动前生成高熵令牌，通过子进程环境变量 `CNM_SESSION_TOKEN` 传入。服务仅监听 `127.0.0.1` 的系统分配端口，stdout 首行返回 `{"port":12345}`。手动启动且未注入令牌时，首行同时返回临时令牌。桥接发送 `Authorization: Bearer <token>`，并保管令牌。前端通过桌面桥接请求 API 和订阅事件。

1. 读取 `GET /v1/status` 和 `GET /v1/capabilities`。状态显示最近一次完成的检测，首次启动和场景切换后显示未知。
2. 用当前场景版本向 `POST /v1/tasks` 提交 `{"kind":"diagnose","sceneRevision":1,"params":{"symptom":"no_internet"}}`。以 `data.taskId` 订阅 `GET /v1/tasks/{id}/events`。重连携带 `Last-Event-ID`。
3. 用 `GET /v1/tasks/{id}` 恢复快照，用 `GET /v1/reports/{id}` 读取成功或部分完成任务的报告。报告和任务快照使用相同的证据 ID。
4. `POST /v1/tasks/{id}/cancel` 保留已发布的证据并结束事件流。正在运行的旧版探针在自身超时或返回后释放执行槽，其迟到结果会被丢弃。切换场景也会取消正在运行的任务，旧版本任务无法重新读取。

探针复用 `core.netinfo.get_gateway` 和 `core.auth.check_internet`。外网探针发送少量固定目标请求。探针未命中预期响应时报告异常，原因仍待进一步检查。API 仅返回网关存在性和探针结论。任务在内存中最多保留 64 个。

`backend.agent_tools.AgentTurn` 是同进程的可信宿主接入点。宿主按用户轮次创建实例，传入当前轮次允许读取的任务 ID。只有用户主动请求检测时才设置 `diagnosis_requested=True`，每个实例最多发起一次诊断。可调用的四个工具与 `contract/agent-tools.json` 对应。DeepSeek 集成使用 `deepseek-flash`，仅提供本地脱敏工具和当前输入。用户可以用独立的检测按钮授权 A1。模型不可用时使用本地状态并按授权发起诊断。

## 校园守护联调

桌面宿主可单独生成高熵确认密钥，通过 `CNM_CONFIRMATION_KEY` 传给子进程。确认密钥与 HTTP 会话令牌分开保管。服务仅在有确认密钥且旧版活动档案具有凭据、认证端点和 SSID 或网关绑定时加载守护。HTTPS 默认可用。立达等旧版 HTTP 门户需启动时明确设置 `CNM_ALLOW_LEGACY_CAMPUS_HTTP=1`，并在原生确认框中展示明文传输提示。进入校园场景后，能力接口才报告守护可用。

1. 调用 `POST /v1/actions/preview` 查看影响，预览有效期为 60 秒。
2. 宿主在用户确认后按 `backend.campus.sign_confirmation` 签发 HMAC-SHA256。签名只包含固定用途前缀和随机预览 ID，服务端保存预览对应的动作参数、场景、网络指纹和有效期。
3. 发送 `POST /v1/actions/execute`，携带预览 ID、签名和幂等键。同键同请求返回原任务。场景变化、当前网络和原状态变化、无效或过期签名会阻止执行。
4. 守护复用 Dr.COM 认证与连通性探针。启用后的首轮复测通过任务事件返回。切换场景会停止守护，网络不匹配时跳过认证。已经发出的请求按旧版探针自身超时结束。

本轮用受控夹具验证签发、错误签名、切网拒绝、重复执行只认证一次、复测和脱敏。真实校园凭据和桌面确认签发仍待跨层验收。独立校园认证同样使用预览与执行，发送 `action: "campus_auth"`、`target: "local"` 和 `params: {"enabled": true}`。直接创建旧版 `campus_auth` 任务会返回 `CONFIRMATION_REQUIRED`。测速使用 `POST /v1/tasks`，指定 `kind: "speed"` 和空 `params`。测速复用固定目标与约 1 MB 下载、0.2 MB 上传预算，证据包含延迟、抖动、下载和上传速率。

```sh
python contract/verify.py
python -m unittest backend.test_service -v
python scripts/check_g0_sidecar.py python -m backend.service
```

本轮契约测试 4 项和后端测试 5 项通过。macOS sidecar 通过鉴权、关闭和重启检查。macOS React/Tauri 分发包的安装产物验收见 [前端构建说明](../frontend/README.md)。Windows 真机与校园网实测需在对应环境完成。

旧版回归基线使用同一 Python 3.12.16 环境运行 `python -m unittest discover -s tests`，共 569 项，3 项跳过，其余通过。

## macOS 原生验收入口

```sh
python -m backend.desktop
```

原生验收宿主支持 DeepSeek 对话、明确授权检测、测速、切换场景、一次性认证和守护。模型 Key 从 `DEEPSEEK_API_KEY` 读取。通过 sidecar 联调时，向 `POST /v1/chat` 提交 `prompt`、`sceneRevision` 和 `diagnosisRequested`，后者只在用户主动授权检测时设为 `true`。响应包含 `text`、`source`、`taskIds` 和 `evidenceIds`。原生确认框由宿主直接触发签发，密钥留在进程内。这个入口用于独立验收后端，正式 React/Tauri 宿主沿用上方的 HTTP 接口与签发协议。

使用测试 Key 实测 DeepSeek 调用状态、诊断和证据读取工具，收到两条本机证据和模型回答。真实测速产生四项测量。原生窗口完成启动和退出，macOS arm64 原生验收包通过签名校验和启动检查，确认通过及取消分支由夹具覆盖。当前 Mac 网络与活动校园档案绑定不匹配，真实校园认证需切回对应校园网后复测。
