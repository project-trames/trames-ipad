# CLI 映射文件导出死锁修复（2026-12-02）

修复完整复测中 glibc 验收的 120 秒超时。guest 实际已完成并输出结果，阻塞发生在退出后的 `--export`，不是 benchmark 工作量过大。

## 原因与改动

Runtime 在 guest 退出后仍保留文件映射的 publication lease；同步导出要求同一 backing 的独占 layout admission，但已经没有执行中的 guest 推进其释放，因而一直等待。

CLI 在运行结果、同步与指标处理完成后，取得既有 `host_control_view()`，释放 Runtime，再执行导出。继续使用原 namespace、原文件与既有 admission；没有绕过租约、添加同步线程或改变 guest 运行路径。Runtime 源码与各产品 pin 无需变更。

早期将安装校验换成轻量探针的尝试同样超时，已撤回；本次保留原 `glibc.py`、C fixture、120 秒单项预算、完整 ABI/locale/浮点/升级恢复/损坏保护断言。

## 验证

| 检查 | 结果 |
| --- | --- |
| Linux 原死锁的独立对照 | 同一探针无导出正常；旧 CLI 导出在 25 秒看门狗终止时已输出 PASS 和最终 metrics，新 CLI 约 0.33 秒完成，导出字节与 bundle 完全一致。 |
| Linux glibc 功能验收 | 原有 18 项通过，约 10.46 秒；`--bench-rounds 0` 仅关闭独立性能轮次，原安装/恢复步骤中的 bench 不变。 |
| Apple glibc 功能验收 | 同一原版 fixture、QEMU oracle、locale 输入；原有 18 项通过。 |
| 映射数据与导出契约 | Apple/Linux 各测试 1 核磁盘、4 核磁盘、4 核内存：未显式 msync/munmap 的 8192 字节 MAP_SHARED 数据及第二个普通文件逐字节正确；保留 guest 退出码 7。磁盘配置再次导出到已有文件均拒绝且不改变宿主内容。 |
| 构建与静态检查 | Apple/Linux release CLI 构建通过；Apple CLI clippy `-D warnings`、workspace fmt 通过。 |

Linux 复用原 QA 源码快照及 Cargo 缓存，仅覆盖并在构建后恢复 CLI 修改；glibc fixture 和验收脚本 SHA 与当前源码一致。Apple 使用当前工作区。具体二进制、源码、输出 SHA 见结构化回执。

一次 Apple 验收最初未传 Linux 已准备的 locale 目录而失败，补齐相同输入后通过，原失败保留；一次独立对照误用已有导入存储得到 EEXIST，随后改为新存储通过。两者均未计入通过结果。

## 其余遗留

KVM code-server 完整浏览器路径仍可打开、修改、保存并重开文件，终端尚未通过。独立原版 node-pty 能在约 2 秒内启动 shell、收发命令并退出；基础 detached shell 环境解析也能完成，完整应用负载下仍出现 shell 环境解析超时。诊断未提高超时、关闭默认功能或计作修复。

KVM gVisor 的 4 个超时及完成顺序断言、性能资格问题继续保留；JIT code-server 握手和 Android 仍按此前范围停靠。没有重跑完整发布矩阵，没有更改审核资料或上传/安装 IPA。原有 iOS build 60 未提交改动保留。

结构化记录：[cli-export-followup-20261202.json](cli-export-followup-20261202.json)。压缩回执包含原失败、完整通过输出及额外映射探针，使用现有构建缓存，没有新建 Cargo 缓存。
