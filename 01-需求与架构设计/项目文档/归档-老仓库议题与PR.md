# 归档：CampusNetTools/campus-net-manager 的议题与 PR

> 老仓库与新组织已合并删除，此文件保留当时的议题/PR 文本作为追溯依据（不含评论）。

## [PR #8] fix(pwa): refresh installed download page cache
- 状态：closed · 创建：2026-10-21 · 作者：nanyu-lu

Bump the service-worker app-shell cache to v3 so installed PWA clients replace cached HTML/CSS with the new download cards. Activation already removes older campusnet-pwa-shell-* caches.

Verification: cache-version reference inspected; `node --check pwa/app.js` and `git diff --check` pass. The Pages deploy workflow will publish this update after merge.

## [PR #7] feat(pwa): add direct downloads and iOS entry
- 状态：closed · 创建：2026-10-21 · 作者：nanyu-lu

## What changed
- Add an explicit iPhone/iPad PWA card that points to the Safari Add to Home Screen guide and clearly states there is no public native iOS IPA.
- Change macOS, Windows, and Android buttons to direct latest-release asset downloads, with matching SHA-256 sidecar links.
- Update download instructions and responsive layout for four platform cards.

## Verification
- HTML parser, direct asset/checksum target assertions, responsive breakpoint checks, `node --check pwa/app.js`, and `git diff --check` pass.
- Verified current v5.6.0 release asset names via GitHub release metadata; direct download endpoints resolve to the matching versioned assets and carry attachment disposition.
- Local PWA preview accessibility tree showed all four platform cards and the iPhone guide link.

GitHub Pages deploy workflow runs on pushes to `main`; merging this PR will publish the page update.

## [PR #6] ci(windows): verify first-run wizard in x64 VM
- 状态：closed · 创建：2026-10-20 · 作者：nanyu-lu

## Summary
- Replace the Windows 10-second process-only smoke with Windows x64 VM UI Automation.
- Verify the first-run wizard is visible, the local Plan A view opens, and Back returns to the plan selector.
- Record the result and upload the report, including on failure.
- Avoid invoking login, hotspot, tunnel, Wi-Fi settings, or credential controls.

## Validation
- Local full unittest suite: 555 passed, 3 skipped.
- Ruff F/E9 checks, workflow YAML parse, and `git diff --check` passed.
- Windows-specific UI Automation script will be verified by the PR Windows runner.

## [PR #5] PWA 官网改版与 iPhone 安装验收
- 状态：closed · 创建：2026-10-19 · 作者：nanyu-lu

## Summary
- Redesign the existing static PWA homepage as a clean, responsive product and download page for CampusNet Manager.
- Add a clear product introduction, feature overview, macOS/Windows/Android release links, iPhone/Mac install instructions, privacy boundaries, and a local-only checklist.
- Keep the browser status indicator and offline shell; update the PWA colors and bump its cache version so existing installs fetch the new assets.
- Preserve the iPhone home-screen installation evidence recorded by this PR.

## Verification
- Local browser preview at a 368 px viewport: no horizontal overflow; all three download cards are visible in the document.
- Device tabs switch between iPhone and Mac instructions; checklist updates and stays browser-local; no browser console errors.
- `git diff --check`, HTML parser, and web manifest JSON parsing passed.
- GitHub Pages deploys from `main`; this draft PR has not changed the public site yet.

## [PR #4] Document PWA Pages deployment evidence
- 状态：closed · 创建：2026-10-18 · 作者：nanyu-lu

## 内容
- 将 PWA 文档更新为已部署的公开 Pages URL，并记录首次 Pages 部署和 PR CI 证据。
- 明确公网页面已回读，但 iPhone/Mac 添加到主屏幕、断网缓存、真实 VPN 仍需设备验收。

## 验证
- `git diff --check` 通过；实现和首次部署的验证证据见 PR #3 和 Actions run 39140936549。

## [PR #3] Add a free installable PWA companion
- 状态：closed · 创建：2026-10-18 · 作者：nanyu-lu

## 变更
- 增加无后端、无账号输入的中文 PWA 下载与说明入口，支持离线查看和本地非敏感清单。
- 增加 GitHub Pages Actions 部署工作流，仅允许从 `main` 部署；启用 Pages 发布源后才会真正上线。
- 明确浏览器页面不控制 VPN、校园网登录、桌面守护、路由器或设备网络。

## 验证
- JavaScript 语法、Web Manifest JSON、HTML 结构与相对资源检查通过。
- 本地 HTTP 预览的 HTML、CSS、JS、manifest、service worker 和图标均返回 HTTP 200；内置浏览器页面渲染与 Mac/iPhone 说明切换正常。
- 这仍是候选实现，未宣称公开站点或真实手机安装已完成。

## [PR #2] Add a free installable PWA companion
- 状态：closed · 创建：2026-10-18 · 作者：nanyu-lu

## 变更
- 增加无后端、无账号输入的中文 PWA 下载与说明入口，支持离线查看和本地非敏感清单。
- 增加 GitHub Pages Actions 部署工作流，仅允许从 `main` 部署；启用 Pages 发布源后才会真正上线。
- 明确浏览器页面不控制 VPN、校园网登录、桌面守护、路由器或设备网络。

## 验证
- JavaScript 语法、Web Manifest JSON、HTML 结构与相对资源检查通过。
- 本地 HTTP 预览的 HTML、CSS、JS、manifest、service worker 和图标均返回 HTTP 200；内置浏览器页面渲染与 Mac/iPhone 说明切换正常。
- 这仍是候选实现，未宣称公开站点或真实手机安装已完成。

## [PR #1] WIP: Complete cross-platform project closure
- 状态：closed · 创建：2026-10-16 · 作者：nanyu-lu

## 目标

免费直下载到 Windows、macOS、Android、iPhone 的可行安装包；不做 Google Play / App Store 上架，不购买付费开发者身份或签名证书。允许平台要求的免费本地/自签名，安装警告需如实说明。

## 已验证

- 最新完整本机 unittest：553 passed, 3 skipped。
- 2026-10-17 head 5645793 的 Windows/macOS CI 与桌面候选检查 success；Android API 36 APK 构建 run 39048992242 仍在进行，尚未据此宣称 APK/模拟器验证通过。
- Android 包版本同步修复：Buildozer spec、APP_VERSION、CHANGELOG、PR Candidate badge 统一；版本同步回归已覆盖。
- 新增 tag 直下载流程：所有桌面测试/Release 成功后调用 API 36 Android 构建，验证包版本、Manifest、模拟器启动状态，APK 与 SHA-256 上传到同一 GitHub Release。Release APK 使用 GitHub Actions Secrets 中的免费稳定项目签名，并检查 APK 签名指纹；不会上传商店。
- 新流程正在验证：push APK run 39049513521；手动稳定签名 APK + emulator 验收 run 39049528799。两者均未完成。

## 仍待设备验收

- Android 真机安装/覆盖升级、锁屏切网、Keystore 和校园网登录。
- iPhone 真机签名安装及 IKEv2 双向流量；免费 Personal Team 不是面向公众免续签的分发方案。
- Windows 用户设备安装与逐功能、macOS UI/升级与运行、正式 Release 资产回读。
- 不将 Actions 模拟器/runner smoke 当成实体设备验收。PR 保持 draft，直到这些边界得到明确闭环。
