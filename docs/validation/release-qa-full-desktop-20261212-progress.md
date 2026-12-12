# Windows / Mac 全量验收进行记录

所有者在 P0 完成后明确要求执行全部矩阵。目标包括所有后续应用、图形、安装升级、交互、生命周期、标准兼容及性能项目；不再以 P0 或当前已接入项目代替完整范围。Android/iPad 继续暂停。此文件是进行中记录，不是全量通过报告。

## 本轮新增结果

- 两端离线 Cargo 编译及 24 个单测通过。
- 两端 SQLite WAL：8 进程并发写入、800 行、完整性校验、重开持久化通过；PostgreSQL 初始化、事务写入、daemon 重启后 sum 校验通过。PostgreSQL 并发事务仍需补充。
- 两端真实 Node HTTP/WebSocket 服务：guest 与宿主分别请求及 WebSocket 升级/掩码回显、正常退出通过。
- 两端 Docker 默认 runc/overlay2、默认 seccomp、离线 BusyBox 镜像、容器数据持久化、daemon 重启通过。容器与 guest/宿主端口请求还需要补齐，当前不能单凭此项声称矩阵完整网络 oracle 已完成。
- 框架回归 11/11 通过，包含真实 loopback Web 合成测试及 Mac busy 状态保留检查。

结果目录：

- `target/release-qa-full-macos-apps-20261212/`
- `target/release-qa-full-macos-web-20261212/`
- `target/release-qa-full-macos-web-preserve-busy-20261212/`
- `target/release-qa-full-windows-apps-20261212/`
- `target/release-qa-full-windows-docker-ns-20261212/`
- `target/release-qa-full-macos-docker-ns-20261212/`

## 发现并处理的框架问题

1. Mac `env list --json` 使用 `running / busy` 状态。原适配器仅识别 `running`，在已有构建运行时错误取得 start 所有权并于收尾停止环境。已修复，未知状态拒绝执行；实际 Web 验收后已有构建环境仍 running。
2. gVisor 旧脚本使用 env run，不能向现有 systemd guest 传命令。已改为 env start/exec/stop；env put 只能在停止状态部署，已有 ELF 核对 SHA-256 后直接复用。
3. 长驻 guest 中，gVisor 挂载测试污染后继用例。每批改用独立 mount/PID/net namespace 及 private mount propagation；chroot、pivot_root、clock_gettime 41 项定向执行得到 38 pass、1 fail、2 skip，时钟套件不再连锁无结果。之后重跑全库存，保留最初错误轮次。
4. Docker 的长临时目录超过 Unix socket 长度限制。缩短临时目录并使用独立 PID/mount namespace，客户端加超时；清理异常要保留原结果和日志并显式报告 cleanup_error，不能丢失整个回执。

## 原始标准套件状态

Windows 使用现有 Dev cts 环境、所有核心、auto memory；无第三套注册表。固定原始 gVisor 输入：`target/compat-inputs`，260 组、14,606 个启用用例。当前完整有效轮在 Windows `target/release-qa-full-gvisor-ns-20261212`；失败、跳过及无结果如实保留，不改断言。早期 affinity 等失败需要与 native 参考比较，不能直接定性全部为产品回归。

Mac 历史 ARM64 ELF 已清理。现有 Dev Debian 中从 checksum 固定的 gVisor 源码构建，GCC 首轮及串行重试均有 8 个编译器内部 SIGSEGV（251 个原始静态 ELF 已产出但 selection_complete=false）。日志保留：`target/release-qa-full-mac-gvisor-build.log`、`target/release-qa-full-mac-gvisor-rebuild-failed.log`。独立 Clang 工具链正在重建原始源码，日志 `target/release-qa-full-mac-gvisor-clang-build.log`，不得将未完成构建称为完整库存。

## 尚需继续

- 完成两端原始 gVisor 及原生参考对比；Mac 需要完成构建、库存导出和长驻 Dev 薄适配。
- Wayland SHM、Vulkan cube、foot、GTK 原生窗口与关闭 oracle。
- Docker 网络、数据库并发事务、code-server 文件监听与终端。
- 首次安装/旧稳定版升级的可恢复数据备份与真实 UI；保留现有 Stable 和现有 Dev 环境，不另建第三套部署。不得直接清空用户数据来冒充验收。
- 键盘/缩放、双向剪贴板、宿主文件/端口/托盘和音频自动部分。
- 连续启停、内存回收、断网/恢复生命周期；先结束编译/其他测试后执行会停环境的项目。
- LTP 精选、上游 musl/glibc、原始 Wayland 协议套件、Vulkan CTS：锁定原始输入及原生比较，不拿自写 smoke 冒充原始标准套件。
- Geekbench 全核心及宿主基线、固定工作微基准；避免与其他重负载并发采集。
- IME、音频体感人工项目仍独立列出，不自动判 pass。

已确认 LTP 20250930 原始提交：d2550ffbbcfe163212cd7e9c132db65ae0fa06ed；glibc 2.42 原始提交：d2097651cc57834dbfcaa102ddfacae0d86cfb66。尚未形成这两项执行结果。

## 后续执行更新（仍在进行）

- 用户已授权 Mac 辅助功能；foot 原生截图、AX 关闭、退出码 0 已通过。Windows 同项也通过。测试负载需显式处理终端关闭的 HUP，否则原始 foot 正常报告 child signal 1，不能把这一默认行为伪装成退出码 0。
- 原始 libc-test 按真实 runtest 退出码重新收集（make 自身吞退出码，非空 .err 也可能仅是子进程 setrlimit 提示）：Mac 486 目标为 415 pass / 65 failed / 6 build_failed；Windows 为 457 pass / 27 failed / 2 build_failed。原始输出全部保留。前一版空日志判定的 480/484 failed 是收集器错误，不能当产品结论。
- 原始 LTP 固定 10 项两端均有 TFAIL/TBROK，输出集中在监督/子进程层，待 native 对照定位。
- Mac 259 组 ARM64 完整构建已完成，库存 14,543 enabled / 28 disabled，原始 ELF 与 runfiles 审计零错误。原始 ARM64 的 32bit/time/vsyscall 零用例组已正确保留，未从分母删除；Clang freestanding rseq helper 的 GCC 参数警告适配不改变原始源码或断言。
- Mac 长时有效 gVisor 输出：`target/release-qa-full-macos-gvisor-mapped-20261212/`；冻结源：`target/release-qa-gvisor-desktop-mapped-20261212.py`。此前缺 ip 工具、CLI 可选 PTY 参数错位造成的 XML 导出错误轮已停止并保留。Windows 完整有效轮路径不变，目前已超过一万项。
- Windows 原始 vkcube 60 帧及非软件 Vulkan 物理设备检查已通过。Mac Vulkan 工具实际失败为 `Found no drivers`，该 Debian fixture 内没有 `/usr/share/vulkan/icd.d`，需要进一步区分安装/配置缺口；不能宣称 Mac 硬件图形通过。
- 重负载下 foot 固定等待两秒可能截到真正的白帧。截图适配器改为在有界窗口内等统一 sRGB 三色 oracle 后再原生关闭，仍由最终报告独立验证 PNG；不延长测试到无限等待、不放宽颜色断言。
- 已在 Linux 原生对照节点准备 GCC/Make/Musl/CMake 等构建依赖，采用 `--no-remove`，下一步运行同源参考。原生 AMD64 不能当作相同 ELF 的 ARM64 原生结果。

## Linux 原生参考与当前差异

原生参考不以 root 在宿主根直接跑：自动审批拒绝该方式后，改为显式 uid/gid 0..65535 映射 host 1000000..1065535、私有根及 mount/PID/net/UTS/IPC namespaces、只读测试输入和单独可写结果目录。隔离时钟 GTest 预检已通过；完整 AMD64 同 ELF gVisor 参考正在 Linux `native-gvisor-full-v2` 执行。

Linux musl 同源 libc-test 库存为 458 pass / 24 failed / 4 build_failed；与 Windows 的 457 / 27 / 2 不可仅比较总数。逐项有 9 个 native-pass/Windows-nonpass、8 个 Windows-pass/native-nonpass（后者保持通过，不修改）。这些是同源、同 musl 家族的不同发行版构建，不是完全相同 libc 的精确二进制 cohort；原始输出和编译身份需一起查看。

本轮已经验证的共享负载与 ARM64 完整枚举修复提交 Runtime `02ac23a0`。全量测试尚未结束，此提交不代表完整发布验收通过。
