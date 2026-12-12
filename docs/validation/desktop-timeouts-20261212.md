# 桌面端三项超时复验

2026-12-12 至 13 日。接续[桌面回归测试](desktop-regression-fixes-20261212.md)和[共享写入发布验证](hardware-write-publication-20261212.md)。使用现有 Mac Dev 和 Windows Dev，全部核心、自动内存。各项维持原期限。未更新 Stable，未重跑移动端或完整发布矩阵。

## Mac Debian 的 PI futex

gVisor PIConcurrency 的 100 个线程分别在锁内睡眠 5 ms，重复 10 次。仅串行睡眠的下界就有 5 秒。前一轮两个变体都曾超过 30 秒。这次在原版 Mac Dev 上用原 20 秒预算重跑，/0 和 /1 分别用了 18.795、19.260 秒。耗时有明显波动。

用同一份已安装的 Mac Dev 可执行文件和 Debian 数据，只改变 launchd 作业的 ProcessType。每组 400 次加锁，去掉第一次，分开记录解锁到下一次取得锁的间隔、检查 TID 的耗时和 5 ms nanosleep 的实际耗时。单线程用例也出现相近延迟。单位为毫秒。

| 作业类型 | 单线程睡眠均值 | 100 线程睡眠均值 | 100 线程睡眠 P95 | 100 线程交接均值 |
|---|---:|---:|---:|---:|
| 原版 Standard | 19.981 | 17.985 | 24.998 | 0.090 |
| 只改 Interactive | 7.118 | 6.805 | 7.571 | 0.064 |
| Mac Dev 重建后 | 6.171 | 6.034 | 6.311 | 0.069 |
| Linux x86_64 原生参考 | 5.186 | 5.219 | 5.452 | 0.082 |

Mac 的常驻环境服务通过 Unix socket 服务终端和图形窗口。现将该 launchd 作业声明为 Interactive。调整影响该环境的所有工作，可能增加后台唤醒，未测耗电。没有修改 PI 排队、来宾时钟或所有平台的定时器精度。复现探针见 [benchmark-pi-sleep.sh](../../scripts/benchmark-pi-sleep.sh)，在有 cc 的 Linux 来宾内运行。原始记录为 target/resid-{sleep,interactive,sleep-linux}.log。

Mac Dev 搭配 Runtime 35e9ddfc 的启动服务单元测试 2/2。原版 gVisor PIConcurrency/0、/1 和 PIWaiters/0 连续两轮均为 3/3。并发用例第一轮分别用时 6.170、6.103 秒，第二轮 6.183、6.099 秒。见 target/resid-pi1b、target/resid-pi2 和 target/resid-sleep-final.log。

## Windows Alpine 的 daemon-failure

原版 musl 测试先反复 dup 到 EMFILE，再验证 daemon 的错误行为。旧版把系统默认上限 1,048,576 同时用作进程软限额，动态和静态程序都超过了原版 runtest 的 5 秒。原始日志在 target/resid-daemon0b.log。

Runtime 35e9ddfc 将新环境启动时的 RLIMIT_NOFILE 软限额设为 1,024，保留初始硬限额和 nr_open 为 1,048,576。此变更影响所有平台。应用可以无特权提高软限额至硬限额。继承和后续设置沿用来宾原有行为。内核测试覆盖初始拒绝、提额后分配和 fork 继承。原有 1,024 个 epoll 监听边界测试单独给测试进程 2,048 个描述符，以免构造监听之前先遇到 EMFILE。

| 平台 | trames-kernel | trames-linux | trames-session | trames-vfs | 默认忽略 |
|---|---:|---:|---:|---:|---:|
| Apple arm64 | 238 | 609 | 36 | 1,291 | 3 |
| Linux x86_64 | 221 | 633 | 37 | 1,291 | 5 |

Linux 测试以 nobody 身份运行。另通过 Linux arm64 musl 的 trames-kvm 编译检查。日志在 target/resid-apple.log、target/resid-vfs2.log、target/resid-linux/、target/resid-arm-linux.log。

在已安装的 Windows Dev 上重新校验两份原始 ELF 的 SHA-256，未设置 ulimit。来宾报告 1024 / 1048576，原版 runtest 两项均退出 0。见 target/resid-daemon1.log。此结论只适用于 Alpine musl。

## Windows Debian cts 的 code-server

复用原有 cts，启用显示和 Vulkan，测试结束后在环境停止且配置摘要未变的条件下，逐字节恢复 env.toml 和 effective.toml。Firefox ESR 153.9.0，code-server 4.141.0。以下阶段时间从浏览器启动开始累计，单位为秒。工作台等待指开始检查 Monaco 的时刻。

| 诊断 | 本地页就绪 | 控制会话就绪 | 发起导航 | 工作台等待 | 开始等终端 |
|---|---:|---:|---:|---:|---:|
| 原版 36ed0795 | 22.269 | 61.177 | 70.080 | 177.933 | 230.951 |
| 仅在测试子进程设置 NOFILE 软硬限额 | 22.985 | 70.326 | 75.321 | 160.151 | 227.153 |

systemd 已将自己的软硬限额提高至 2,147,483,640，启动命令继承该设置。子进程单独改成 1,024 和 1,048,576 后，两轮都在等待终端时耗尽 240 秒预算。没有据此更改 systemd 下的限额继承。见 target/resid0-win-debian、target/resid-ctsdiag.log、target/resid-nofile-probe。

### 挂载表路径查找

35e9ddfc 仍等终端超时。工作台加载期间单独采集 10 秒 Windows ETW。Trames 进程有 14,574 个 CPU 样本，7 个无调用栈，ETW 未报告丢事件。最常见的 120 条调用栈中有 5,532 个样本包含 table_text → root_path_view → Node::path_in，占全部样本至少 37.96%。另有 1,441 个样本含 arm_hardware_write。CPU 采样比例不能当作可节省的墙钟时间。见 target/fx-etw-resid.json。

启动时投影的 /dev/pts 和 /proc、/sys 都借用磁盘文件系统的资源。它们的合成根节点没有磁盘路径。原有代码仅为 proc 和 sysfs 跳过反查，每次生成挂载表都会遍历整个磁盘路径索引寻找 /dev/pts。现在通过投影本身识别这类节点，直接使用挂载时保留的键。独立 devpts 实例、cgroup 和普通可移动的磁盘目录仍使用自己的索引。没有缓存整张挂载表，也没有修改挂载事件或重命名语义。

回归测试 reporting_pseudo_mount_roots_never_searches_the_backing_tree 同时检查两个文件中的三个挂载点。原版共触发 7 次全树搜索，修改后为 0。见 target/resid-path-old.log 和 target/resid-path0.log。

Apple arm64 和原生 Linux x86_64 各通过 1,292 个 VFS 单元测试，各有 2 个默认忽略。见 target/resid-path-apple.log、target/resid-path-linux/vfs.log。最终 Runtime 为 8cda2f9a。

在停止其他工作负载的 Windows Dev cts 上，以同一条宿主 exec 命令启动来宾 Python 3。每次重新打开并读完整个文件。每组 10 次，取 5 组平均耗时的中位数，单位为毫秒。status 用于对照一般 proc 文件开销。

```python
from pathlib import Path
from statistics import median
from time import monotonic

for name in ("status", "mountinfo", "mounts"):
    path = Path("/proc/self") / name
    data = path.read_bytes()
    if name != "status":
        assert b" /dev/pts " in data and b" /proc " in data
    samples = []
    for _ in range(5):
        start = monotonic()
        for _ in range(10):
            path.read_bytes()
        samples.append(round((monotonic() - start) * 100, 3))
    print(name, len(data), samples, median(samples))
```

| 文件 | 修复前 35e9ddfc | 修复后 8cda2f9a | 两次字节数 |
|---|---:|---:|---:|
| status | 0.334 | 0.290 | 679 |
| mountinfo | 108.092 | 0.377 | 915 |
| mounts | 82.979 | 0.328 | 737 |

见 target/resid-mount-{old,new}.log。两组都未开启 ETW。该探针覆盖 open、read 和 close，不能把单个文件的倍率直接换算成整个应用的加速比。测试没有安装额外的 Debian 图形库，也没有改变 Firefox、自动化步骤或超时。

### 最终版复验

- Mac Dev 94cf039。PIConcurrency/0、/1 分别为 6.264 和 6.181 秒，PIWaiters/0 通过。Debian code-server 19.238 秒，窗口、目录、监听、终端、退出及原生像素六项断言通过。见 target/resid-pi3、target/resid2-mac-code。
- Mac Dev 默认挂载的 chroot、mount、proc 和 cgroup2 子集 12/12。按 Linux 参考使用私有挂载的 sysfs 和 devpts 子集 3/3。见 target/resid-mac-gv0 和 target/resid-mac-gv1。两组分别在已有 gvisor-desktop.py 命令末尾追加以下参数。

```sh
--suites chroot,mount,proc,cgroup2 \
  --case-filter '*MountInfo*:*Mountinfo*:*ProcMounts*:*ProcSelfMounts*'
--native-mounts --suites mount,pty \
  --case-filter 'MountTest.UserNamespaceSysfsMount*:BasicPtyTest.Getdents'
```

- Windows Dev 的两项 daemon-failure 原条件再次通过。默认挂载 12/12，私有挂载 3/3。首次向旧常规脚本传递 --native-mounts 时，参数解析被拒绝，未执行测试。改用已有支持该参数的脚本跑完 3 项。见 target/resid-daemon2.log、target/resid-win-gv0.log、target/resid-win-gv1-mounts.log。

### 区分生产修复和验收脚本

Windows Dev 8cda2f9a 关闭 ETW 后，用改动前的工作台脚本复验。页面就绪 16.150 秒，控制会话就绪 51.498 秒。第 202.904 秒已确认工作台目录、文件监听和集成终端的命令回执。工作台截图未找到色块，第 224.504 秒请求正常关闭 Firefox，最终仍报超时。旧脚本将第一张本地页的 PNG 留在结果中，虽有 native_pixels=true，也不能算工作台截图成功。见 target/resid2-win-debian。

当时先终止了服务端，随后 Firefox 的卸载日志出现文件写入失败和脚本超时。调整共用验收流程如下。

- 仍从浏览器启动计 240 秒，服务端与浏览器同时启动。初始页面校验 DOM 和 Canvas，并等待宿主截图回执。回执后，页面通过回环地址跳转到受测工作区，同时建立自动化会话。检查实际页面来源和临时工作区路径，再验证 Monaco、文件监听、终端快捷键和来宾文件回执。
- 工作台像素标记放在视口中央，保留原尺寸、三种颜色和像素阈值。每次截取新窗口帧前清空上一帧，失败时保留本次候选帧。任何原生截图错误都不能通过像素断言。旧版第二张截图未保留，无法确定是边缘被遮挡还是未及时呈现。
- 服务端保留到浏览器正常退出。旧的 30 秒浏览器退出限制和 15 秒服务停止限制均受总预算约束。退出顺序、重叠启动和截图位置同时变化，不能把后续耗时差分解为各项独立收益。
- 框架测试 40/40，含首帧成功、第二次截图异常的回归。Mac Dev 独立 Firefox 通过，工作台 16.609 秒，浏览器和服务端均退出 0。见 target/resid-harness.log、target/resid2-mac-qa。
- Windows Dev 5573ec6。Debian cts 工作台用时 215.979 秒，所有六项断言通过，Firefox 和 code-server 均退出 0。本地页 16.398 秒就绪，22.898 秒收到首屏回执，工作台加载与自动化握手重叠，直到 165.919 秒才建立控制会话。191.543 秒已核验终端回执，194.465 秒请求退出，215.194 秒浏览器退出。见 target/resid3-win-debian。距离上限约 24 秒，单次通过不能保证尾延迟稳定，Windows 与 Mac 的耗时差距仍大。
- Windows 原始配置已恢复，alpine-native、cts 均停止。两端已安装二进制的 Runtime 版本为 8cda2f9a。统一入口使用 1bddf680 的共享 QA 脚本，和 8cda2f9a 的差异仅在 tests/acceptance/release 下。测试未修改任何来宾图形库。早期看到的 Windows 安装包只有 musl 的 EGL/Zink 配对库，不能据此确定 Debian 的渲染路径或归因全部剩余耗时。

证据核验使用最终 summary.json 中的 evidence_sha256 检查压缩包，再用 evidence.json 检查压缩包内每个成员。Mac 14 个、Windows 10 个全部一致。打包后目录里的 summary.json 会追加压缩包摘要，应以包内的 summary.json 对照成员清单。
