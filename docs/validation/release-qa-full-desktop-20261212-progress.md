# Windows / Mac 全矩阵验收进行记录

所有者要求在 P0 之外执行全部 Windows/Mac 矩阵；Android/iPad 真机仍暂停。本文件不是完整发版通过报告。仅使用现有 Dev 安装与数据；Stable 未升级，未创建第三套 registry 或部署。

## 已执行结果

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
| code-server 4.141.0：目录、文件监听、UI 终端、截图、关闭 | 通过 | 依赖准备中；Alpine Node 24 npm 安装及 Debian 下载发生 resident 退出 |
| 5 次真实 start / 命令 / stop，配置不变 | 通过 | 通过 |
| 原生剪贴板：中英文、多行、双向、保留原格式 | 通过 | 阻塞：当前 guest 未注入 trames 控制命令 |
| 外网 DNS + 正常证书验证的 HTTPS | 通过 | 通过 |
| 100 次延迟写端的普通阻塞管道 | 通过 | 通过 |
| sysbench CPU/内存、fio 固定字节、iperf3 loopback | 通过，首轮基线 | 等待依赖 |
| 原始 Wayland 1.23.1 测试 | 26/26 | 等待依赖 |
| glibc 2.42 原始精选 26 项 | configure 受阻，尚未执行 26 项 | 等待依赖 |

PostgreSQL 的 Windows 结果是本轮主动有界取消，不能写成原始程序自然返回失败或完整 1800 秒超时。诊断中只读活动/锁查询在 8 秒期限内也未完成。并未确认其根因。先前 commentary 的“十分钟”是错误估计，以实际 302.85 秒回执为准。后续适配为单个 psql 子进程加 30 秒期限、连接加 10 秒期限，不放宽事务和持久化断言。

## 标准套件

完整原始 gVisor：

- Windows：14,606/14,606 complete；13,907 passed / 128 failed / 527 skipped / 39 no_result / 1 timeout / 4 not_applicable_guest_abi。
- Mac：14,543/14,543 complete；13,984 passed / 13 failed / 543 skipped / 1 no_result / 2 timeout。ARM64 全部 259 个静态 ELF 与库存审计完成，零输入完整性错误。
- Linux 原生 AMD64：相同 Windows ELF 的完整参考仍在执行，尚不根据局部数据归因。原生失败而 Trames 通过的项目保留通过，不修改断言。

Mac 历史 ARM64 ELF 已清理，因此从固定原始源码重建。GCC 首轮与串行重试有 8 个内部 SIGSEGV；改用独立 Clang 工具链完成。仅修复构建脚本的 Clang freestanding 参数适配与 ARM64 零用例组库存处理，未改测试源码或断言。早期缺 ip 工具、PTY 参数映射、XML 导出失败等错误轮都保留，不计入有效完整轮。

原始 libc-test 固定提交 `63e36e934e8f2bedf645303a90b64098e2af6c8f`，按原始 runtest 实际退出码收集，顺序执行动态/静态变体：

- Windows musl：486 项 = 457 passed / 27 failed / 2 build_failed。
- Mac glibc：486 项 = 415 passed / 65 failed / 6 build_failed。
- Linux 原生 musl：486 项 = 458 passed / 24 failed / 4 build_failed。
- Windows 有 9 个 native-pass/Windows-nonpass，8 个 Windows-pass/native-nonpass。后者不改。不同发行版 musl 构建不是相同 libc 二进制 cohort，不能仅比较总数。
- 上游 make 会吞失败退出码，非空 .err 也可能只是 setrlimit 提示；先前按空日志分类的错误收集轮已弃用。

原始 LTP 固定 `d2550ffbbcfe163212cd7e9c132db65ae0fa06ed`，10 个 syscall 二进制：两端修正 fixture 后均为 7 passed / 3 failed。初轮错误地把测试 supervisor 放在 PID 1，导致 10 项全错；已改为 namespace shell PID 1、LTP PID 2。正确轮输出为 `ltp-pid2-results-20261212`，旧的 `ltp-original-results.json` 仍是初轮历史，不能当最终结果。原生比较与正确轮归档待完成。

原始 Wayland 1.23.1：Debian 官方 orig 归档 SHA-256 `158ec49af498f2558c7fbf7e8b070d010d4e270cc6076003a18a6c813f87e244`，与官方 .dsc 一致。Mac 26 项原始 Meson 测试全部 OK；其自带测试合成器的协议/库检查不能替代 Trames 原生合成器呈现，后者由 SHM/GTK/foot 独立覆盖。

原始 glibc 2.42 固定 `d2097651cc57834dbfcaa102ddfacae0d86cfb66`，只在 QA 私有目录构建、不覆盖系统 libc。Mac configure 的 `gcc -O3 -S ... -o - | grep ...` 探测中，grep 实际报 EAGAIN，导致 symbol redirection 探测失败。未预填 configure 结果绕过，也未声称 26 项已执行。普通延迟写端管道另测通过，触发条件仍需定位。

Vulkan CTS 精选 API / WSI / synchronization 尚未完成；既有 23 项 info/smoke 结果不能冒充这三个子集。Windows 原始 binary SHA-256 `5c1b468821a69dbb172043189553aaf7f77e2618e331a5e9e3ffdb50a1242f9c`，资产 `/opt/cts/data`，用现有 Dev cts，不运行旧脚本的克隆 registry 路径。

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

- 13 项框架回归通过；真实产品结果与合成测试分开。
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

- Windows code-server、Wayland、glibc、微基准与原始 CTS 子集；Mac glibc、Vulkan ICD/CTS。
- 完成 Linux 原生完整 gVisor；逐项比较 Windows 差异，归档正确 LTP PID2 轮及原生比较。
- Docker 容器访问 guest/host 及宿主访问容器发布端口。
- 真实新安装首启、上一稳定版数据升级与 App UI；必须备份/恢复原 Dev 数据，不能清空用户数据后丢失，也不创建第三套部署。
- 原生键盘输入、150%/200% HiDPI/拉伸、文件共享与权限、托盘后台保活、音频设备打开、应用内存回收、断网/唤醒恢复。
- 将外部长时标准套件结果接入统一按需入口，保留准确库存、输入身份、子项结果与现场。
- IME 与音频听感保留人工 checklist，不自动判通过。
