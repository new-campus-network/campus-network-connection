# 个人网络助手 Bug 修复与验收 v1

日期：2026-11-09。候选版本：1.3.0。对应 Bug 修复清单 v1 六项；公开官网仍保留已发布版本。

## 实施范围

| 编号 | 实施内容 | 验收边界 |
| --- | --- | --- |
| BUG-001 | 测速主操作、下载/上传/延迟/抖动指标卡、运行时间、进度条、条件表单和证据明细重新排版 | 后端按批返回测量，运行中使用不定进度条；未测数据为破折号，不虚构实时速度或百分比 |
| BUG-002 | Clash YAML/JSON 文件与粘贴导入，Agent 本机识别配置/订阅并进入原生确认流程 | 支持 SS、VMess、Trojan、VLESS、Hysteria2、HTTP、SOCKS5 节点；忽略规则、脚本、控制器和远程 providers；不自动开启系统代理/TUN |
| BUG-003 | 对话区、输入区、工具状态重新布局；明确模型选择按钮及设置入口 | 保存实际后端模型配置，主窗口与快捷窗口同步；云端仍需用户开启 |
| BUG-004 | 白天/夜晚切换，语义颜色与原生标题栏同步 | 本机记忆选择；本轮不加入定时切换 |
| BUG-005 | 菜单栏/托盘快捷窗口，助手、测速、网络状态、完整窗口入口及 Escape 关闭 | 共享当前场景任务，防止重复任务；Windows 托盘待实机验收 |
| BUG-006 | 主窗口固定默认 1200×800、最小 900×680，各页面统一边距、滚动区域；快捷窗口统一 460×680 | 同类型窗口跨页面尺寸一致；主窗口与快捷小窗各有尺寸规范 |

Clash 配置与代理凭据本机处理，识别后不发送模型；直接调用聊天接口也有凭据输入防护。导入失败保留原节点。确认只代表提交操作，前端等待后台终态后才报告成功。

## 验证

- 后端 82 项、契约 4 项通过；前端输入识别 2 项通过。固定 Agent 评测 27/27 通过；既有回归 569 项通过、3 项跳过。
- macOS Apple Silicon 实际界面通过模型切换、主题、主/快捷窗口排版和导入原生确认；使用独立测试目录、合成节点，云端关闭。解锁后已完成配置导入终态反馈、节点数量核对、真实互联网测速结果、两位小数显示、实际取消终态和主/快捷窗口同步复验。使用 2 MB 档位，实际返回下载、上传、延迟、抖动和 ICMP 证据；数据只代表当时测试环境，不作为网络性能结论。
- 打包解压后检查签名、真实 WebView IPC 和退出后服务释放；冻结后端进行安装、重启、状态恢复等五组生命周期检查。
- 冻结后端合成 Clash 导入与节点保存通过，可复跑 `scripts/check_network_clash_import.py <sidecar路径>`；测试后删除该次合成凭据。
- 截图保存在本地 `dist/network-desk/verification-v1.3.0/`。

## 限制与后续验收

Windows 托盘与安装包、Android/iOS 不以本机测试代替验收；GitHub Actions 额度及移动端签名限制沿用未完成事项 v2。真实代理节点连通性、管理员授权 TUN、校园实网、两台设备内网测速仍需对应环境，本轮不冒充通过。

## 参考

布局参考 [Fing Speed Test](https://help.fing.com/hc/en-us/articles/25896700752028-Tools-Speed-Test) 的指标分组与测试入口；测量边界参考 [Ookla 测量说明](https://speedtest.zendesk.com/hc/en-us/articles/203845400-How-does-the-test-itself-work-How-is-the-result-calculated)。原生菜单栏交互依据 [Tauri system tray](https://v2.tauri.app/learn/system-tray/)，节点字段依据 [Mihomo 代理配置](https://wiki.metacubex.one/en/config/proxies/)。

## 最终候选包

`dist/network-desk/NetworkDesk-macOS-arm64-v1.3.0.zip`

SHA-256：`fd0d69c5b2e8b8efcc4c4cebd9065e4a0bc6a008136ef992d7cc01dea33b95d8`。解压签名、WebView IPC、退出服务释放通过；本包为本地候选版，未覆盖官网和 GitHub Release。

最终包界面截图：`dist/network-desk/verification-v1.3.0/speed-final-dark.png`。本轮测试实例已退出，该实例合成代理凭据已清理。
