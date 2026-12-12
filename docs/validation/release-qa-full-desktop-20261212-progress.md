# Windows / Mac 全矩阵验收进行记录

最新定向复验见[桌面验收问题复验](desktop-regression-fixes-20261212.md)。下文保留各阶段原始状态。

所有者要求在 P0 之外执行全部 Windows/Mac 矩阵；Android/iPad 真机仍暂停。本文件不是完整发版通过报告。仅使用现有 Dev 安装与数据；Stable 未升级，未创建第三套 registry 或部署。

## 第一批问题复验

旧 Mac Dev 使用 a9f6bafb，Windows Dev 使用 d67ea637。两者都拒绝了由真实 Stable CLI 创建、再注入废弃字段的 effective.toml，报错位置为 resources.retired_scheduler_hint。两个安装包均未包含 eed1ec7d 的配置解析修复。

两端 Dev 已对齐 Runtime 279af143，Mac 产品提交 b037c02，Windows 产品提交 c035528。仅复验以下项目，后文其他结果仍是旧版本基线。

| 验收 | Mac | Windows |
|---|---|---|
| CLI | 12/12 | 12/12 |
| Stable 数据升级 | 通过 | 通过 |
| 原 Dev 目录身份和配置恢复、Stable 配置未变 | 通过 | 通过 |

升级覆盖原生 GUI 加载、启动和 CLI 精确回显。未测试安装包覆盖升级。Mac 首次预检未能关闭旧管理器，正常退出后仅重跑升级。原始结果目录为 target/qa-pin-mac-upgrade、target/qa-pin-mac-upgrade2 和 target/qa-pin-win-upgrade。两端 adapter.json 都记录了实际 Runtime 版本。

Wayland CTS 新构建在 642/1488 时因内存限流停滞，已停止并保留中间产物。此前双显卡数据仅适用于无 Wayland WSI 的测试集。

## 已执行结果（更新前基线）

| 项目 | Mac | Windows |
|---|---|---|
| P0 CLI 12 项、Firefox 本地页面、配置模型 | 14/14（前轮结果复用） | 14/14（前轮结果复用） |
| 原始 SHM、foot、GTK demo：原生帧与关闭 | 3/3 | 3/3 |
| 原始 vkcube 60 帧、非软件设备 | 失败：guest 未安装 ICD | 通过 |
| 固定 Cargo workspace：8 crate、128 测试 | 通过 | 通过 |
| SQLite 8 进程 WAL、完整性及重开 | 通过 | 通过（数据库负载前半段） |
| PostgreSQL 8 并发事务、共享行更新、200 次提交、重启持久化 | 通过，数据库合计 150.24 秒 | 停滞；本轮 QA 于 302.85 秒被取消，进程退出 -15 |
| Docker 原始 BusyBox、默认 runc/overlay2/seccomp、daemon 重启持久化 | 通过；容器网络 oracle 尚需补齐 | 同左 |
| Node HTTP/WebSocket，guest 与宿主双侧 | 通过 | 通过 |
| code-server 4.141.0：目录、文件监听、UI 终端、截图、关闭 | 通过 | 原版包+Firefox ESR 已实际运行；WebDriver:NewSession 30 秒超时，原生截图也未找到目标标题；配置已恢复 |
| 5 次真实 start / 命令 / stop，配置不变 | 通过 | 通过 |
| 原生键盘逐键输入、900×600 拉伸、200% 首帧与关闭 | 通过 | 通过 |
| 空真实 Dev 数据路径：GUI 创建 Alpine、GUI 启动、CLI 首命令、原数据恢复 | 通过；系统 Terminal 键入受工具策略限制 | 通过；原生 Windows Terminal 文本输入与 guest sentinel 通过 |
| 原生剪贴板：中英文、多行、双向、保留原格式 | 通过 | 阻塞：当前 guest 未注入 trames 控制命令 |
| 外网 DNS + 正常证书验证的 HTTPS | 通过 | 通过 |
| 100 次延迟写端的普通阻塞管道 | 通过 | 通过 |
| sysbench CPU/内存、fio 固定字节、iperf3 loopback | CPU/内存/fio 有数值；一次 iperf3 Broken pipe，窄复现 3/3 通过 | CPU/内存有数值；fio --version 即 SIGABRT；iperf3 窄复现 3/3 通过 |
| 原始 Wayland 1.23.1 测试 | 26/26 | 26/26 |
| glibc 2.42 原始精选 26 项 | 同 ISA 原始 26 项：24 PASS / 2 FAIL | 同一原生 AMD64 产物 26 项：25 PASS / 1 FAIL |

PostgreSQL 的 Windows 结果是本轮主动有界取消，不能写成原始程序自然返回失败或完整 1800 秒超时。诊断中只读活动/锁查询在 8 秒期限内也未完成。并未确认其根因。先前 commentary 的“十分钟”是错误估计，以实际 302.85 秒回执为准。后续适配为单个 psql 子进程加 30 秒期限、连接加 10 秒期限，不放宽事务和持久化断言。

## 标准套件

完整原始 gVisor：

- Windows：14,606/14,606 complete；13,907 passed / 128 failed / 527 skipped / 39 no_result / 1 timeout / 4 not_applicable_guest_abi。
- Mac：14,543/14,543 complete；13,984 passed / 13 failed / 543 skipped / 1 no_result / 2 timeout。ARM64 全部 259 个静态 ELF 与库存审计完成，零输入完整性错误。
- Linux 原生 AMD64：相同 Windows ELF 的 14,606 项完整参考完成：13,810 passed / 751 skipped / 39 failed / 2 no_result / 4 timeout。按 `(suite, case)` 精确匹配，161 项 native-pass/Windows-nonpass 为排查候选，280 项 Windows-pass/native-nonpass 保留通过，另有 7 项双方未通过且尚未归类。capability/fixture 差异仍需逐项核实，不能将候选全部叫作产品 bug。

Mac 历史 ARM64 ELF 已清理，因此从固定原始源码重建。GCC 首轮与串行重试有 8 个内部 SIGSEGV；改用独立 Clang 工具链完成。仅修复构建脚本的 Clang freestanding 参数适配与 ARM64 零用例组库存处理，未改测试源码或断言。早期缺 ip 工具、PTY 参数映射、XML 导出失败等错误轮都保留，不计入有效完整轮。

原始 libc-test 固定提交 `63e36e934e8f2bedf645303a90b64098e2af6c8f`，按原始 runtest 实际退出码收集，顺序执行动态/静态变体：

- Windows musl：486 项 = 457 passed / 27 failed / 2 build_failed。
- Mac glibc：486 项 = 415 passed / 65 failed / 6 build_failed。
- Linux 原生 musl：486 项 = 458 passed / 24 failed / 4 build_failed。
- Windows 有 9 个 native-pass/Windows-nonpass，8 个 Windows-pass/native-nonpass。后者不改。不同发行版 musl 构建不是相同 libc 二进制 cohort，不能仅比较总数。
- 上游 make 会吞失败退出码，非空 .err 也可能只是 setrlimit 提示；先前按空日志分类的错误收集轮已弃用。

原始 LTP 固定 `d2550ffbbcfe163212cd7e9c132db65ae0fa06ed`，10 个 syscall 二进制：两端均为 7 passed / 1 failed / 2 broken。
原先“7 passed / 3 failed”把 TBROK 也当作断言失败，已按上游 `include/tst_res_flags.h` 的原始退出位更正。
初轮错误地把 supervisor 放在 PID 1，导致 10 项全错；正确 fixture 为 namespace shell PID 1、LTP PID 2。
正确回执为 `target/release-qa-full-{macos,windows}-ltp-pid2-results.json`，旧 `ltp-original-results.json` 不能当最终结果。
Linux 原生采用相同 10 个 Windows ELF 和 musl loader，逐项 SHA-256 一致，在映射 UID/私有根/PID/net namespace 与内存限额下执行：1 passed / 7 warning / 2 broken。
7 个 warning 来自 user namespace 无法调整宿主 OOM 分数，实际功能断言通过；保留 TWARN，不改成纯 PASS。
fsync01/rename01 为测试设备准备失败的 TBROK，不能称为 fsync/rename 断言失败。
mprotect01 在原生正确返回 EACCES、Trames 却成功，是明确语义差异。原始源码、断言、退出码和日志未改。

原始 Wayland 1.23.1：Debian 官方 orig 归档 SHA-256 `158ec49af498f2558c7fbf7e8b070d010d4e270cc6076003a18a6c813f87e244`，与官方 .dsc 一致。Mac 与 Windows 各 26 项原始 Meson 测试全部 OK；Windows 原始 Meson JSON 也已导出（初轮缺依赖的 JSON 不作为最终结果）；其自带测试合成器的协议/库检查不能替代 Trames 原生合成器呈现，后者由 SHM/GTK/foot 独立覆盖。

原始 glibc 2.42 固定 `d2097651cc57834dbfcaa102ddfacae0d86cfb66`，只在 QA 私有目录构建、不覆盖系统 libc。Mac configure 的 `gcc -O3 -S ... -o - | grep ...` 探测中，grep 实际报 EAGAIN，导致 symbol redirection 探测失败。未预填 configure 结果绕过，也未声称 26 项已执行。普通延迟写端管道另测通过，触发条件仍需定位。后续在 Linux 映射用户/私有根隔离构建了 native 与 ARM64 同 ISA 产物，native 精选 26 项是 25 PASS / 1 FAIL（posix/tst-regex），不是全部依赖回执 37 项的分母。ARM64 仅交叉编译，未在 AMD64 执行。导出快照剔除所有旧 `.test-result` 与对应 `.out`。Mac 解包首次碰到 inode 用尽，保留 7 GiB 空间不代表有 inode；仅清理本轮重复 glibc configure 源码后继续。原始 Makefile 的 TEST_CC/绝对 AR 保留了构建主机路径，第一轮因此构建受阻；只改用匹配 ISA 的 TEST_CC/TEST_CXX/AR 绑定，不改原测试断言。

Vulkan CTS 原始固定 1,601 项已在两块 GPU 完成，含 API 生命周期、29 项基础 synchronization、info、descriptor indexing、multiview；WSI 仍未完成。
原始 binary SHA-256 `5c1b468821a69dbb172043189553aaf7f77e2618e331a5e9e3ffdb50a1242f9c`，资产 `/opt/cts/data`，只使用现有 Dev cts。
该 binary 是 headless 构建，不能证明 Wayland WSI；带 Wayland 的同源码构建另在隔离 Linux 环境进行。

Linux 参考采取私有根、只读输入、可写结果目录与 user/mount/PID/net/UTS/IPC namespace；guest uid 0 映射 host uid 1000000。自动审批曾拒绝不隔离的 root 原生测试，已改为上述方案并通过预检、完成 libc-test 参考。

## Geekbench 6.7.1

所有核心、memory auto、不采集 profiling/ETW，宿主与 guest 串行执行，不与其他同机重负载交叠。不同 OS 的 vendor binary 不宣称字节相同；Mac Linux 是 6.7.1 Preview。

| 宿主 | 原生单核 / 多核 | Trames 单核 / 多核 | 比例 |
|---|---:|---:|---:|
| Windows i7-12700K，20 线程 | 2256 / 12106 | 1887 / 9083 | 83.6% / 75.0% |
| Mac，12 核 | 4120 / 18780 | 4020 / 15988 | 97.6% / 85.1% |

官方结果：[Windows native](https://browser.geekbench.com/v6/cpu/19587901)、[Windows Trames](https://browser.geekbench.com/v6/cpu/19587915)、[Mac native](https://browser.geekbench.com/v6/cpu/19587927)、[Mac Trames](https://browser.geekbench.com/v6/cpu/19587937)。均已逐页读取确认。claim URL 保持私有并从日志输出移除。

Mac 微基准是新固定工作基线：sysbench CPU 10,000 events，全核心；内存每线程 128 MiB；fio 32 MiB I/O、64 MiB 文件、同步引擎、fsync；iperf3 guest loopback 4 streams。没有历史同 cohort 基线，不能据此宣称没有性能回退。首轮内存按 2 GiB/线程均分后被原工具截为 2040 MiB，属于 fixture 计数错误，已修正并仅重跑该微基准。

## 适配器与证据

共享 Runtime QA 定义提交 `c3adc2f4`；这只是已验证阶段的主线提交，不是全矩阵通过或产品更新。原生桌面适配负责截图/关闭/剪贴板/生命周期；共享 guest 负责应用工作负载，最终报告独立核验像素和字节。

- 19 项框架回归通过（含首启恢复、回执排序、LTP 原始退出位）；真实产品结果与合成测试分开。
- Mac 支持 `running / busy`，已有运行 guest 不会被误认作自己启动并停止。
- Windows SSH worker 使用临时文件 SCP，避免超过 Windows 命令行长度；只清理本轮创建的临时目录。
- SHM/GTK 使用精确标题且启动前要求没有同名窗口，避免关闭用户窗口。原始 GTK 本轮 title 为 `Application Class`。
- 原生截图有界等待首帧。Firefox/foot/code-server 保持严格 sRGB 三色；原始 SHM/GTK 检查 client interior 方差并拒绝全白/全黑/纯色。
- 剪贴板测试保留原可读取格式，外部用户改动发生时不覆盖其新内容。
- 原始应用依赖在线安装在 Windows 多次触发 resident 退出；改为宿主下载官方 APT 清单、逐包校验的离线 fixture。SHA-only 安全更新包需按 APT SHA-256 补齐，不能只解析 MD5 字段。

主要证据目录（ignored build artifacts，报告包含 SHA-256 与原始日志）：

- `target/release-qa-full-{macos,windows}-apps-graphics-cycles-20261212/`
- `target/release-qa-full-macos-code-server-visible-modal-20261212/`
- `target/release-qa-full-macos-interop-micro-20261212/`
- `target/release-qa-full-macos-micro-fixed-20261212/`
- `target/release-qa-full-windows-interop-20261212/`
- `target/release-qa-full-macos-gvisor-mapped-20261212/`
- `target/release-qa-full-windows-gvisor-original-results.json`
- `target/release-qa-full-{macos,windows}-libc-original-results.json`
- `target/release-qa-full-macos-wayland-glibc-original-results.json`
- `target/release-qa-full-macos-geekbench-20261212/`

## 尚未完成

以下仍须继续，不以缺适配器的 blocked 行冒充全量执行：

- Wayland WSI 新 CTS 构建/执行；Mac Vulkan ICD/CTS。Windows code-server/fio 与 glibc 个别失败留待诊断，不能因已执行而称为通过。
- 逐项排查完整 gVisor 原生对照的 Windows 差异；LTP 原始回执与原生比较已归档，mprotect 语义差异保留。
- Docker 容器访问 guest/host 及宿主访问容器发布端口。
- 上一稳定版数据升级已复验，配置错误恢复 UI、包安装器仍待做。Windows 原生 Terminal 首命令已通过，Mac 受工具策略限制。
- 150% HiDPI、托盘、宿主切网/唤醒恢复待测。200%/拉伸/逐键输入、离线启动、宿主浏览器与短窗口内存回落已测；Mac 文件挂载/音频已过，Windows 对应功能缺失。
- 将外部长时标准套件结果接入统一按需入口，保留准确库存、输入身份、子项结果与现场。
- IME 与音频听感保留人工 checklist，不自动判通过。

## 本轮 GUI 首启发现与修复

Windows 统一图标按钮没有 UI Automation Name，是实际可访问性问题。已在 `project-trames/trames-windows` 主线提交并推送 `9284c3e`，原生 Release x64 构建零警告/错误，真实 UIA 已找到新建/启动按钮并完成 GUI 创建/启动与 CLI nonce。只覆盖 Dev GUI DLL；CLI SHA-256 保持 `b9f6d8d42601ceeb736f3ffb818766f8e5153af3a0b9819e4d46f32fd27bc714`，GUI DLL 为 `c1a2cd94e37506a8edc2291d92a4e4ea73eb133b87116d12d7f8272eb7bb6d82`。后续 worker 记录并核验 GUI DLL 哈希，避免只记录 apphost EXE。

计划任务直接作为父进程时，resident 的 CREATE_BREAKAWAY_FROM_JOB 被作业限制拒绝；改由 Explorer 启动 GUI，匹配正常桌面入口后通过，不改后端进程标志。失败截图/控件树保留。两端实际 Dev 数据目录均在 finally 中恢复并检查原配置哈希与 inode；仅归档并删除本轮带所有权标记的生成数据。

新增证据：`target/release-qa-full-windows-first-launch-explorer-20261212/`、`target/release-qa-full-macos-first-launch-gui-cli-20261212/`、`target/release-qa-full-native-windows-gvisor-diff.json`、`target/release-qa-full-native-glibc-selected-results.json`。Windows 最终首启总行已通过：新增原生 Windows Terminal 全新窗口，验证前台焦点后经 Windows Unicode 文本输入执行命令并检查 guest sentinel，再关闭本轮窗口。原始 raw scancode 尝试被宿主当前中文 IME 改写，失败截图保留，未通过切换用户输入法掩盖；IME 组合输入仍属人工项目。Mac 是电脑控制工具明确拒绝系统 Terminal 自动化，未用其他通道绕过。最终证据 `target/release-qa-full-windows-first-launch-terminal-text-20261212/`。

## glibc、微基准与原始套件汇总接入

原始 glibc 精选 26 项现已实际完成：Windows 25 PASS / 1 FAIL，与同一 AMD64 ELF 的 Linux 原生参考一致；Mac 24 PASS / 2 FAIL。共同 `posix/tst-regex` 报转换描述符 Invalid argument；Mac 另有 `tst-fnmatch` 1147 断言中 98 失败。尚未区分 locale/gconv fixture 与 Runtime，不能据总数归因。无原始断言修改、无系统 libc 替换。

CPU sysbench 固定 10,000 events：Windows 20 线程 10088.67 events/s，Mac 12 线程 12470.40 events/s；内存固定每线程 128 MiB：Windows 2560 MiB / 63370.72 MiB/s，Mac 1536 MiB / 121914.84 MiB/s。Windows 原版 fio `--version` 和同一固定负载均 exit -6（SIGABRT），尚未进入测量；Mac fio 32 MiB 固定 I/O 成功。Mac 综合微基准有一次 iperf3 控制连接 Broken pipe；随后原参数单独复现 3 次均通过，未声称已修复。Windows iperf3 同参数 3 次均通过。

微基准现在保留 CPU/内存完整 stdout、每阶段 argv/退出码/用时，并在失败时保留 iperf3 双侧日志。首次缺服务端日志的失败轮仍保留，不覆盖为成功。

标准套件 driver 支持显式原始 harness argv 和密封证据复用；要求匹配 installed CLI SHA-256、库存与回执哈希、非空且不重复的精确 case key、已知状态和固定源码 revision；不会把命令退出零或汇总标签当作通过。Mac 五套结果已通过统一入口汇总：gVisor/LTP/libc/glibc 保持失败，Wayland 26/26 通过。执行来源明确写为 immutable evidence reuse，不冒充新测试执行。证据 `target/release-qa-full-macos-original-suites-integrated-20261212/`。

Windows code-server 实际在现有 Dev cts 中启用 GPU/显示运行。code-server health 通过，Firefox Marionette 已监听，但原始 WebDriver:NewSession 30 秒超时，工作台未验收。诊断截图找不到带 QA nonce 的窗口标题也失败，先前收集器把该错误盖过原始错误；已改为分别保留。原 `env.toml`/`effective.toml` 已逐字节恢复。

## 宿主体验与完整 CTS 选择的后续结果

两端离线启动通过：仅临时设置本轮 guest 的 `network.mode=none`，已有镜像仍能 start 并执行精确 nonce；AF_INET 创建正确返回 EACCES。
初轮 fixture 只接受 connect 阶段失败，现接受明确的创建阶段拒绝。宿主网卡未改，原冷配置/授权均恢复。

Mac 原生 ALSA default playback 打开、配置双声道 S16_LE/48 kHz、写入并 drain 4,800 帧静音、关闭通过；不代表听感或输入设备验收。
Mac 真实共享目录的双向字节、只读拒绝及宿主无新文件均通过，原 config/grants 恢复。
Windows 实测返回 `unsupported manager field: mounts`，guest 也没有原生音频 `/etc/asound.conf`；保留为功能缺口。

Mac 原生宿主 Firefox、Windows 原生 Edge 均通过 guest HTTP 的精确 DOM nonce 与干净退出，并保留双侧 HTTP/WebSocket 回执。
使用独立临时浏览器 profile；这是 headless 的真实宿主浏览器网络/DOM 验收，不是可见窗口像素验收。
依赖 cold config 的项目在工作负载后执行，收集器现按矩阵排序回执，同时继续拒绝丢失/重复/未知 ID。

CTS：NVIDIA RTX 4070 SUPER 1,400 Pass / 201 NotSupported；Intel UHD 770 1,125 Pass / 462 NotSupported / 14 Fail。
失败名称与既有 14 项完全相同。同源码 Win32/MSVC CTS 本轮定向复验这 14 项加 device 身份：Intel 14 Fail + 1 Pass，NVIDIA 15 Pass。
原生 EXE SHA-256 为 `110cdc022110487ab6c2b7f06548bda60e817c8a0f4bc77cb5aa214076756043`；QPA 确认 vendor 0x8086/0x10de。
本轮全选择关闭了图像日志，不把历史 ErrorMask 逐字节一致声称为本轮新取证。

新 `cts-desktop.py` 核验 CLI/ELF/选择身份，使用现有 Dev guest，按原始 QPA 收集并有界执行，最后停止自己启动的 resident。
启用配置由带 revision/hash 检查的外层回执逐字节恢复，没有 registry 克隆。
Wayland CTS 隔离构建使用只读 `/usr`、私有根、映射 host UID 1000000、无网络与内存限额，保护共享构建宿主；测试仍全部核心。

内存验收采用只读原生 API、1 Hz、关闭后观察 20 秒，没有内存修剪/清缓存。
Mac RSS 基线 365 MiB，峰值约 2,636 MiB，关闭后约 2,430 MiB；采样线程累计 CPU 3.1 ms。
Windows 基线约 171 MiB，峰值约 1,853 MiB，关闭后约 1,340 MiB；线程 CPU 计数未到可见刻度，不代表零开销。
该用例只确认至少 16 MiB 的实际增长和回落，属于首轮短窗口测量；残留仍明显高于基线，不能据此宣称完全回收或没有长期泄漏。

新增证据：

- `target/release-qa-full-{macos,windows}-host-files-audio-collected-20261212/`
- `target/release-qa-full-desktop-offline-permission-20261212/`
- `target/release-qa-full-desktop-host-browser-20261212/`
- `target/release-qa-full-desktop-firefox-memory-20261212/`
- `target/release-qa-full-windows-cts-original-{NVIDIA,Intel}-results.json`
- `target/release-qa-full-windows-native-cts-current-14-results.json`
- `target/release-qa-full-native-ltp-exact-original-results.json`
