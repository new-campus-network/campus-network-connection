# 个人网络助手桌面前端预览

```sh
cd frontend
npm ci
npm run build
npm run preview -- --host 127.0.0.1 --port 4173
```

访问 http://127.0.0.1:4173/ 。开发时可用 `npm run dev`。

从家庭网络首页开始检查，可看到设备连接、网关、DNS 和互联网访问的检查进度。首次检查使用 DNS 超时样本，复测使用恢复样本。也可重新开始并在检查中取消，再到「检查记录」查看结果。切到校园网络后，侧栏会显示「校园连接」。

浏览器预览的网络状态与结果均为模拟数据。场景选择保存在当前浏览器，检查记录保留至页面刷新。校园档案、认证和守护目前是界面占位。

## Tauri 本机联调

从仓库根目录安装 Python 契约依赖，然后从 `frontend` 启动：

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r contract/requirements.txt certifi
cd frontend
npm ci
CNM_PYTHON="$(cd .. && pwd)/.venv/bin/python" npx tauri dev
```

DeepSeek Key 由启动环境中的 `DEEPSEEK_API_KEY` 提供。立达旧版 HTTP 门户需明确设置 `CNM_ALLOW_LEGACY_CAMPUS_HTTP=1`，并要求网络匹配与原生确认。

浏览器预览继续展示评审数据。Tauri 窗口沿用产品工作区。网络概览、检查与修复、测速与质量、网络助手及校园连接通过限定的 IPC 调用 Python 服务。历史与报告显示当前场景版本的本次会话任务及证据。确认密钥和会话令牌由 Rust 持有。原生确认取消时结束操作，确认后才提交签名。桌面任务视图每 350 毫秒读取快照。

用夹具运行 Rust 至 Python 的签名和复测验证：

```sh
cd src-tauri
CNM_PYTHON=/absolute/path/to/.venv/bin/python cargo test --locked -- --ignored
```

## macOS arm64 分发包

从仓库根目录执行以下命令。预览包的版本取自 `frontend/src-tauri/tauri.conf.json`。

```sh
python3.12 -m pip install -r contract/requirements.txt certifi pyinstaller==6.22.3
npm ci --prefix frontend
bash scripts/build_network_desk_macos.sh
python3.12 scripts/check_network_desk_bundle.py dist/network-desk/*.zip
```

ZIP 包含应用及内置 Python 服务，启动时无需源码、虚拟环境或系统 Python。退出时桌面程序关闭服务的 stdin，服务停止监听。签名为 ad-hoc，跨机器分发受 macOS Gatekeeper 设置影响。

Windows x64 使用便携 ZIP。解压到可写文件夹后打开 `NetworkDesk.exe`，并保留同目录的 `network-sidecar.exe`。系统需要 WebView2 Runtime。Windows构建使用配置的稳定项目自签名身份（Secrets）；运行时可能显示SmartScreen提示，最终包必须验签。

GitHub的 **Network Desk desktop distribution** 工作流构建两端候选包，并支持network-desk-v*标签。当前已发布macOS1.2.0预览版，当前开发候选为1.2.1；版本与资产后缀以实际配置/脚本为准。完整命令、签名、更新与访问边界见[发布指引](../docs/RELEASE.md)。最新Windows构建仍需资源恢复后验收，不能沿用旧版通过结论。
