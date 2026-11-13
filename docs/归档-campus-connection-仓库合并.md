# campus-connection 仓库合并归档

日期：2026-11-13。用户明确要求将两个远端仓库合并，只保留一个。

## 保留与归并

- 保留仓库：`new-campus-network/campus-network-connection`。
- 待删除的重复仓库：`new-campus-network/campus-connection`。
- 重复仓库仅有 main 分支，其唯一提交为 `747c46b803ff4bd6420b1ef38d10d4875d2af1aa`，说明为从上游 tarball 导入的无历史基线。
- 本次将该完整基线提交纳入保留仓库 main 的父历史，全部文件及原始内容均可通过该历史提交访问，不以旧基线覆盖已验收的 1.5.1 活动代码。
- 核对文件路径后，重复仓库没有保留仓库缺失的独有文件；版本差异保存在原始提交快照中。

## 附属内容核对

- 没有标签、Release 或发布附件。
- 没有开放或已关闭的 Issue、PR，没有 Actions 附件。
- 未启用 Discussions、Pages；Wiki Git 端点不存在，没有可归并的 Wiki 页面。
- Projects V2 为组织级资源，当前 CLI 未获 read:project 权限，未读取或改动；仓库无议题/PR可迁移。

## 本地恢复备份

删除前已生成并验证 `build/repository-archive/campus-connection-2026-11-13.bundle`，另保留仓库元数据 JSON。Git bundle 是源码历史备份，不是软件安装副本。

只有在新仓库远端确认包含原提交后，才执行重复仓库删除；最终删除结果以 GitHub 返回及组织仓库列表为准。

## 当前执行结果

完整基线已通过合并提交 `faaa966` 推送至保留仓库 main，并通过远端 commits API 确认原始提交可访问。删除重复仓库的请求返回 HTTP 403，提示当前 CLI 缺少 `delete_repo`；已发起 GitHub 官方设备授权，等待用户完成后继续删除。此时尚未宣称删除成功。
