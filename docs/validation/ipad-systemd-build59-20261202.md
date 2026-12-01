# iPad 1.6.1（59）：systemd 控制台修复

Runtime `c9640616` 修复 Debian systemd 的控制台存在性检查：凭据查询视图误丢弃
原任务的终端权限，导致 `/dev/console` 的 `access()` 返回 EIO，原版 systemd 因而跳过
console-getty。现在保留元数据查询所需的原任务权限，不改写 getty 条件或替换 init。

Apple、Linux 的 VFS 单元测试各 1260 项通过（2 项忽略），FFI 各 32 项通过。
同一隔离 Debian QA 副本已由原版 systemd 启动真实 shell，命令返回验证标记及 PID 1
的 `systemd`。FFI 新增默认关闭的 `trace_syscalls` JSON 诊断开关，用于直接跟踪此启动路径。
详细原因与回执见 [Runtime 记录](../../runtime/docs/validation/systemd-console-access-20261202.md)。

真机包重新构建并校验 Rust 源码摘要，复用已验证且源码未变的 guest/MoltenVK 产物。
主 App、File Provider、Share Extension 均为 1.6.1（59），严格验签通过，已原位安装并
启动到现有 iPad，设备回读确认版本 59。未卸载 App、重置环境或上传 TestFlight。
安装前的准备日志已保存，本地构建、签名、安装及设备回读位于
`target/ipad-preview-build59/`。

另报的 App 自行退出尚无匹配 build 58 的崩溃/Jetsam 记录，不能由上述测试宣称修复。
更新后，用户在真机 59 号包上重跑无参数 `vkmark`，确认现在能自动关闭窗口。
此次没有独立修改图形窗口退出清理代码；这次通过不能将旧会话窗口残留的根因归结于
systemd 权限修复。显式 Wayland 模式的 Debian 原版
vkmark 13 类场景、多终端、运行中新增终端及 SIGKILL 退出均能清空底层窗口列表；
保留最后一帧的 UI 引用也未阻止回收。本地 Debian 官方包无参数在探测 display 插件时
报 `ErrorExtensionNotPresent`，未复现真机可完成评分后的现象。集成测试补充退出后窗口
必须消失的断言，Alpine 原版 13 类场景通过。真机观察以用户上述复测为准。

包身份及验证摘要见[回执](ipad-systemd-build59-20261202/verification.json)。
