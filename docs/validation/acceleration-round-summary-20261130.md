# 性能优化本轮交付与遗留清单 — 2026-11-30

按所有者最新范围，本轮收尾到 **Memory Phase 5**，并整理交付、回退和未完成资料。
**VFS Phase 0–4 尚未开始，下一轮再推进**。没有把 VFS 原有刷盘行为写成已修复。
JIT、解释器、Thunk/Vulkan、内存均已按 phase 提交实现与验证；数值未达标和部分
未实现内容继续保留，不能据此宣称原计划的所有性能目标已经通过。

Runtime 的[逐轮台账](../../runtime/docs/roadmap/acceleration-rounds-20261129.md)
保留输入计划路径、指纹、顺序、每轮结果和所有者修订。本索引汇总当前结论；
具体样本、控制变量、源码指纹、忽略项和额外开销以各 phase 回执为准。

## 最终内存验收

最终 Phase 0/5 四轮交错对照，冻结二进制、每次新进程、没有同时构建。
Apple 为 16KiB 页宿主；Linux 为同一台 Mac 的 AArch64 Lima VM（4KiB 页）。
下表是组件工作量，不代替应用启动、整机空闲内存或 Linux 裸机结果。

| 指标 | Apple | Linux | 原目标结论 |
| --- | --- | --- | --- |
| B1 有界私有匿名页导出 | 100%；8MiB 拷贝 2048→8 回调 | 100%；8→8 回调 | 测试范围内通过 ≥99% |
| B2 Guarded 耗时 | 降低 37.39% | 降低 36.67% | 通过 30–45% |
| B2 Exclusive 耗时 | 降低 40.00% | 降低 38.60% | 通过 30–45% |
| B2 ReadOnly 耗时 | 降低 15.61% | 降低 14.50% | **未达标** |
| B3 1/4 worker 吞吐 | 2.115x / 2.372x | 1.204x / 1.686x | **均未达到 2.5–5x** |
| B4 2/4 worker 吞吐 | 1.869x / 1.356x | 2.124x / 1.763x | **均未达到 3–6x** |
| B5 常用注册表查找 | 0.702–1.789ns | 0.698–2.426ns | 查找低于 50ns；非完整恢复 |
| B5 完整可恢复信号往返 | 1746ns | 573ns | **不满足完整恢复 <50ns** |

Apple 的硬件保护 `NativePage` 导出仍为 0%；达标的是有软件边界的独立直通能力，
没有把软件指针伪装为可依赖 mprotect 的别名。解释器软件导出在基线已经是 100%。
Phase 3 的 Apple 四 worker B3 曾达到 2.529x；最终新对照为 2.372x，不能沿用
中间样本宣称最终通过。最终回执包含全部原始数据和增量对照：
[Memory Phase 5](../../runtime/docs/validation/memory-phase5-20261130.md)。

## 各子系统未达标和未实现项

| 子系统 | 已交付能力 | 当前缺口 |
| --- | --- | --- |
| JIT | resident ABI、近似调度额度、热区域、分组/跨度、共享页 inline gate 和有界批次 | 1.30x 整组门槛仍 4 通过 / 8 失败；一般 CFG 批次租约仍不完整；真实工作负载区域目标未全部满足 |
| 解释器 | 软件页借用、紧凑 trace、寄存器角色、扩展解码、到达位置的融合 | 内存距离 native 的 5–8x 目标未满足；最终累计 .text 增长 85672B/93648B，超过 64KiB；部分长尾仍有栈帧 |
| Thunk/Vulkan | 能力缓存、批量 reset、coherent 字合并、对象/descriptor 索引、紧凑 tape、提交快照、私有 fence 池、同步 native 连续执行 | 整体同步 20–40x 未实现；所有命令重放零分配未实现；专门的 JIT 五指令 native terminal 未实现；大幅 roundtrip 收益未建立 |
| 内存 | 16KiB 连续匿名页、独立直通能力、单次翻译、信号索引、TLB 复用/读分片、按观察区域发布版本、冷热拆分 | B2 ReadOnly、B3、B4 及完整信号延迟目标未满足；以下范围限制仍在 |
| VFS | 本轮没有 VFS 实现交付 | Phase 0 基线及 Phase 1–4 全部待下一轮 |

内存明确未实现/有边界的内容：可选 16KiB 硬件 Lazy 分组；≤64KiB 小 eager 映射
仍可能无法连续合并；超过 1MiB 任意活动窗口仍有线性高水位查找；历史探测上界/
过滤器可能增长或饱和；硬件 TLB 回收清空热行；原生缓存整页共享能力仍受整页
monitor 门控。有界批次已按实际写区域放宽读源/写目标混用，不引入全页防御扫描。

可选无所有权零 RMW 标量路径没有实现。现有 native Rust slice 与 region guard
的实际交错意味着简单 `held == 0` 预检不能证明后续拥有字节；仍沿用原区域模型。
[区域访存说明](../../runtime/docs/architecture/region-memory.md)记录了实际影响与
编译器边界。单 bit LSE 获取在内存基线前已经存在，没有重复计为本轮收益。

## 已知回退、修复过的回退和开销

| 项目 | 记录及状态 |
| --- | --- |
| 解释器 checked/shared | 最终对照仍有约 2–9% 回退；native 热计时有双峰，不隐藏慢样本 |
| Vulkan Phase 0 | 小型 Apple 属性查询和 Context 个别路径回退/波动，见回执 |
| Vulkan Phase 4 | 1024 资源提交提升 79x Apple / 14x Linux，但录制准入增加约 62% / 36%；仅 fence 池的延迟收益不稳定，部分更慢 |
| 内存 Phase 1/2 | Apple 映射窗口 B3 同二进制控制单线程 0.904x；Phase 2 B3 另外测到约 1–4% 回退 |
| 内存 Phase 3 | Apple B4 约 3% 回退；换 1024 槽不能解决指定 2048 页负载抖动，最终默认 2048 |
| 内存 Phase 4 初版 | Linux B4 -26%/-34%；继续保留优化开启，定位元数据与锁的布局干扰后修复。原始样本和中间 ELF 指纹保留，没有覆盖失败证据 |
| 内存 Phase 4 最终 | Apple B3 四 worker 比 Phase 3 低 4.8%，保留记录 |
| 内存 Phase 5 | 源码拆分后 Apple B3 四 worker 低 1.7%；B5 site miss 增加 0.488/0.242ns，信号往返增加 12.2/19.0ns；不声称原因已确定 |

这些是不同阶段、不同控制的结果，不能相加成累计回退；最终累计结果以上表和原始
Phase 0/5 对照为准。没有通过默认关闭优化掩盖失败。

值得保留的额外成本：软件 TLB 默认每 View 48KiB，每 Snapshot 最多留 64 个
退休表，约 3MiB；View 复用有两次冷对象锁，普通命中不锁池。匿名缓存为 64 个
读写分片。Frame 保持 176B；新增历史区域字每个已创建 MutablePage 8B，Snapshot
选项含 padding 增加 8B，native 生产页头 160B。第一次实际观察一个 64B 区域
增加一次 relaxed OR，普通写入不增加计数器或屏障。物理回收断言通过，但缓存/
池使宿主字节高于启动值；不能当作干净安装空闲占用结论。

Vulkan 缓存/索引/tape 也保留容量：Phase 0 每 Registry 约 +15KiB、每 physical
约 +7.5–9KiB；Backend 1840→1888→1904B；每个实际录制的 guest command buffer
惰性持有 64KiB tape 加 16B 头；descriptor/资源 scratch 随工作集保留。具体预算、
生命周期与不适用路径见各阶段回执，不把局部零分配外推到所有命令。

## 配置回退操作

CPU 选项在环境 TOML 的 `[flags]`，下表列出的优化默认开启，`jit_stats` 默认关闭。
修改代码形状选项会撤销不兼容代码缓存。详细作用域和精确额度边界见
[环境配置](../../runtime/docs/architecture/environment-configuration.md)。

| 选项组 | 设置 false 的效果 |
| --- | --- |
| `jit_cooperative` | 使用精确调度额度；debugger/显式硬额度原本保持精确 |
| `jit_regions`, `jit_memory_groups`, `jit_index_spans`, `jit_loop_alignment` | 分别回退区域、访存分组、索引跨度、循环对齐的编译选择 |
| `jit_shared_memory`, `jit_shared_batches` | 分别回退共享页 inline 访问和有界共享批次 |
| `interpreter_data_tlb` | 原 checked 访存处理器 |
| `interpreter_cooperative` | 普通 worker 也使用精确额度 |
| `interpreter_cached_extensions`, `interpreter_fusion` | 原扩展解码/非融合准入 |
| `native_stub_fusion` | 原 native 调用 worker 边界与 CPU RET 路径 |

内存选项是 **host 进程环境变量**，不是每 VM 的 `[flags]`，首次使用缓存。
可靠对照需要重启 host 进程。布尔值以 `0`、`false`、`off` 关闭：

| 变量 | 回退范围 |
| --- | --- |
| `TRAMES_MEMORY_ANONYMOUS_WINDOWS=0` | 原物理窗口资格 |
| `TRAMES_MEMORY_DIRECT_EXPORTS=0` | JIT 只接受原硬件保护直通导出 |
| `TRAMES_MEMORY_VIEW_TLB_SLOTS=256` | 只回退容量，仍保留新哈希/读锁分片；合法值 256/512/1024/2048/4096，默认 2048 |
| `TRAMES_MEMORY_TLB_REUSE=0` | 关闭退休表/热行复用 |
| `TRAMES_MEMORY_IDEMPOTENT_EXPORTS=0` | 每次私有写导出完整发布 |
| `TRAMES_MEMORY_LAZY_VERSIONS=0` | 恢复 eager ConcurrentPage version 更新 |

两个 publication 变量一起关闭才能同时恢复两种 eager 行为。保留版本的实际
backing/code/hardware/monitor 消费者在默认路径也仍然更新。容量设 256 不等于
历史二进制，任何选项都不回退整个历史实现；信号索引和字段布局没有运行时开关。

Vulkan **host 进程**默认开启的选项，同样以 `0|false|off` 关闭并重启 host：
`TRAMES_VULKAN_QUIET_UNLOCK`、`TRAMES_VULKAN_DEDICATED_IMPORTS`、
`TRAMES_VULKAN_COHERENT_WORDS`、`TRAMES_VULKAN_COHERENT_PAGE_SKIP`、
`TRAMES_VULKAN_OBJECT_TABLE`、`TRAMES_VULKAN_RETAIN_INDEX`、
`TRAMES_VULKAN_POOL_INDEX`、`TRAMES_VULKAN_DESCRIPTOR_SLOTS`、
`TRAMES_VULKAN_DESCRIPTOR_BATCH_DRIVER`、`TRAMES_VULKAN_PRIVATE_FENCES`、
`TRAMES_VULKAN_SUBMISSION_SUMMARIES`。这些按功能恢复原对应路径，范围以各回执为准。
`TRAMES_NATIVE_TIMING` 默认关闭；`1|true|on` 启用诊断，会增加计时开销。

Vulkan **guest 进程**选项 `TRAMES_VULKAN_BATCH_RESET`、`TRAMES_VULKAN_WAIT_BACKOFF`、
`TRAMES_VULKAN_COMPACT_WIRE`、`TRAMES_VULKAN_COMMAND_TAPE` 也默认开启；
在 guest 启动前设 `0|false|off` 关闭。它们与 host 变量和 CPU flags 作用域不同。
旧 ICD/旧 host 的能力协商回退仍保留，不要求同时更换历史产品二进制。

## 源码回退与阶段索引

先用单项开关做受控对照；需恢复整个实现时，在 `main` 做经过验证的 **revert**，
生成新 Runtime commit，并让 iPad/Mac/Linux/Android 配对更新 pin。保留发布历史，
不 reset/强推，不把不同阶段的 guest 能力/内存 API 消费者拆开发布。
回退有依赖的多阶段时按逆序进行；Memory 完整回退为 5→4→3→2→1→0。
Phase 5 本身只影响模块组织，可以单独 revert。下表用于定位，不是已执行的回退。

| 阶段 | Runtime commit | 实现、数值、回退及原始证据 |
| --- | --- | --- |
| JIT 2.2 | `b1c79a2f` | [额度修订](../../runtime/docs/validation/jit-cooperative-budget-20261129.md) |
| JIT 3 / follow-up | `9cfb2efd` / `ba12cce7` | [区域](../../runtime/docs/validation/jit-regions-20261130.md)、[跟进](../../runtime/docs/validation/jit-regions-followup-20261130.md) |
| JIT 4 | `cc7a3203` | [共享页](../../runtime/docs/validation/jit-shared-pages-20261130.md) |
| 解释器 1 | `95e25657` | [软件 TLB](../../runtime/docs/validation/interpreter-data-tlb-20261130.md) |
| 解释器 2 / 修复 | `58659fb6` / `201b9419` | [紧凑 traces](../../runtime/docs/validation/interpreter-compact-traces-20261130.md)、[reservation 修复](../../runtime/docs/validation/interpreter-reservation-loans-20261130.md) |
| 解释器 3 | `b96d04c7` | [扩展缓存](../../runtime/docs/validation/interpreter-cached-extensions-20261130.md) |
| 解释器 4 | `d4f5faf7` | [融合及整轮对照](../../runtime/docs/validation/interpreter-fusion-20261130.md) |
| Thunk/Vulkan 0 | `c6f77a7c` | [基线与调用开销](../../runtime/docs/validation/thunk-vulkan-phase0-20261130.md) |
| Thunk/Vulkan 1 | `676498e8` | [coherent 合并](../../runtime/docs/validation/thunk-vulkan-phase1-20261130.md) |
| Thunk/Vulkan 2 | `477d3a3d` | [对象与 descriptor 索引](../../runtime/docs/validation/thunk-vulkan-phase2-20261130.md) |
| Thunk/Vulkan 3 | `931ab973` | [紧凑 tape](../../runtime/docs/validation/thunk-vulkan-phase3-20261130.md) |
| Thunk/Vulkan 4 | `2b952132` | [fence 与提交快照](../../runtime/docs/validation/thunk-vulkan-phase4-20261130.md) |
| Thunk/Vulkan 5 | `20cb7ed2` | [native 连续执行](../../runtime/docs/validation/thunk-vulkan-phase5-20261130.md) |
| 内存 0 | `4a2e572d` | [原始基线](../../runtime/docs/validation/memory-phase0-20261130.md)、[产品 pin](memory-phase0-product-pins-20261130.md) |
| 内存 1 | `1513707d` | [匿名窗口与直通](../../runtime/docs/validation/memory-phase1-20261130.md)、[产品 pin](memory-phase1-product-pins-20261130.md) |
| 内存 2 | `48854904` | [单次翻译与信号索引](../../runtime/docs/validation/memory-phase2-20261130.md)、[产品 pin](memory-phase2-product-pins-20261130.md) |
| 内存 3 | `8903a8e7` | [TLB 与读分片](../../runtime/docs/validation/memory-phase3-20261130.md)、[产品 pin](memory-phase3-product-pins-20261130.md) |
| 内存 4 | `95183a02` | [版本与布局调查](../../runtime/docs/validation/memory-phase4-20261130.md)、[产品 pin](memory-phase4-product-pins-20261130.md) |
| 内存 5 | `2d81ac5f` | [源码收口和最终验收](../../runtime/docs/validation/memory-phase5-20261130.md)、[最终产品 pin](memory-phase5-product-pins-20261130.md) |

最终四包 Apple/Linux 回归通过：memory 326/330 单测加各 6 integration、interpreter
83 加各 5 integration、accel 各 41、Apple JIT differential 154、Linux native
136 单测加 159 differential。忽略项为原手动测试。严格 Clippy、默认内存配置、
root FFI、Mac/Linux/Android、iOS device/simulator 编译通过。复用未改变协议的
Phase 4 TSan 86/96 和 Phase 3 worker 各 79 结果，没有因文档整理重复整套图形/
网络验收。产品构建证据在最终 pin 回执相邻目录，Runtime 证据在各 phase 相邻目录。

## 下一轮 VFS 的输入修订

下一轮从 Phase 0 的 metadata/小 I/O 基线开始，再推进逻辑 WAL、hostfs 查找、
buffer/path cache、锁和源码结构。原计划的 Strict 默认策略已被所有者指令覆盖：
**所有磁盘层的普通操作，包括 `DiskOptions::default()`，不得每次同步刷盘**。
采用 deferred persistence，显式 fsync/fdatasync/sync、checkpoint、compaction、
有序 shutdown 承担持久化边界；不保留 StrictPerOp 来迁就旧测试，应改测预期契约。
恢复兼容、WAL 格式/崩溃回放与这些边界需要下一轮实际实现和验证。

交错录制/共享页继续优先复用和直接共享资源；不添加普通访存屏障、全局函数锁、
逐次全图扫描、新协调线程或忙等总线。本轮没有修改 VFS 源码，也没有运行 VFS
Phase 0 基线，避免把下一轮范围夹进内存交付。
