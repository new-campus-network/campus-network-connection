# 打包、部署与分发

## 发布前检查

- 确定 GitHub 分发仓库。本地 `origin` 是 `new-campus-network/campus-network-connection`，`main` 跟踪 `upstream`。应用内更新和 PWA 下载页目前指向 `new-campus-network/campus-network-connection`。如使用 `origin` 独立分发，公开前应对齐客户端更新源、PWA 下载链接和 Pages 地址，并验证已安装客户端的升级路径。
- 首次使用空仓库时，先推送经审查的 `main` 并设为默认分支，再确认 Actions 已启用。
- 在分发仓库配置 Android 签名 Secrets：`ANDROID_KEYSTORE_BASE64`、`ANDROID_KEYSTORE_PASSWORD`、`ANDROID_KEY_ALIAS`、`ANDROID_KEY_PASSWORD`。直装 APK 的密钥须与现有安装包签名一致，构建会校验证书指纹。
- 修改 `keepalive_core.py` 的 `APP_VERSION`，运行 `python scripts/sync_version.py` 并检查同步后的版本信息。确认 PWA 下载页的资产版本与计划公开的 Release 一致。

## 候选包和正式发布

1. 先让目标提交通过 CI。桌面候选包用 **Desktop candidate packages** 工作流，Android 候选包用 **手机版 APK** 工作流。需要验证覆盖安装时，选择项目密钥签名选项。
2. 对已验证的提交创建 `vX.Y.Z` 标签，并显式推送到选定的分发仓库。CI 会核对标签和应用版本，分别构建 Windows x64 EXE、macOS arm64 ZIP 和签名 Android APK，并在模拟器验证 APK。
3. 三个平台通过后，CI 核对三份安装包的 SHA-256，再创建含六个资产的 Release 草稿。在 GitHub 检查草稿及实机验收结果，然后手动发布。macOS 当前使用 ad-hoc 签名，正式外部分发前应验收 Gatekeeper 体验。
4. 构建失败时在 Actions 查看对应任务和产物，修复可重试的问题后重跑失败任务。若 GitHub 已存在同标签的草稿或正式 Release，先核对资产和状态，再从 GitHub 界面处理现有条目。

## PWA 和移动商店

- PWA 在 GitHub Pages 部署。将目标仓库的 Pages 发布源设为 GitHub Actions，再从 `main` 手动运行 **Deploy CampusNetManager PWA**，或由 `main` 的 PWA 改动触发。正式发布后验证下载页的三个安装包与校验文件链接。
- Google Play 使用独立的 **Android release AAB** 工作流。签名 AAB 作为 Actions 产物，后续由发布者上传至 Play Console。审核准备见 [Android Play 审核](ANDROID_PLAY_REVIEW.md)。
- iOS 原生伴侣通过 **iOS IKEv2 companion** 工作流构建验收。iPhone 的 PWA 安装入口由 GitHub Pages 提供。
