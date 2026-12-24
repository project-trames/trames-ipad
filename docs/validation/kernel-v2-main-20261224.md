# Kernel v2 合入主线与跨端回归

2026-12-24

## 版本与口径

Runtime 合入点为 `c6851387`，保留已有 FUSE 和 overlay 修改。旧 JIT v1 未合入。仅在 JIT v2 保留跨地址空间双页失效测试，`42fa8570` 的 differential 测试 45/45 通过。Runtime 和五端远程分支已归一到 main。

| Runtime | 本轮范围 |
| --- | --- |
| `42fa8570` | 首轮产品回归及 Windows WHPX。Mac HVF 使用合入点构建的 Guest，后续 JIT 修改只涉及测试 |
| `bd07b773` | 有协议驱动时由驱动独占底层网络就绪事件，驱动退出后恢复独立等待。Linux KVM 与移动端复测 |
| `02cb2452` | FUSE 取消和轮询并发、已回收 PID 的 oom_score_adj、Hosted BOOTTIME 下界和终端测试依赖 |
| `664d5e9d` | 离线 Guest 磁盘中断路由及异步设备完成通知 |
| `9d3ef5ce` | vDSO 和系统调用使用相同的时钟基准，处理已到期的睡眠重启及组恢复唤醒 |
| `beb7068d` | 调度器先发布入睡交接，再重置合并通知。五端引用为 Android `826de31`、iPad `5ff15c0c`、Linux `b1827dc`、Mac `72d54ad` 和 Windows `50fc852` |
| `479bde74` | 分离独占唤醒中的就绪查询、协议推进和锁竞争重试。五端引用为 Android `8aea489`、iPad `3dd2e686`、Linux `cc1aae8`、Mac `61bba95` 和 Windows `cc3add6` |

结果按同一架构的 suite 与 case 去重，保留首轮和单例复测记录。对照 Runtime 的 `tests/gvisor/baselines/hosted-{hvf,whpx}-20261212.json`。Linux ARM64 用同 ISA 的 HVF 清单对照，不能据此推断原生 Linux 行为。跳过、无结果、超时、构建失败均单列。产品矩阵使用 `runtime/tests/acceptance/release-matrix.toml`，不把手工项、缺少适配或未运行的工作流计为通过。

## 内核和应用

- Mac Guest HVF 四核首轮 14,543 项。原始 FUSE 组中断，逐例定位到 `FuseInterruptTest.FatalSignalDequeuesUnsentRequest`。轮询与另一 CPU 撤销请求竞争时，原先要求调用方已获得访问权的锁会返回 Busy。队列与结果改用对象级 ControlMutex，等待 daemon 回复仍由 Readiness 驱动。重建后 FUSE 23 通过、1 跳过，带控制台的监视器上 host_pty 3/3 通过。累计 14,031 通过、506 跳过、3 失败、2 超时、1 无结果，与历史通过集相比没有新增非通过。
- HVF 保留差异包括 TUN 三项、PacketMmapTest.MmapCopy、Cgroup2Test.V1MountSucceedsAndV2OwnershipReturnsOnUnmount 及 FaultTest.InRange。前四项在已有 Linux 参考中也有非通过，cgroup 的 EBUSY 与旧参考的 EPERM 不同。详见[桌面差异记录](desktop-regression-fixes-20261212.md)。没有按断言修改原生 errno。
- Linux ARM64 原生与 KVM 两种传输、1/4 CPU 的应用和 IP 组合共 70/70，环境生命周期 251/251，硬件与 Vulkan 两种传输合计 78 项通过。网络修复后跨环境 372 项连续两轮通过。网络单测 Mac 303 通过、Linux 305 通过，各忽略 1 项。FUSE、procfs、时钟相关单测两端各 329 通过。
- macOS 与 Windows 的 CLI 各 12/12。两端 Firefox、真实窗口像素、代码编辑器、目录监视、终端输入、内存回收、数据库、Docker、共享文件夹与重启均有通过回执。Mac 远程桌面断开前独立 Metal 呈现对照为 0/35 和 0/35，断开后为 35/35 和 35/35。Windows 锁屏时只取得黑帧，解锁后键盘和 code-server 复测通过。验收输入在运行时发生变更的批次已另行复测。
- Mac 原版 Wayland 26/26。glibc 26/26，计入下述同一 ELF 的配置复测。libc-test 420 通过、60 失败、6 构建失败，历史通过集无新增失败。LTP 8/10 通过，fsync01 和 rename01 因没有可用测试块设备返回 TBROK。没有以宿主真实磁盘替代隔离设备。
- Android Moto X40 独立验证包在 Debian 上完成 12/12 应用，触屏滚动、焦点保持、DNS 和 HTTPS 通过。修正 Gradle 变更 Rust 归档后 CMake 沿用旧路径的问题。
- iPad 独立验证包使用与 Linux 应用矩阵相同的 ARM64 工具集，加入多终端所需的 setsid 和 stty。原始 XCTest 空载也在建立连接前退出 74。独立入口直接调用同一套 LocalSession 用例，经 release_acceptance.verify 核对逐项标识、退出码、标准输出和产物，12/12 通过。等待存储关闭后再清理临时目录，复跑 12/12 且关闭无错误。最终 XCTest 构建通过。此处未取得 XCTest 附件，也未覆盖移动端整套 GUI。
- 桌面自动化尚未覆盖首次安装、历史数据升级的完整 GUI 流程和主观音频体验。Windows 缺少原生音频设备配置及注入的剪贴板命令。Mac 剪贴板往返已通过。发布验收器单测 26/26。

## glibc 转换配置对照

ARM64 快照包含 `iconvdata/ISO8859-1.so`，构建目录缺少 `gconv-modules` 及附加配置。`posix/tst-regex.c` 的第 91 行调用 `iconv_open("ISO-8859-1", "UTF-8")` 返回 EINVAL，测试在执行正则匹配前退出 1。

在隔离的 /work 中重新解包，先执行原版 make test，再执行[原有复测脚本](../../scripts/release_qa/glibc-posix-retest.sh)，由源码目录补全转换配置。复测返回 PASS 和原始退出码 0，二进制 SHA-256 始终为 `7efa1e447f50701cbff2485f1f35523608d11d29f0e95e0c9c16e1c31878c7b8`。本次 tst-fnmatch 两次均通过，德语排序表为 2,586,930 字节。以后从相同快照重建应先检查 gconv 配置。

Windows AMD64 Dev 在 `beb7068d` 使用原有 native 快照，在临时挂载中运行同一套 26 项，25 项通过，只有 tst-regex 失败。确认相同的两份配置缺失而转换动态库存在。使用同一复测脚本补齐，tst-regex 原始退出码从 1 变为 0，SHA-256 保持 `bb10745b19016c1bde84782bbe5d7980aeb94dd13340a76cfb496f53ddf2c681`，tst-fnmatch 再次通过。Mac 和 Windows 各有 26 项通过证据。保留了首轮失败记录，未更改正则逻辑。

新解包的快照在隔离的 QA 环境挂载到 `/work` 后，先运行 `sh glibc-posix-retest.sh arm64 --prepare-only`，AMD64 将 `arm64` 改为 `native`，然后照常执行原始套件。此选项仅检查动态库并从对应源码补齐配置，不移动回执或重建 locale。分别提取两份原快照的相关文件在临时目录验证，连续执行两次成功，已有配置内容不符时拒绝覆盖。此前的全套结果来自原始运行和复测，未用新选项重跑全套。

## Linux KVM 与时钟

Linux ARM64 Hosted KVM 清单共 14,543 项。2 vCPU、2 GiB、25 秒首轮上限。进程回收相关用例在修复版通过，ReadvTestNoFixture.TruncatedAtMax 在 2 GiB 的长时复测仍被终止，4 GiB 下用时 128.661 秒通过。这是更换资源配置的结果，不代表 2 GiB 下达标。

单调时钟在分组和单例均复现向后跳变。测试先调用 vDSO，立即执行系统调用，再调用 vDSO，要求三次读数非递减。原先读时钟页用架构计数器推进，系统调用独立读取宿主 Instant，在 Linux 校时期间两条时间线出现差值。单例中一对相邻值为 6.908818114 秒和 6.908818035 秒。修复使系统调用按 vDSO 同一序列、频率、基准和有效期转换硬件计数，禁用、过期或不一致时保持原路径。KVM 的 clock_gettime 与 vdso_clock_gettime 合计 11 项通过、1 项跳过，包含连续各 10 秒的 MONOTONIC 和 BOOTTIME 对照。Mac vDSO 相关单测 12 项通过，解释器的会话恢复和睡眠重启测试分别通过。

## 桌面 Guest 与稳定版边界

- 同一 Alpine 在离线模式会卡住，开启网络后相同的 128 KiB 输入可以完整返回。异步磁盘也需要路由设备中断。修复中断后，单独读管道通过，但只写一个持久文件就报没有可等待的事件。设备已接受的磁盘操作有自己的完成通知，原等待队列没有将其计为外部唤醒源。
- Runtime `664d5e9d` 在启用中断前读取磁盘授权，并让正在等待设备回复的订阅标明完成来源。没有为整个会话关闭死锁检测。Mac、Linux 的通用通知和存储用例各 45 项通过。
- Mac Dev 的 Alpine 和 Debian、Windows Dev 的 Alpine 均通过离线 Guest → Hosted → Guest 同盘往返，验证了文件持久化、128 KiB 二进制管道、stderr 与退出码。两端 4 vCPU、4096 MiB 的驻留 Guest 在出站模式可运行命令，DNS 解析和环境内的回环连接通过。用宿主连接环境内同一监听端口，只有 Hosted 收到预期标记。Docker 版本命令仅验证 CLI。
- Mac `b007ce5`、Windows `d69a892` 支持在稳定版构建时显式打包匹配版本的 Guest 模板。默认继续使用 Hosted。现有主力环境需要宿主可访问的端口，Windows 还依赖目录共享。本轮不自动切换这些环境的部署模式。

## 停止与恢复

对 STOP 后重启的睡眠，在重新通过 seccomp 后检查原截止时间。默认、未屏蔽且未被跟踪的 CONT 在取消相反信号并处理组恢复后不再额外排队。保留实际恢复和 ptrace LISTEN 所需的通知。Mac 和 Linux 上信号与任务控制单测各 184 项通过。

- KVM 的 clock_nanosleep 和 sigstop 合计 19 项通过。最后一次调整后单独复测 sigstop 5/5。按上述口径，KVM 共 14,030 通过、507 跳过、3 失败、2 超时、1 结果无效，历史通过集无新增非通过。
- HVF Guest 的时钟、睡眠和停止四组 30 通过、1 跳过。`9d3ef5ce` 镜像复测 sigstop 时 4 项通过，SIGCONTAbortsSIGSTOP 一次 75 秒超时，同一镜像单独运行 0.711 秒通过。累计结果包含单例复测，仍需留意间歇性超时。

### WHPX 丢唤醒定位与回归

`FPStateTest.PreservedAcrossStops` 的父进程反复发送 STOP 和 CONT，子进程的八个线程交替执行系统调用、缺页并验证 XMM 数据。多次运行超时，最长 90 秒，没有打印寄存器不匹配。另一项 `SigstopTest.SIGCONTAbortsSIGSTOP` 使用 100 个线程各执行 10 次 fork。独立复测时只剩 4 个父进程线程，三个子进程均为睡眠态且进程待处理位为 `0x4000`，对应 SIGTERM。

保留同样并发和缺页操作、去掉寄存器检查的独立进度测试，在单核亲和性下 3.055 秒退出，默认多核下发送了 214,016 对信号，8 秒时停发，随后观察到子进程仍有 9 个线程，没有输出睡眠结束标记。只修睡眠重启与 CONT 通知未解决超时。

调度器集中归还执行槽时，原顺序先清理合并唤醒标记，随后才向等待队列登记入睡。中间到达的通知可能既找不到已睡任务，也看不到入睡登记。若 STOP 又被 CONT 取消，最终状态允许任务入睡，但通知标记仍置位，下一次 TERM 的通知会被合并掉。`beb7068d` 将已有的入睡登记移到清理标记前，沿用原队列锁。局部交接本身在同一把锁内完成。没有调整 CPU 数、超时、测试断言或浮点实现。

- Windows Dev 同一诊断程序多核下 3.045 秒退出，期间完成 61,516 对信号。原版 fpstate_stop 在 3.035 秒通过，原版并发 sigstop 在 32.402 秒通过。Mac 的调度及相关工作线程测试 125 通过、1 忽略。Linux KVM 独立并发 sigstop 通过，最终 Mac Guest 镜像同例 0.759 秒通过。干净提交构建的 Windows Dev 再次通过 fpstate_stop。
- WHPX 14,606 项累计 14,024 通过、527 跳过、4 项不适用、10 失败、39 无结果、2 超时。历史通过集无新增非通过。这是首轮加受影响用例复测的合计，不能作为一次全量无失败的结论。

## 稳定版恢复核验

Mac 1.5.5 先更新到 `9d3ef5ce`，完成调度修复后再更新到 `beb7068d`。检查签名、版本和模板一致性后，用稳定版程序在独立数据目录执行离线 Alpine 的 Guest、Hosted、Guest 同盘往返，二进制 I/O、退出码和恢复通过。保留更新前的程序及停机数据快照，按原部署恢复 Debian，核对 systemd、容器健康和两个宿主监听端口。其余环境维持停止。

### Windows 服务启动时的栈溢出

Windows 稳定版首次切换到 `beb7068d` 后，在原有多容器环境启动期间出现 `0xc00000fd`。三个工作线程的栈中反复出现同一组符号，每个线程约 4,875 次。根据符号和源码，独占唤醒从 `IoSignal::fire` 经 `WatchResource::resolve_with`、`DirectFd::peek_poll` 进入 `Socket::poll_state`，推进网络协议后释放 `FabricGuard` 又能触发同一通知。

程序回滚到 `ecf5646d`。恢复过程中，旧的验证任务与恢复操作重叠，导致再次停止服务。数据库容器异常退出后，运行目录内残留空的套接字锁文件。确认容器停止并保留该空文件的副本后恢复启动，未直接修改数据库数据卷。核对原有 11 个容器、9 个系统服务、2 项健康检查和 10 个宿主端口，数据库接受连接，应用健康端点返回 HTTP 200。

`479bde74` 让独占通知只采样套接字状态，实际轮询继续承担推进协议和登记读取阈值的职责。登记等待遇到对象锁竞争时，解锁通知直接唤醒父等待者重试，避免再次进入文件就绪回调。相关网络、同步和 epoll 测试在 Mac 通过 486 项、Linux 通过 489 项，各忽略 1 项。最后一次修改只复测受影响路径，未重新执行五端全套回归。

### 修复后的桌面验证

在 Mac 稳定版候选及 Windows Dev 的独立测试环境内，6 个线程分别创建 epoll 实例，以 `EPOLLIN | EPOLLEXCLUSIVE` 监听同一个非阻塞 TCP 套接字，3 个客户端线程并发连接并校验回显。每轮 48 个连接，连续 3 轮，两端各完成 144 个连接，环境正常停止。该场景验证并发通知和数据传输，不能替代多容器冷启动。

- Mac 稳定版 1.5.5 已安装 `479bde74`，签名和模板核验通过，独立数据目录的 Guest → Hosted → Guest 往返通过。按原 Hosted 配置重启 Debian，更新前的系统服务、容器健康检查和两个宿主监听端口均已恢复。
- Windows Dev 已安装 `479bde74`，同盘往返通过。同版本稳定版候选直接使用停止的 Dev Alpine 离线运行 Guest，验证 x86_64、128 KiB 二进制回显、标准错误及退出码 37，前后环境状态一致。主力稳定版保持回滚后的 `ecf5646d` 和 Hosted 配置，复核服务、数据库、健康端点与端口均正常。尚未用修复版再次启动该主力环境。

### Windows 二次切换和 Overlay 目录项回归

第二次切换前停掉应用与数据库，确认 PostgreSQL 退出码为零、进程锁已移除，在原机保留冷备并检查归档。原 Hosted 实例在 31 秒内正常退出。稳定版更新到 `479bde74` 后，原服务实例启动，观察期间未再出现前次栈溢出。另有两个独立问题，不能据此宣告主力服务全部通过。

1. 容器运行目录中重新出现上次保留的空套接字锁。确认容器停止后，单独移开空文件并重新启动数据库，数据库恢复接受连接。两份空文件的 inode、修改时间相同，硬链接数为 2。另一个有效锁使用不同的 inode。此现象不能仅以非正常关机解释。
2. 三个代理单元依赖套接字激活，直接启动服务没有监听描述符。原有 socket 单元配置在 Docker 后启动，同时默认排在 `sockets.target` 前面。Docker 又排在 `basic.target` 之后，后者依赖 `sockets.target`。`systemd-analyze verify` 重现三个循环并返回 1。仅对相应单元移除默认排序，显式保留系统初始化和关机依赖，保留原 Docker 依赖。在临时目录和实际配置上静态验证都返回 0，未重载或重启服务。此调整仅适用于该站点的服务配置。

在独立 Windows Dev 环境中对 `479bde74` 做文件系统对照。打开合并视图内的上层文件，保留描述符并延迟卸载挂载点，在上层改名，再通过旧描述符修改权限并同步。原路径重新出现，硬链接数变为 2。将原路径替换成新内容后再次修改旧描述符权限，重启后两个名字都指向旧内容。这条路径能复现现场的目录项异常，现场没有保留逐次系统调用记录。

Runtime `a613f028` 将元数据变更和名称发布分开。已有上层 inode 的属性变化不再重新插入旧路径，新增、替换、改名和首次复制到上层仍可发布目录项。磁盘回归在修改前失败，修复后 Mac 126 项通过，Linux 127 项通过，各忽略 1 项。范围包含 Overlay、存储和日志测试。五端引用为 Android `86fc22d`、iPad `5f506ced`、Linux `732ee6e`、Mac `730f245` 和 Windows `7ca7e59`。

用 Windows 稳定版候选 `7ca7e59` 在 Dev 数据目录重复上述 Hosted WHPX 对照。旧路径未复现，保留项的链接数为 1。重新启动独立 systemd 环境并重新挂载后，新文件读出 `replacement`，旧文件读出 `old`，原 inode 保留权限 `0640` 和单一链接。另在隔离的 Alpine 上用 4 vCPU 和 4096 MiB 通过 Guest → Hosted → Guest 同盘往返、二进制 I/O 和退出码检查。修复版仅构建和验证候选包，未替换正在运行的主力实例，未进行新一轮服务恢复。
