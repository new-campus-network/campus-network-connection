# 个人网络助手打包、部署与分发

更新：2026-11-08。本文件适用于新版Network Desk；旧CampusNetManager 5.x脚本、APP_VERSION与`v5.x`标签独立维护，不用于新版桌面发布。测试状态以[验收v6](个人网络助手-开发实施与验收记录-v6.md)及后续增量记录为准。

## 版本、源码和访问范围

- 应用私有仓库：`new-campus-network/campus-network-connection`。所有gh命令显式指定`-R`，避免误操作upstream旧项目。
- 桌面版本同步`frontend/package.json`、package-lock、Tauri配置及Cargo包版本；不是通过旧`scripts/sync_version.py`更新新版。当前已发布macOS预览1.2.0，新修复使用新候选版本，不能覆盖既有安装包冒充原提交。
- 已发布稳定标签`network-desk-v1`、预览标签`network-desk-v1.2.0`；标签固定到实际验收源码。分发工作流当前以`${version%.0.0}`生成资产后缀，因此1.0.0为v1、1.2.0为v1.2.0；发布前核对实际脚本和资产，不能凭文档猜文件名。
- GitHub私有下载需要仓库权限；本地核心免注册。官网`https://campusnet-manager.nanyu20050927.chatgpt.site`当前public，可直接托管已批准公开分发的安装包与校验和；不向网站写入GitHub token、模型Key或私有源码。网站源仓库由Sites维护，与应用仓库分开追踪。
- 当前GitHub1.2.0为prerelease，未切换稳定版latest。预览发布不等于T16关闭。Windows最新包、稳定签名APK及iOS SDK/真机状态须分别展示，不把旧包改名作为新版。

## 发布前验证

使用独立Python3.12环境，执行：

```sh
.venv-dev/bin/python -m unittest discover -s backend
.venv-dev/bin/python contract/verify.py
.venv-dev/bin/python scripts/evaluate_network_agent.py
.venv-dev/bin/python scripts/check_network_state_lifecycle.py
.venv-dev/bin/python -m unittest discover -s tests
npm run build --prefix frontend
CNM_PYTHON="$PWD/.venv-dev/bin/python" cargo test --locked --manifest-path frontend/src-tauri/Cargo.toml -- --ignored
```

生命周期检查只用临时合成数据库和实际HTTP/进程，不调用模型、不写系统设置，不等于完整原生UI、真实旧数据或校园验收。完整端到端用开发框架E2E-01～17，附环境、提交、产物hash、命令、结果及失败/重试记录。

## macOS Apple Silicon

```sh
PYTHON_BIN="$PWD/.venv-dev/bin/python" bash scripts/build_network_desk_macos.sh
.venv-dev/bin/python scripts/check_network_desk_bundle.py dist/network-desk/指定版本.zip
.venv-dev/bin/python scripts/check_network_state_lifecycle.py --sidecar 'frontend/src-tauri/target/release/bundle/macos/个人网络助手.app/Contents/MacOS/network-sidecar'
```

Node/Rust需在PATH中，构建依赖见对应工作流。使用明确文件名，不用多个ZIP通配传给单参数检查器。云端检查需用户明确授权且系统安全存储有Key：包检查加`--cloud`，完整模型证据回合用`scripts/check_network_agent_live.py <sidecar> --cloud`；普通离线测试不读取模型Key。

构建使用标准UTF-8 ZIP及Unix可执行权限，附SHA-256；验证签名、解压真实WebView和退出清理。macOS目前ad-hoc签名、未公证，不绕过系统安全提示或伪称Apple认证。跨机器首次运行需用户确认来源。

## Windows x64、Android和iOS

- Windows通过`.github/workflows/network-desk.yml`及`build_network_desk_windows.ps1`生成便携ZIP。EXE与network-sidecar.exe需一起解压到可写位置，依赖WebView2 Runtime。稳定项目自签名证书由`NETWORK_DESK_WINDOWS_PFX`及`NETWORK_DESK_WINDOWS_PFX_PASSWORD`提供，不把临时Debug签名冒充稳定身份。按既定决定使用Windows runner，不要求用户Windows实体机。
- Android保留原包名和原稳定Release身份；签名Secrets为`ANDROID_KEYSTORE_BASE64`、`ANDROID_KEYSTORE_PASSWORD`、`ANDROID_KEY_ALIAS`、`ANDROID_KEY_PASSWORD`。构建验签/核对证书指纹，完成模拟器和同密钥实体机覆盖升级后附APK及SHA256。原密钥未到位时明确阻塞，不新造证书替代。
- iOS交付`ios/CampusNetCompanion/CampusNetCompanion.xcodeproj`及shared scheme、源码工程归档和签名说明。以`.github/workflows/ios-companion.yml`为SDK测试/构建入口，真机需Team及授权设备。Swift parse或macOS SDK核心类型检查不能称为iOS SDK构建通过；不把模拟器.app称为可安装IPA。本轮不要求App Store、付费证书或Apple公证。

## 发布和官网下载

1. 固定待发源码提交；先完成对应平台候选构建与验收。记录允许未关闭的预览项，跨平台未通过不能自动宣布稳定发布。
2. GitHub上传到新标签/预览Release，先核对是否已有同名Release，禁止覆盖不可追溯资产。正文列平台、签名、安装条件、hash、源码提交、实测范围与待测项。prerelease不自动替换稳定latest。
3. 标准双平台标签流水线使用`network-desk-v*`；没有可用Actions资源时可将本机实际验证过的Mac包手动上传预览Release，不能宣称Windows/手机构建通过。
4. 官网更新现有Sites项目，保留访问范围。按Sites流程推送确切源码、保存对应构建归档再部署。下载包不进Service Worker离线缓存；不把旧链接或暂不可用平台包装成新下载。
5. 发布后读取GitHub资产digest，通过普通浏览器实际下载官网包，核对大小和SHA256与本机一致。脚本被边缘安全策略拒绝时不绕过，改用正常浏览器验证并保留记录。

## 安装包更新、恢复与卸载

新版在设置提供私有GitHub版本入口/浏览器授权下载与本地包导入。导入校验hash、平台、版本、签名及路径，更新器替换后等待健康回报，保留旧包与数据。未实现自动携带私有仓库凭据下载，不应宣称静默自动更新已交付。

实际跨候选升级可运行`scripts/check_network_desk_upgrade.py <旧MacZIP> <新MacZIP>`。该脚本使用合成历史、旧进程已退出，不替代正式旧版真实数据迁移、无权限/离线/坏包/失败回退等全部用例。

卸载前停止校园守护、共享和代理/TUN，恢复原网络设置，关闭应用自启，再明确退出；先确认没有残留进程/监听器/配置。移除应用文件与清除数据/凭据是不同选择，默认保留用户数据。macOS数据目录为`~/Library/Application Support/NetworkDesk`，凭据另存系统Keychain；Windows为用户LOCALAPPDATA下NetworkDesk和DPAPI保护的数据。用户明确选择清理数据/凭据时才执行对应清理，不能只删除app就声称密钥已删除。完整卸载与失败恢复仍需T15真实验收。

GitHub Actions最近阻塞来自月度包含计算额度用完且额外预算$0。应恢复资源或另配合适runner，不重复制造空提交触发同样失败，也不自行提高预算。发布操作不改变仓库公开性。
