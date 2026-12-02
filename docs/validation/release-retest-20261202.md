# 修复后完整复测：iPad 模拟器、Mac、Linux、JIT（2026-12-02）

> 本轮遗留项已有后续修复：Unix bind信号等待、musl链接及若干验收契约。见[局部修复回执](qa-followup-20261202.md)；原轮次结果保留。

> 后续定点修正：Docker 固定测试端口与宿主 Techo 碰撞，现已改为自动分配端口并通过 Mac＋Linux 五配置完整生命周期。Apple 应用有效结果更新为 **24/24**；下文原轮次23/24和失败记录保留。见 [Docker 回执](docker-published-port-20261202.md)。

本轮计划内可执行项目已收齐、完成审计；**结果未全绿，不构成正式发版通过**。iPad 模拟器 105/105 通过，Apple/Linux Runtime、产品单测及原生软件 JIT 正确性套件通过。Linux code-server、KVM 少量边界用例、共享磁盘时钟/编译性能资格、性能阈值及部分 CI 检查仍有未解决项。

本轮未安装或上传新版本；上次记录的真机 iPad 版本为 1.6.1（59），本轮未操作真机。Android、真机矩阵不在本轮范围。

## 源码、环境与计数方法

| 仓库 | 本轮生产源码 / Runtime | 最终代码（含测试修正） |
| --- | --- | --- |
| ipad | `85200d1f6db29b77bc2a68d177a370a7d9101787` | `9cc9801829f6bc4bb374751357f48940b53d5d89` |
| runtime | `c9640616bc1a0048f164c44f39ef32bd26dd714b` | `c9640616bc1a0048f164c44f39ef32bd26dd714b` |
| cli | `be4f9a7de05904092ee4284905e57a92b7816307` | `be4f9a7de05904092ee4284905e57a92b7816307` |
| mac | `7d0957b33f3568965efd03416d9aac6dc26cc0cf` | `7857e01f1c133f497ffffe9ac86c2f9ec2886be8` |
| linux | `3406f71b5f2d10576d6391f44f4cffbd922ce270` | `3406f71b5f2d10576d6391f44f4cffbd922ce270` |

构建快照有些仍保留旧 HEAD 与 dirty 状态，不能只看快照 HEAD 判断生产源码。逐文件审计确认：Linux 产品与当前提交一致；三个 Runtime 快照的 8,593 个受控文件全部一致；iPad/Mac 的差异仅为本轮测试观察器、参数修正。构建回执、二进制 SHA、输入 SHA 和审计原件见配套 JSON 及压缩回执。

Apple 宿主为 Apple M6 / macOS 27.0.1 / 16 KiB 页；Linux 为现有 ARM64 虚拟机，Linux 7.0.0-44 / 4 KiB 页，实际使用 KVM。Software JIT 使用 native-aarch64 编译执行器，不以解释器替代。Apple 与 Linux 各复用一个既有编译缓存，维持 20 GiB 可用空间底线。

原始失败、夹具阻塞及重试均保留。仅替换已证明错误的测试输入/观察器，复用源码未变的通过项；没有把失败转成 xfail，也没有把跳过当通过。下列计数按各自套件列出，存在共享用例，不能简单相加成为唯一总数。

## 单测、硬件及应用

| 套件 | 通过 | 失败 | 原始 ignored |
| --- | --- | --- | --- |
| apple-runtime | 3239 | 0 | 48 |
| apple-product | 606 | 0 | 11 |
| mac-default | 33 | 0 | 82 |
| linux-runtime | 3420 | 0 | 35 |
| linux-product | 606 | 0 | 11 |
| linux-product-default | 31 | 0 | 31 |
| jit | 323 | 0 | 4 |

Mac 默认忽略的 82 个硬件测试已显式执行：原始 81 通过、1 个时间输出断言失败。原生 Linux 证明 `gettimeofday(valid_tv, invalid_tz)` 返回 EFAULT 前会写入有效 timeval；只修正该断言，原始 guest 返回值/vDSO/同 worker/无 service 请求检查保持，4/12 核定点复测均通过。最终有效 82/82；原始失败不删除。

Linux 另执行全部可用 ignored 硬件要求：SMCCC、MMIO 各 26 个 KVM 测试和 1 个 Vulkan 原生导入测试；4 个展示/互操作要求由 7 组实际原生/软件图形验证覆盖。完整 4 KiB 内存、TSan（含已插桩 std）、C ASan/UBSan 通过。

| 应用/功能矩阵 | 结果 | 说明 |
| --- | --- | --- |
| iPad 模拟器 | 105 通过，0 失败，0 跳过 | 原始 100 项复用，3 FUSE + 256 MiB FileProvider + 独立内存探针补齐 |
| Apple 原始 24 组 | 23 通过，1 失败 | systemd、开发工具链、prctl、崩溃恢复、Wayland/vkcube、foot、Firefox、vkmark 等通过；Docker HTTP 原轮次未过，后续已解决 |
| Linux 应用 | 60/60 通过 | 12 类 × native、SMCCC/MMIO 各 1/4 核 |
| Linux 网络 | 10/10 通过 | 2 类 × 同上 5 配置 |
| Linux 服务 | 15/15 有效结果通过 | 3 类 × 5 配置；原始 containerd bind EINTR 间歇失败仍未解决 |
| Linux 图形 | 7 组原生/软件 + 6 组真实 KVM 通过 | 含窗口/输入/父子窗口/桌面互操作 |
| Software JIT CLI/应用 | 12/12 通过 | 含 Node、容器、网络、存储、Linux 兼容性与开发场景 |
| Mac Stable/Dev | 构建、身份、并行启动通过 | 另有 6 窗口 × 3 轮、120 帧及终端存活验收 |

iPad FUSE 实际执行 1/2/4 核 × 3 配置 × 13 项，共 117 个业务断言。CRLF 结束标记只改测试匹配；App debug dylib 与静态 Runtime 的 SHA 在测试修正前后完全相同。独立内存探针使用已有 QA 启动参数，抑制自动默认 guest，未更改 Runtime 或计数器。

模拟器已加载 App 的 footprint：会话前 43.018 MiB；启动峰值 60.018 MiB；空闲中位数 43.112 MiB；停止后 35.502 MiB，worker 为 0。RSS 包含映射代码，不与 guest 内存相加。最早终端关闭后的 CPU 采样约 7.19% / 6.32%，未复现持续 100% 循环。以上均非真机或冷安装基线。

模拟器 vkmark 的 242 个提交均完成，反馈为 simulator-completed，presented=0；这是模拟器完成路径覆盖，不能据此宣称真机显示帧率。

## gVisor 原始 XML 审计

| 执行器 | 用例 | 原始通过 / 失败 / 跳过 / 超时 | 原生 Linux 通过项的结果 |
| --- | --- | --- | --- |
| hvf | 14530 | 13993/28/506/3 | 13946 passed, 19 skipped |
| interpreter | 617 | 607/0/10/0 | 605 passed |
| kvm | 14530 | 13989/29/506/6 | 13941 passed, 19 skipped, 4 timeout, 1 failed |
| jit | 617 | 607/0/10/0 | 605 passed |

原生对照复用相同测试 ELF/用例集合的原始 XML 并重新审计，不记为本轮重新执行。四个执行器的 ELF SHA 与原生选择逐项一致。全量原生对照：14,530 项中 13,965 通过、36 失败、525 跳过、4 超时；4 个零用例二进制不计通过。解释器/JIT 核心集各 617 项，其原生 605 个通过用例均通过。

HVF/KVM 共同的 19 项跳过来自上游版本条件：宿主 Linux 7.0，guest 报告 Linux 6.0；保留为跳过。KVM 在原生通过集合中另有 4 个超时：`ProcPidStatTest.ReapedTaskNeverReportsPIDZero`、`BeneathRaceWithMount`、`InRootRaceWithMount`、`readv.TruncatedAtMax`；1 个失败是 `IOUringTest.ThreeREADVSingleEnterTest` 的完成数组顺序断言。原始 4 核结果保留，不通过序列化生产 I/O 改变完成顺序。

最初 HVF 调用误加 `--test-on-gvisor` 的 11,778 项部分运行已明确排除，随后按原生 ABI 完整重跑 14,530 项。解释器 reference 参数及 JIT 缺失映射输入导致的零执行尝试也被保留并纠正，完整 617 项以修正后的 XML 审计为准。KVM 控制器的未获资格 wait-status=0 不作为通过证据，以最终 14,530 项 XML 为准。

## code-server：验证业务输出

| 宿主 / 引擎 | 打开 | 编辑落盘 | 重开 | 终端落盘 | 整体 |
| --- | --- | --- | --- | --- | --- |
| Apple / Interpreter | 通过 | 通过 | 通过 | 通过 | 通过 |
| Apple / HVF | 通过 | 通过 | 通过 | 通过 | 通过 |
| Linux / Software JIT | 未执行 | 未执行 | 未执行 | 未执行 | 失败 |
| Linux / KVM | 通过 | 通过 | 通过 | 失败 | 失败 |

所有调用保留原始 10 秒应用握手，不使用 lean/identity/跳过版本检测来改变验收。Linux 初次探测遇到 root 所有工作盘的宿主权限问题，按原 fixture 准备身份重试；最终独立安静重测仍显示：JIT 启动握手超时；KVM HTTP、打开、编辑、重开均通过，终端未生成预期 guest 文件。遵照此前握手问题的停靠决定，本轮记录结果，不恢复无边界优化。

JIT 图形未执行：生产 FFI 在 `crates/trames-ffi/src/session.rs` 固定绑定解释器；替换 CLI 路径不能产生真实 JIT Wayland/Firefox 覆盖。这里明确记为不可用。

## 性能哨兵

基线为冻结的修复前 Runtime `7fc4360c0011d2f1b54aeb2b17d7db8e6fd9fb5f`，候选为 `c9640616bc1a0048f164c44f39ef32bd26dd714b`，**不是上一正式发版基线**。完整执行器对照同时包含对应产品侧修复，不据此把变化归因给某一 Runtime 提交。原始工作负载源文件哈希相同；同工具链、同缓存，交错运行旧/新版本。耗时增加超过 8% 标红；完整分布、中位数和 MAD 保存在 JSON。

| gzip（每样本 4 次） | 旧版中位秒 | 新版中位秒 | 变化 | 8% 阈值 |
| --- | --- | --- | --- | --- |
| Apple / Interpreter | 0.303675 | 0.299505 | -1.37% | 通过 |
| Apple / HVF | 0.292629 | 0.275451 | -5.87% | 通过 |
| Linux / Interpreter | 0.354602 | 0.369194 | +4.12% | 通过 |
| Linux / Software JIT | 0.209301 | 0.206842 | -1.17% | 通过 |

gzip 使用固定 256 KiB 随机输入，逐次解压并校验完整字节。原最小 BusyBox 无 gzip applet，改用既有固定 Alpine 3.22.6 内未修改的 BusyBox+musl；软件执行器两条比较路径均采用现有连续执行模式，180 秒宿主超时不变。没有通过扩大单侧预算获得性能优势。

Apple 16 个原始微基准功能均通过；首轮每侧 3 样本出现 13 个超阈值指标，集中于 VFS-M5、Vulkan-submit。只对这两组在与首轮相同宿主权限下追加每侧 5 样本，追加仍有 1 个超阈值指标。首轮结果保留，不以追加中的较好结果覆盖。B1 没有输出内部计时，只记固定工作量/计数正确性，不伪造稳定性能指标。

下表 Vulkan 项均为 roots=1024；VFS 为1worker。

| 指标（seconds/ns） | 首轮旧 → 新 | 变化 | 追加旧 → 新 | 变化 | 判定 |
| --- | --- | --- | --- | --- | --- |
| vfs-m5 / M5_OPEN / seconds | 1.414 → 1.534 | +8.47% | 1.432 → 1.407 | -1.77% | 首轮或追加 >8% |
| vfs-m5 / M5_STAT / seconds | 0.627 → 0.686 | +9.27% | 0.612 → 0.612 | +0.01% | 首轮或追加 >8% |
| vulkan-submit / PHASE4_METRICS / finalize_ns | 5750.000 → 7708.000 | +34.05% | 5750.000 → 6042.000 | +5.08% | 首轮或追加 >8% |
| vulkan-submit / PHASE4_METRICS / record_ns | 35166.000 → 36916.000 | +4.98% | 32209.000 → 31208.000 | -3.11% | 通过 |
| vulkan-submit / PHASE4_METRICS / record_total_ns | 41000.000 → 44708.000 | +9.04% | 37917.000 → 37708.000 | -0.55% | 首轮或追加 >8% |
| vulkan-submit / PHASE4_METRICS / roundtrip_ns | 13401.270 → 15176.650 | +13.25% | 13480.050 → 13424.160 | -0.41% | 首轮或追加 >8% |
| vulkan-submit / PHASE4_METRICS / submit_ns | 2417.590 → 3650.460 | +51.00% | 2901.300 → 2939.560 | +1.32% | 首轮或追加 >8% |

追加仍超阈值的是 Vulkan roots=256 的 finalize：2334 ns → 2625 ns（+12.47%），旧/新 MAD 为126/208 ns。

追加的首次沙箱尝试在旧版 Vulkan 初始化时无 Metal 访问权限，尚未产生 Vulkan 计时。该尝试连同其 VFS 数据均单独保留为权限环境诊断；有效追加结果来自后续与首轮相同权限的固定5次采样。

roots=0/256 的其他阶段指标也保留告警及原始分布；多个阶段和几十纳秒量级的变化不重复叠加为独立业务场景。1024-root 与 M5 的首轮告警保留待归因；追加未复现，不能记为已由代码修复。

Linux 13 工作负载 × 1/2/4 核 × 5 条执行路径（native、旧/新 SMCCC、旧/新 MMIO），实际完成 1170 次：39 次校准、156 次预热、975 次测量。原始结果与输入/日志 SHA 审计：失败；78 个计划新旧配置中，72 个对比有有效结果；build 的 6 个配置因共享磁盘时钟警告未获性能资格。有效工作耗时 2 项、含启动 wall time 1 项超过 8%。

| Linux 超阈值工作耗时 | 核数 | 传输 | 变化 | 旧 / 新 ms |
| --- | --- | --- | --- | --- |
| memory | 4 | mmio | +40.46% | 191.465 / 268.941 |
| unix-socket | 4 | smccc | +22.18% | 134.675 / 164.540 |

时钟一致性独立矩阵：0/5，每配置原定45秒；仅作时间/文件时间戳正确性检查，不作为性能合格凭证。

共享磁盘时钟检查原始结果为 0/5，原生 Linux 同样报告未来文件时间，不能归为 Trames 专属时钟故障。追加 VM 本地 ext4 对照结果：5/5。build 的90次退出码和语义输出匹配原生，但原生校准出现 make 未来 mtime 警告，导致原始严格审计拒绝该组；这些计时保留原件并标为未获资格，不清空 stderr、不改写结果、不生成6个缺失对比。

Linux 原先与浏览器重叠的部分性能运行已终止并独立归档，完全排除；上述采用后续串行完整矩阵。Apple 首轮微基准发生在该重叠之前，不受这次调度错误影响。

## 仍未解决与本轮提交

Linux Runtime CI 原始 84 步为 75 通过 / 9 失败；仅边界 pin 与两个 musl UAPI 夹具定点修正后，有效 78 通过 / 6 失败。Linux 产品 CI 15 步为 14/1；JIT 工作流 4 步为 2/2。原件的 completed=false 是 run-local-ci 对未全绿的定义，不能据此认为后续步骤没有执行。

- Mac Docker：原轮次端口 HTTP 失败已由后续夹具修正解决，见本文顶部补测说明及回执。
- Linux code-server：JIT 原始握手超时；KVM 内置终端落盘失败。
- KVM：上述 4 超时与 1 个完成顺序断言；containerd 曾有 UNIX bind EINTR 间歇失败，重试通过不等于已修复。
- CI：既有格式差异、JIT `field_reassign_with_default`；musl CLI 链接 `__memcpy_chk` 缺失、glibc benchmark 原 120 秒超时、allocator/JIT profiling 计数契约及 Vulkan lifecycle 异步完成断言。原始 raw ICMP loopback 断言在原生 Linux 也失败，不能直接记为产品 ping 回归。
- 性能：上述超过 8% 的结果保留为告警；共享盘 build 的6个对比未获资格，未出具全量无退化结论。

本轮已经验证并推送的修正：三个产品 Runtime JSON 与真实 gitlink 对齐；iPad FUSE CRLF 标记；Mac systemd 提示符/UUID 日志位置；Mac package 当前 standard/host 参数；Mac 时间输出断言。除 Runtime 版本元数据外，本轮新增修改均属测试侧，Runtime 生产提交不变。

## 回执与重跑边界

结构化结果：[release-retest-20261202.json](release-retest-20261202.json)。压缩回执见 [release-retest-20261202](release-retest-20261202/)，JSON 索引包含原件和归档 SHA-256、精确提交、冻结二进制身份、逐组性能分布及问题清单。完整 XML、xcresult、截图、guest 工作盘和原始失败尝试保留在仓库忽略目录 `target/release-qa-20261202-final/` 与 `target/local-ci/io/release-qa-20261202-final/`。

此次报告归档不把 `tests/release-gate/gvisor.json` 的 baseline_ready 自动设为 true，也不提升任何 xfail。后续修复按受影响范围定点验证；生产代码未变的通过结果直接复用。


## 共享盘时钟与构建资格后续关闭

[后续修复与复测](vdso-clock-followup-20261202.md) 将验收工作目录统一到 VM 本地时钟域，保持原严格审计和工作量：时钟 5/5、构建执行 90/90，通过并补齐原缺失的 6 个构建比较。原共享盘失败证据仍保留；其他工作负载的性能告警和产品遗留项不因此关闭。

KVM 计数器、匿名映射和缓存切换已由[后续定向修复](kvm-followup-20261202.md)交付；该批 77 项核心内存、16 组 vDSO 与双通道硬件回归通过。code-server 终端及原始 gVisor 超时仍未关闭，具体最终结果和云端收尾记录见该报告。
