# 跨产品 Release QA：修复进度（2026-12-01）

当前阶段（2026-12-02）：首轮发现完成，已完成多批修复及局部回归。所有者要求先停在这里，暂停继续排查握手。最终完整复测及性能门禁尚未完成，不能据此宣布发版通过。

首轮范围、基线、失败与阻塞见 [首轮记录](release-qa-20261201-round1.md)。Android 产品及真机测试依所有者指示暂不执行；iPad 使用模拟器。

| 已处理项目 | 已验证结果 |
|---|---|
| Wayland/Vulkan compact FD 请求认证 | Apple/Linux 单元回归通过；默认路径 vkcube 通过；iPad 模拟器原始窗口、SHM、编辑器、IME、vkcube、vkmark 整体通过 |
| JIT raw RAM 的 musl LL/SC 循环 | 原始地址回归、guarded/raw 并发回归通过；159 项差分测试通过；原始 Node 24 JavaScript 恢复执行 |
| pidfd 非主线程错误码 | Apple/Linux 聚焦回归及原始 KVM gVisor 对应用例通过 |
| devpts retained root | Apple VFS 1,326 通过、2 忽略；Linux VFS 1,335 通过、2 忽略；原始 KVM 六个 PTY 失败项通过 |
| 静态 musl codec 镜像边界 | GNU/musl 各 6 项、Apple 5 项相关测试通过 |
| seccomp 测试的有界执行等待 | Apple 聚焦回归通过；保留原有信号帧、寄存器和执行归属断言 |
| iPad 首轮五个失败项 | 修复版五项聚焦回归全部通过，0 失败、0 跳过 |
| KVM 映射同步、物理页批量回收和缓存根版本 | 原有硬件回归通过；原始 code-server 默认 10 秒父子握手已多次通过（最近约 7.16 秒），浏览器终端仍未通过 |

iPad 的四个界面测试按当前产品行为纠正：实际 host manager 请求、菜单中的新建终端动作、当前菜单标签、停止的 Debian 环境删除确认。旧的应用级授权弹窗和 Android 行预期已不适用于本轮产品配置。

原始 KVM gVisor 的 11 个首轮失败项已全部通过聚焦复测，包含 PTY、pidfd、`/dev/shm`、截断与 xattr。其中部分来自挂载及归档所有权夹具纠正；不能全部归为产品代码修复，也不能替代最终全套运行。

仍在处理：Linux JIT code-server 默认 10 秒父子握手超时、KVM 浏览器终端、openat2 InRoot 竞态、Linux/Mac 剩余验收和配对 Runtime 元数据。不放宽应用握手期限。

后续 KVM 聚焦复测中，proc PID 回收、openat2 Beneath 挂载竞态、Unix socket 凭据与进程回收竞态已通过。随后 `MmapEternalTest.PageTableLeak` 使用原始工作负载于 387 秒通过；`ReadvTestNoFixture.TruncatedAtMax` 使用正确的自动内存额度后通过。此前 137 退出发生于夹具默认的 512 MiB 进程额度，未发现宿主 OOM 证据。其中 signalfd 并发 exec 的资源通知现已修复并通过两次原始复测；openat2 InRoot 原始 300 秒复测仍超时，短时追踪显示挂载和路径遍历持续推进，尚未豁免。

可执行文件写入通知修复已补齐整体与页级代码版本。原始 mmap 集成在内存、磁盘路径通过，覆盖 pwrite 后执行、别名、fork、截断和持久化；Apple/Linux 定向回归通过。1/4 CPU 内存额度、兼容日志、设备、内存和磁盘终端、SMP、完整 musl、Vulkan compute、命名空间聚焦回归均通过。

零长度原生 memset、IPv6 虚拟网关和忙 CPU 下 exec 完成通知均已通过 Apple/Linux 定向回归。原始 signalfd 并发 exec 已两次通过。完整 accelerator、M3 的 36 项 QEMU 对照、虚拟网络、Linux compatibility、1/4 CPU 容器、C ABI embedding、cgroups 均已通过聚焦验收。原始默认 runc 的 Docker exec 与 storage 流程分别于 29.48/28.39 秒通过。BPF/cgroup 夹具按原始 Linux 行为纠正，未改产品错误码来满足旧断言。Debian 固定输入复用现有缓存，四项 SHA 完全匹配。

握手专项：JIT 的代码失效处理原先扫描全部 32,768 个缓存槽，现仅清理确实建立过链接的槽，完整保留原生跳转表和间接分支缓存失效。162 项单元和 159 项差分检查通过。原始 code-server 版本入口从约 24 秒降到约 13 秒，但默认 10 秒父子握手仍失败；单 CPU 对照也失败。持续运行预算与正常 C ABI 会话保持一致，未改变应用期限。Linux 代码发布的独立 RW/RX 映射候选又通过 163 项单元和 159 项差分检查，Apple 条件编译检查通过；实际应用效果仍在验证，尚不计作已解决。

最新握手专项中，JIT 的 64K 缓存扩大候选因原生 fault-site 表满和内存增长而放弃；同容量热度淘汰候选虽通过 165 项单元与 159 项差分测试，原始握手仍失败，也已撤回。保留失败与资源证据，不用增加握手期限代替修复。

新的按页硬件借用修复避免借用 4 KiB 时撤销整份 2 MiB 匿名区域。共享内存测试 Apple/Linux 通过，真实相邻页执行回归通过。随后把可写发布记录刷新收窄到受影响页与实际需发布的绑定；128 页仅改一页的回归不再查询其余 127 个私有页。KVM 累计 42 项检查通过。最近完整浏览器验收仍是打开、重开、编辑落盘通过，终端执行失败。

Linux 显式程序启动漏设登录环境 HOME/USER/LOGNAME/SHELL 已修复；登录变量及显式 HOME/SHELL/cwd 覆盖两项检查通过，Home directory not found 日志消失。原始 shell 环境解析命令独立执行约 2.2 秒完成，原始 node-pty 一次性命令与交互 shell 也分别通过，但完整 code-server 中仍有 shell/扩展宿主超时。

当前宿主可用约 106 GiB。Apple 构建复用主仓 `target`，Linux 构建复用既有统一 `linux-target`；保留 20 GiB 空间底线。

Mac 的独立 CLI 请求含 user 字段，而 Runtime 的严格 wire schema 原先拒绝该字段，导致运行中传输立即断开。现已对齐协议并解析 guest 用户，未知非 root 账户不会落入 root 默认值；Apple/Linux 各 7 项 Host 测试通过。隔离 Mac 测试包的原始 controls 验收 51 个操作全部通过，包含运行中双向传输、64 MiB 文件校验、权限拒绝、超时及取消。此前 CLI 集成通过结果复用；packages/systemd 仍待后续处理。

最近 JIT 的 48K 缓存/2M 恢复表实验通过 164 项单元、159 项差分测试；安静环境版本探测约 13.55→11.15 秒，峰值 RSS 689,268→926,856 KiB。该比较只作资源观察，未构成合格性能门禁；默认 10 秒父子握手仍失败，因此没有采用此容量候选。实际及隔离源码均已确认恢复原来的 32K 缓存与 1M 恢复表配置。

暂停时的未完成事项：

- JIT code-server 默认 10 秒父子握手仍失败；KVM 父子握手最近约 6.45 秒通过，但完整浏览器终端仍失败。
- openat2 InRoot 原始竞态长测试、Mac packages/systemd 余项、最终性能门禁与统一完整复测尚未完成。
- 所有者随后要求按当前版本全面提交：Linux 已验证候选与 Mac 夹具已从隔离快照整合回实际仓库，既有内容已完整备份并核对。此次归档包含共享 Runtime、iPad 主仓、Mac 与 Linux 的配套提交及 Runtime pin；具体提交号见各仓库 Git 历史。它不代表最终验收通过。
- Android 仍按所有者要求不执行；iPad 结果仅为模拟器。

暂停核对：本机与 Linux QA 虚拟机中未发现本轮构建、code-server 验收或诊断进程继续运行。保留原始失败、冻结候选、源码补丁与日志；没有开始最终统一完整测试，也没有生成“全部通过”的发布结论。

证据：`target/release-qa-20261201/ipad-focused-fixed.xcresult`、`ipad-focused-fixed-summary.json`、`target/local-ci/io/release-qa-20261201/gvisor-kvm-focused-retained-root/summary.json`，以及各聚焦回归日志。当前版本按所有者要求提交归档；后续恢复 QA 时仍需完成余项、最终统一复测与报告。
