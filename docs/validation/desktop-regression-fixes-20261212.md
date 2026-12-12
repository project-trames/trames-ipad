# 桌面验收问题复验（2026-12-12）

本轮只更新 Dev，使用原数据路径。预期 Runtime 写入私有目标的 `expected_runtime`，核对完整提交号后才启动工作负载。旧基线见[全矩阵记录](release-qa-full-desktop-20261212-progress.md)。

## 当前结论

以下是分批修复和定向复验。原始失败、跳过和环境限制仍保留在基线中。

- Windows gVisor 的 161 项差异中，158 项在原挂载条件下通过，3 项在对齐 Linux 挂载条件后通过。保留 280 项反向差异。没有重跑全部 14,606 项。
- Windows 和 Mac 的 glibc 精选各累计通过 26 项。Windows musl 的 9 项差异中，5 项在原条件下通过，4 项有运行条件要求。
- 两端 PostgreSQL、fio、vkcube 和 code-server 均有通过记录。工作台使用 Mac Debian 和 Windows Alpine。另一个 Windows Debian 环境单列。
- 发布矩阵仍未全绿。Intel 的 14 项 CTS 失败也在 Win32 原生复现。Wayland WSI 构建受内存压力阻塞。LTP 两项需要测试块设备，Mac 仍缺对应架构的原生 cgroup 对照。宿主集成和人工项目详见全矩阵记录。

## 共享映射权限与图形

- Runtime 3fcc28a3 保留只读描述符创建的共享 /dev/zero 映射写权限上限。关闭描述符后仍拒绝写升级。可写共享和只读私有映射保持允许。Apple 和原生 Linux 单测均通过。
- Windows 和 Mac 都重新核对原 LTP mprotect01 ELF 的 SHA-256，在私有 PID、网络和挂载命名空间内以 PID 2 执行，三项分别返回 ENOMEM、EINVAL、EACCES。两端 3/3 TPASS，日志为 target/qa-zero-ltp-{win,mac}.log。其他 LTP 用例沿用历史状态。
- Mac 产品 77be7db 在签名前校验、打包 musl 与 glibc ICD，冷启动时安装匹配版本。Apple M6 集成 GPU、MoltenVK 1.4.2。首轮遮挡导致 SHM 取帧失败，激活后 vkcube 才继续。验收只激活唯一匹配的 Dev 渲染器，保留原像素校验。target/qa-zero-mac-foreground 中 SHM、vkcube 60 帧、foot、GTK 全部通过，cube 耗时 2.05 秒。
- Windows 更新到 279af143 后，fio 3.39 启动和固定任务通过。原始 32 MiB 总量、随机种子、fsync 和 JSON 断言未改。见 target/qa-279-win-retry。不据单次通过归因原 SIGABRT。

## PostgreSQL 和调度

Windows 3fcc28a3 实测客户端在 Unix socket 建连时超时。临时诊断库执行 8 路 psql --version 约 0.13 秒。默认缓冲区上执行 8 路独立连接 select 1 最慢 15.15 秒，小缓冲区对照为 1.36 秒。诊断时启用 WHPX 汇总计数，不能作为正式成绩。Mac 独立低频采样指向跨地址空间暂停集合的 BTreeSet 插入。原始日志保存在 target/qa-pg-diag.log、target/qa-pg-small.log、target/qa-pg-mac.sample。

共享匿名页已由 SharedPage 保持物理所有权并同步字节访问。Runtime 5e0a41ab 允许不同地址空间独立提交本地映射变更。曾尝试跳过页面版本刷新，发现已有测试要求变更页继续发布脏元数据，已撤掉该尝试。内存回归 Apple 401 通过、Linux 388 通过，各 4 项忽略。另有宿主启动和共享 futex 回归两端各 7/7。

Runtime 36d1ec4d 在宿主启动进程重置信号时保留 fork 继承的 CPU 掩码。原实现回退到 64 位全开，导致 sched_getaffinity 与实际 CPU 数不符。

正式数据库验收使用默认缓冲区、8 路并发、200 个独立事务、10 秒连接超时和 30 秒单命令超时，检查余额、行数、重启后的总和与余额。ac24bc3b 的 Mac 结果为 19.72 秒通过，见 target/qa-shm-mac-pg。旧 150 秒数据包含 SQLite，不能直接当作同口径对比。

Windows 同一负载在 ac24bc3b 上 36.02 秒通过，见 target/qa-shm-win-pg。gVisor 原版 affinity 套件 14/14 通过，包含旧基线的 6 个差异，见 target/qa-shm-win-build.log。该版本对应 Windows 61f674d 和 Mac 98696e2。

## systemd 设备

Windows cts 在系统启动和隔离测试命名空间内都显示 /dev 为临时文件系统，且缺少 /dev/fuse 和 /dev/net/tun。Runtime e7e2c4b9 在 systemd 的每次启动中创建这两个已有的虚拟字符设备。Apple 和 Linux 单测实际打开两个文件并检查对应的 VFS 设备对象。该操作不映射宿主设备。

复测使用原始 ELF 和默认上游断言，结果在 target/qa-{mixed,device,ping}-e7e2c4b9.json。Windows 混合组 4/4 通过，包含 ForkTest.Affinity。设备组 123 项，119 通过、1 跳过、2 失败、1 超时。其中网卡绑定的三个套件共 74/74 通过。FUSE 23 通过、LookupUpdatesInode 因上游 GVISOR_FUSE_TEST 要求跳过。两个组通过的用例与旧 Windows 非通过且 Linux 通过的集合按套件和名称匹配，共 104 项。对应 Mac d0962ff 和 Windows ae4f227。

TUN 的 CreateWithExclFlag、LargeWritesFailWithEMSGSIZE、TUNNoPacketInfo 在原生参考端也未通过，仍保留原始非通过状态。不能按上游断言直接把 Linux 的 EBUSY 改成 EEXIST，或把写入超过 MTU 一律判为 EMSGSIZE。

## 进程组、网络前置条件和套接字凭据

Mac 在 target/qa-mac-affinity-fixed 通过 15/15，包含 ForkTest.Affinity。Windows 独立重跑 ping 时，36 项由于 ping socket 不可用全部跳过。对照固定版本的 native-init.c 和 native-sandbox.sh，桌面适配器现在让非 PTY 测试的私有 PID 1 建立新会话，仅在 ping 套件的私有网络命名空间设置 ping_group_range。保留真实 PTY 的控制终端。Mac target/qa-mac-session 的 14 项 SetOwn 与 36 项 ping 均通过，耗尽端口的用例另计。

Runtime 32404685 在 AF_UNIX 建连、监听和配对时用已有 PidReference 保留命名空间翻译。最后一个引用释放后允许回收，不保活进程和套接字。Apple 和 Linux 的 ipc 单测各 62/62。Mac target/qa-mac-peer 选中 85 项，25 通过、60 上游跳过。之前 PeerCredSurvivesPeerExit 的两个失败参数 0 和 6 均通过。

Windows 32404685 的 target/qa-session-32404685.json 同样通过 14 项 SetOwn、36 项常规 ping、25 项 PeerCred，另有 60 项跳过。target/qa-remaining-32404685.json 的 11 项中，exec_binary、poll、select 各一项复验通过，不归因。PingSocket.ICMPPortExhaustion 单独复测通过，Mac 80.075 秒，Windows 307.267 秒。至此，原先 161 项 Linux 通过而 Windows 未通过的候选中有 153 项分批复验通过。反向差异不作改动。对应 Mac a995bb5 和 Windows 278f076。

## 挂载路径和文件限额

- Runtime 249f9829 让文件映射标签包含挂载点，并让 proc 阅读者的根目录使用相同坐标。覆盖独立 tmpfs 和绑定子目录。Apple、Linux 映射和 FUSE 回归各 88 项通过。
- Runtime dec07c5b 修复 tmpfs、memfd 在分配范围超过原文件长度和 RLIMIT_FSIZE 时漏发 SIGXFSZ 的问题。Linux 非特权进程以匿名临时文件核验，shmem 即使 KEEP_SIZE 也会在此时返回 EFBIG 并发信号，原范围在 EOF 内不受新限制影响。Apple、Linux 各 17 项通过。
- Runtime 8b97be92 在读取 chroot 外已打开文件的 proc FD 链接时沿用目录的原始挂载链。Apple、Linux 各 14 项通过。Mac target/qa-mac-path 通过 12 项 chroot、2 项 AnonNameFile 和 FallocateRlimit，共 15/15。

## ICMP 队列

Windows 端口耗尽测试期间两次读取 Dev 工作集，分别为 4.77 GB 和 9.14 GB。这些离散值不是峰值。原实现绑定每个 ICMP 标识符即分配收发各 64 KiB，65,536 个套接字仅载荷数组合计 8 GiB。9b4784cb 改用既有数据报队列的按需增长，保留每侧 16 包和 65,536 字节上限。Apple 网络回归 14 项、Linux 13 项通过。

新版完整 ping_socket 两端各 37/37。端口耗尽子项 Mac 81.690 秒，Windows 168.356 秒。Windows 新版同一 Dev 服务进程在该项执行中工作集 453,173,248 字节，完成全部 37 项后读取 PeakWorkingSet64 为 519,495,680 字节。前一版单跑压力项，新版按套件运行，耗时不作严格同比。见 target/qa-mac-icmp 和 target/qa-icmp-9b4784cb.json。

## 本轮剩余差异

Windows 9b4784cb 默认 systemd 挂载下，target/qa-path-9b4784cb.json 证实 chroot、fallocate 和两项映射路径已通过。至此 157/161 已在原始挂载下分批通过。另四项是 SUID、SGID、sysfs 挂载、devpts 目录读取。桌面脚本增加显式 `--native-mounts`，在每个测试的私有挂载命名空间内建立与 Linux 参考相同的临时目录、sysfs 和 devpts，XML 仍写在独立的导出位置。结果与默认挂载分开保存和校验，禁止跨配置套用已有结果。

- Mac 9b4784cb 在该挂载模式复现 BasicPtyTest.Getdents 的 errno 95。路径查询误将实例自己的根目录当作依赖进程伪文件缓存的节点而拒绝执行。Runtime 4face6d3 仅允许读取原 devpts 实例上的真实目录根，并检查主端关闭后目录项消失。Apple 和 Linux 的 PTY、路径查询单测各 45 项通过。
- Mac 的 FaultTest.InRange 按上游 fault.cc 设计在 SIGSEGV 处理器中直接 exit(0)，无法生成 XML。单独运行该用例，预建并验证 TEST_PREMATURE_EXIT_FILE，要求处理器删除文件、退出码为 0、运行行后紧跟回执、无失败诊断。普通 XML 缺失仍报 no_result。target/qa-mac-fault 通过 2/2，框架通过 22/22。
- Mac target/qa-mac-retained 仍有三项断言失败、两项超时。TUN 两个断言、TUNNoPacketInfo 和 PacketMmapTest.MmapCopy 的状态也出现于 AMD64 原生 Linux 参考。Cgroup2Test.V1MountSucceedsAndV2OwnershipReturnsOnUnmount 在 Mac 返回 EBUSY，AMD64 原生参考返回 EPERM，不能据此认定语义一致。仍缺同架构原生参考。未放宽上游断言。

## gVisor 差异逐项核对

按原始套件名和用例名匹配 `target/release-qa-full-native-windows-gvisor-diff.json`，仅从 161 个 Linux 通过而 Windows 未通过的键中扣除后续实际 passed 的键。下表各行是累计剩余数。原来 Windows 通过而 Linux 未通过的 280 项不作反向修改。

| 分批回执，均位于 target | 剩余 |
|---|---:|
| qa-affinity-ac24bc3b.json | 155 |
| qa-mixed-e7e2c4b9.json | 151 |
| qa-device-e7e2c4b9.json | 51 |
| qa-session-32404685.json | 12 |
| qa-remaining-32404685.json | 9 |
| qa-icmp-9b4784cb.json | 8 |
| qa-path-9b4784cb.json | 4 |
| qa-default-4face6d3.json | 3 |
| qa-native-bind-4face6d3.json，仅私有挂载 | 0 |

Windows 的 systemd 为 /tmp 设置 nosuid，/sys 下另有 debugfs、cgroup2。上游 GetShortTestTmpdir() 直接返回 /tmp，单独挂载 TEST_TMPDIR 后两个提权用例依旧失败，见 qa-private-4face6d3.json。最终 `--native-mounts` 在私有命名空间挂载 /tmp，提前绑定原测试目录，避免遮住 Mac 指向 /tmp 的 /opt/gvisor 符号链接。原环境的挂载和权限保持不变。Mac 的 qa-mac-native-bind 和 Windows 的 qa-native-bind-4face6d3.json 均通过 6/6。三项依赖私有挂载的用例不能算作默认 systemd 通过。该表也不代表对整个 14,606 项库存重新执行。

复验时在原桌面命令后追加以下参数。

```sh
--native-mounts --suites exec,mount,pty,fault \
  --case-filter 'ExecTest.SUIDExecGainsUID:ExecTest.SGIDExecGainsGID:MountTest.UserNamespaceSysfsMount*:BasicPtyTest.Getdents:FaultTest.InRange'
```

## glibc 原始 POSIX 用例

原快照没有复制 iconvdata 的两份 gconv 配置。只补回同源文件后，Mac 的正则测试能完成转码，但仍无法加载 de_DE.UTF-8。五个 LC_COLLATE 文件恰好都是 1,048,576 字节。原版 locfile.c 仅检查 writev 返回值是否为负，未重试短写。

Runtime 2661b9f6 将普通文件单次写入的暂存上限独立设为 8 MiB，不预分配，流和设备维持原值。更大的请求仍允许短写。新增跨越原上限的 writev 测试，核验字节数、文件尾和文件偏移。Apple 与 Linux 各 5/5。

在测试专用挂载命名空间将原快照绑定到 /work 后，用 `sh glibc-posix-retest.sh arm64` 或 `sh glibc-posix-retest.sh native` 执行 [复测脚本](../../scripts/release_qa/glibc-posix-retest.sh)。脚本保留旧回执、备份疑似截断的 locale，通过原始 make test 依赖重建并核验 ELF 哈希。

Mac 的 de_DE.UTF-8/LC_COLLATE 重新生成后为 2,586,930 字节。tst-regex、tst-fnmatch 两次均返回 PASS 和原始退出码 0，程序哈希与旧基线一致。见 target/qa-write-mac-glibc.log 和 target/qa-write-mac-check.log。合计复用 24 项和复验 2 项。

Windows 使用相同脚本和 AMD64 快照，tst-regex 与 tst-fnmatch 均为 PASS，退出码均为 0，哈希同旧基线，排序表同为 2,586,930 字节。回执 target/qa-write-win-glibc.log。两端的 glibc 2.42 精选各 26 项现均有通过证据，和 486 项独立 libc-test 分开统计。

## 健壮互斥锁

Mac 原版 libc-test 的动态和静态 pthread_robust 都超时。诊断副本定位到等待者已在 FUTEX_LOCK_PI 中阻塞时，持锁线程退出。原实现设置 OWNER_DIED 后没有交接 PI 队列。Runtime 121c05c2 复用已有解锁与取消处理，在同一次原子操作中写入下一位持有者和 OWNER_DIED。Apple 和 Linux futex 测试各 6/6，覆盖非持有者退出、交接、正常解锁。Linux 的独立 session 单测显式链接已有 AMD64 libcrypto.a，使用非特权进程执行。

Mac 原始 runtest 重跑动态与静态程序均通过，SHA-256 前缀为 6ce5a4c9 和 43049f81。此轮仍打印调低栈上限失败的警告。诊断副本不计入结果。见 target/qa-pi-robust.log。

## 栈与用户任务限额

- 上游 runtest 在 exec 前把栈软硬限额设为 102400。原来两端都报不支持，sscanf_long 自身也记录错误。f096ce1d 支持继承和调整 RLIMIT_STACK，已映射的栈保持不变，在下次 exec 按软限制映射，限制参数空间。Apple、Linux 各 13/13。两端原始动态、静态 sscanf_long 都通过，见 target/qa-stack-{mac,win}-libc.log。
- cb1f8468 在现有任务创建事务中检查 RLIMIT_NPROC，按真实 UID 计算目录中仍然存在的任务。默认保留原动态容量，不逐次扫描。保留真实 UID 0 和具有 SYS_ADMIN 或 SYS_RESOURCE 能力的豁免。验证普通用户的 fork 失败使用 UID 65534，在 exec 原始 runtest 前降权。先前以 root 运行的结果单独保留。Apple、Linux 各 6 项限额单测通过。
- Mac 的 daemon-failure 动态、静态程序都未通过。上游文件注释注明它要求 musl 特有的 daemon 失败行为，不能直接推断为内核故障。Windows 的 musl 两项在默认 1048576 描述符上限下触发上游 5 秒超时，另设子 shell 上限 1024 后均通过。见 target/qa-musl-diag.log。后者仅为诊断对照，默认超时仍保留。

## 用户态提前摘链

Windows 的 musl pthread_robust 动态和静态在首轮 PI 交接后依旧超时。诊断停在私有 PI 锁已有等待者时的线程退出。[musl 退出路径](https://raw.githubusercontent.com/ifduyue/musl/master/src/thread/pthread_create.c)可以先自行写入 OWNER_DIED 并摘掉健壮锁链表项。Runtime 4d671948 对同一地址空间的私有键和匿名键跟踪等待者的原持有者，仅检查存在过 PI 竞争的分片。唤醒前复核原队列和所有者，不把共享文件偏移作为虚拟地址。Apple、Linux 的 futex 定向测试各 7 项通过。跨地址空间共享映射的用户态提前摘链没有在这里验收。

Mac 4d671948 的原始 pthread_robust、sscanf_long、普通用户 pthread_atfork-errno-clobber 各两种链接方式通过，见 target/qa-piw-mac-libc.log。每个程序运行前均核对旧基线记录的哈希。

## 工作台

工作台先由 Firefox 打开本地 QA 页面并校验像素，在同一浏览器会话里进入工作目录。等待真实编辑器、文件监听、终端写入随机令牌、最终窗口像素和浏览器退出。保留 240 秒预算和错误阶段记录。Mac target/qa-stack-mac-code 通过六项，25.87 秒。

Windows Debian cts 各次分别遇到新建会话、导航、首个 DOM 加载的超时。target/qa-write-win-code 的服务健康检查始于第 98 秒，导航始于第 103 秒，最终 WebDriver:Navigate 超时。临时开启的显示和 GPU 配置逐字节恢复。

Windows Alpine 首次已到达工作台，文件监听通过，缺少终端回执，随后宿主连接报 10054。原 npm 目录缺少 spdlog.node，预编译 node-pty 加载成功后创建 PTY 时发生段错误。使用同一目录的源码与 Node 24.12.0 头文件离线重建两个模块，独立 PTY 回显 qa-ok 并退出 0，见 target/qa-npm-build.log。可在该测试来宾执行 `sh alpine-code-server-modules.sh` 校验，必要时指定 `--rebuild`，见[脚本](../../scripts/release_qa/alpine-code-server-modules.sh)。

## 4d671948 Dev 复验

Mac 7fc940a、Windows 3e35945 均指向 Runtime 4d671948。两个安装均为 Dev，未更新 Stable。Mac 工作台再次通过 6 项断言，耗时 25.28 秒。Windows 在与 Mac 对应的 6 个原版 libc-test 上也通过，动态与静态各 3 项。具体见 target/qa-piw-{mac,win}-libc.log 和 target/qa-piw-mac-code。原始 ELF 的哈希与各自平台旧库存逐项一致。普通用户分组是单独的权限前提，不能把历史 root 执行的 fork 结果写成已通过。

Windows 的 9 个跨发行版 musl 差异中，4 项在原条件复验通过，2 项在降权后通过。剩下两个 daemon-failure 的默认上限超时和 malloc-brk-fail-static 仍未解决。未修改 8 个 Windows 通过而原生未通过的用例。本轮未重跑完整 486 项。

Windows 的 target/qa-piw-modules.log 验证加载测试目录的两个 build/Release 原生模块，终端输出 qa-ok，退出码和信号均为 0。该最小探针独立于工作台端到端验收。

## 追加复验

Windows Dev 在 target/qa-piw-alpine-code 中第一次满足全部工作台断言，因运行中更改了 alpine-code-server-modules.sh 而被统一入口判为 invalidated。重新计算 33 个输入的 SHA-256 后确认仅此文件变化。本轮不计入通过。工作台日志也显示原 npm 目录缺失 @vscode/sqlite3 原生库，已使用自带 SQLite 源码离线构建。target/qa-npm-sqlite.log 核验加载的三个模块均指向本地 build/Release，SQLite 内存数据库查询结果为 42，PTY 正常退出。

Windows 静态 malloc-brk-fail 的独立诊断见 target/qa-vmfill.log。填充虚拟地址空间后分配仍在 0x40a000 成功。amd64 普通地址分配器把 0x10000000 当成了搜索下限，遗漏低地址静态程序旁的空隙。42ce4658 在首选区间不足时继续查找低地址空隙，跳过空指针页并保留 MAP_32BIT 窗口。AArch64 使用原来的独立搜索实现。Apple、Linux 的 mmap、brk 测试各 11/11。

## Windows Dev 18e8ec2

Runtime 42ce4658。target/qa-low-win-libc.log 记录每个原始 ELF 的 SHA-256 检查和原版 runtest 结果。pthread_robust 和 sscanf_long 的动态、静态版本以及 malloc-brk-fail-static 均在默认条件下通过，动态 malloc 对照也通过。pthread_atfork-errno-clobber 两项以 UID 65534 运行通过。daemon-failure 两项仅在子 shell 将 NOFILE 设为 1024 后通过，默认 1048576 的 5 秒超时仍保留。未改系统默认值。

target/qa-low-alpine-code 的最终汇总为 passed，耗时 137.65 秒。真实工作台、工作目录、文件监听、终端回执、原生窗口像素、干净退出均通过。运行期间输入未变。共享验收脚本提交为 5070d54d，产品保持各自实测的 Runtime 版本。

## Debian 工作台补测

Windows 18e8ec2 的 target/qa-low-win-code 在 92.89 秒进入健康检查，97.84 秒调用 WebDriver:Navigate，240 秒预算内未收到浏览器响应。运行结束核对并恢复 cts 的原始配置。该项仍超时，与 Alpine 通过记录分列。

## Docker 网络

原测试已检查默认 runc、overlay2、seccomp、离线导入、容器重启和持久化。桌面入口另用桥接容器在 8080 响应随机令牌，由 Docker 在 127.0.0.1 动态发布端口。验证容器回环和来宾读取，再用独立的 host 网络容器访问宿主回环服务，由宿主读取桥接容器的发布端口，校验令牌后回传确认。此方向使用 host 网络，不代表桥接出站 NAT 已测。检查范围不含外网。Alpine 的 BusyBox 缺少 httpd，使用同一 BusyBox 的 nc 及固定响应脚本，镜像内没有安装其他包。

Windows 42ce4658 的基线与对照如下。

- qa-dock1-windev 暴露 docker info 单次探测超时导致整个就绪检查提前终止。改用 60 秒单调时钟总预算，单次超时后仍需成功执行 docker info。
- qa-dock3-windev 到 qa-dock11-windev 依次定位到原版代理的发布路径。直接访问 172.17.0.2 返回正确令牌，独立代理也可访问。改用 57346 端口、改在首次启动测试、改为宿主先访问均未解决。代理和普通来宾看到相同路由和网络命名空间。
- 单独的最小诊断 qa-dtrace.log、qa-dcalls 显示代理 accept4 在连接事件后返回 EAGAIN，没有进入转发。诊断额外写入 10,798,795 字节调用记录，不能作为性能样本。正式验收不启用 TRAMES_TRACE。
- 原生 socket 策略路径原先固定使用入站接口 2。d680a1b8 对两端均为回环地址的流量按 lo 处理，其他流量沿用上行接口。继续执行策略检查。Apple 网络测试 230 通过，原生 Linux 231 通过，各 1 忽略。验收框架 23/23，含宿主回执缺失的反例。

### 正式复验结果

Mac adb491d 和 Windows 369159c 的 Dev 都固定在 Runtime d680a1b8。使用原版 docker-proxy、默认 daemon 参数和动态发布端口，未启用调用跟踪。两端实际分配 49152，原生命周期及四项网络断言全部通过。Mac 15.85 秒，Windows 34.84 秒，见 target/qa-loif-macdev 和 target/qa-loif-windev。测试负载提交为 9e3edf6b。

复验使用现有开发机私有的 targets 文件，按当前安装修订填写 expected_runtime。以下命令从产品仓库根运行，每次使用新输出目录。

```sh
target/release-qa-tools/bin/python scripts/run-release-gate.py --acceptance --platform macos --suite docker --targets target/qa-loif.toml --target macdev --output "target/mac-docker-$(date +%s)" --execute
target/release-qa-tools/bin/python scripts/run-release-gate.py --acceptance --platform windows --suite docker --targets target/qa-loif.toml --target windev --output "target/win-docker-$(date +%s)" --execute
```
