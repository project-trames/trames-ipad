# JIT、解释器、Thunk/Vulkan、内存与 VFS：全部迭代交付与遗留清单 — 2026-11-30

> 2026-12-01：此前四项开放机制已补齐；当前状态、适用范围、性能负结果与剩余验证失败见[补齐回执](four-gaps-20261201.md)。以下保留当时的完整记录。

> 本页是上一轮截至Memory Phase5的冻结快照。后续六条主线（含VFS0–4）的当前交付、
> 未达标、未实现及回退资料见[新一轮收口索引](next-round-acceleration-outcome-20261130.md)。
> 下文的旧状态和失败按原基线保留，不作为当前源码状态。


按所有者最新范围，本轮收尾到 **Memory Phase 5**，并整理交付、回退和未完成资料。
**VFS Phase 0–4 尚未开始，下一轮再推进**。没有把 VFS 原有刷盘行为写成已修复。
JIT、解释器、Thunk/Vulkan、内存均已按 phase 提交实现与验证；数值未达标和部分
未实现内容继续保留，不能据此宣称原计划的所有性能目标已经通过。

Runtime 的[逐轮台账](../../runtime/docs/roadmap/acceleration-rounds-20261129.md)
保留输入计划路径、指纹、顺序、每轮结果和所有者修订。本索引汇总当前结论；
具体样本、控制变量、源码指纹、忽略项和额外开销以各 phase 回执为准。

本资料覆盖上述五份计划，包含此前 JIT Phase 1/2、额度修订及后续各轮，
不是只整理内存最后一次迭代。下文统一区分：**未达标**（实现后实测没过目标）、
**未实现/部分实现**、**性能回退**、**已修复问题**，以及**尚未测量**。
阶段回执中“下一阶段待做”是当时的状态；是否仍然遗留，以下面的最终归类为准。

## JIT 全轮验收与遗留

最终 JIT Phase 4 的全矩阵门禁仍为 **4 通过 / 8 失败**，checker 返回 1。
下表是 `JIT/native` 耗时比，越小越好；门槛为 ≤1.30x。数值属于该轮冻结
二进制的实测，不冒充后续解释器/内存完成后重新测得的 JIT 总体验收。

| JIT 内存工作量 | serial / private | guarded | 历史 readonly 模式 |
| --- | ---: | ---: | ---: |
| hot | 3.499x / 3.499x | 4.381x | 4.525x |
| two blocks | 1.006x / 1.006x | 2.832x | 2.911x |
| stream 512KiB | 1.064x / 1.092x | 2.401x | 2.401x |

最终 gzip 两种输入为 native 的 **3.194x / 2.803x**，均未达到 ≤1.30x。
共享模式相比配对基线耗时降低 97.99–99.40%，仍不能算全矩阵通过。
压缩结果、SHA-256 和零 generic fallback 检查通过，功能正确与性能达标分开记录。

| 阶段 | 未达标、回退或修正 | 额外开销/边界与最终状态 |
| --- | --- | --- |
| Phase 1 + Bias 修订 | gzip 降到 5.414x/5.493x native，整组仍失败；输入的相邻页哈希证明不成立，已改为有证明的范围判定 | 两张 512×16B TLB、持久 typed frame；清理为 O(填充行)，不是 O(1)。原 OR 计时不能冒充后续 AND/ADD 的新计时 |
| Phase 2 resident ABI | gzip 5.362x/5.634x，无一致增益；共享 writable helper 比配对 Phase 1 慢 15–38% | 外层 160B trampoline；真实 Rust helper 保存完整活动向量/GPR 状态。初版混用 legacy/resident 冷入口崩溃已修复，失败日志保留 |
| Phase 2.2 额度修订 | gzip 降到 3.117x/3.009x native；整组仍 4/8；诊断开启另有约 5.9% 成本 | 默认关诊断；精确前缀缓存保留 owner/冷 BTree 查找和失配 W^X 成本；调度 quantum 增大到 65536 credits，控制观察可能更晚 |
| Phase 3 初版 | 小 gzip 输入耗时 +7.04%，大输入 -1.48%；尚未达标 | 冷编译、重叠 CFG、普通/跨度双版本增加 RX/解码成本；独立采样子进程峰值 RSS +14.06MiB，包含整个 harness，不是纯 RX |
| Phase 3 follow-up | 广泛准入实验曾退到约 6x native；限制循环入口并复用 slice 内借用后，最终 gzip 3.208x/2.805x，仍未达标 | 中间负样本保留；最多四个各 1MiB span；未知索引、非不变基址或无法证明的入口仍走原路径。新配对 RSS -6.74MiB，不能据此抵消另一 cohort 的 +14.06MiB |
| Phase 4 | 最终矩阵与 gzip 均未达标；serial/private 没有实质改善 | 仅有界 affine 循环使用批次，**一般 CFG 多块共享批次未实现**；标量仍付 TLB/区域所有权成本，跨 64B 操作回退；256 次迭代不保证固定墙钟持锁时长 |

最终仍有的偏离：完全原生链接的多块循环可能等到冷边界才观测到热度；没有新逐块
热计数器。超过四个固定出口保留 IBTC。JIT 共享行按需增加每 worker 64KiB，
未用共享路径时不分配。内部区域信用是静态近似，普通块最多超出 63 条、区域
最多约 192 条估计指令；零额度不执行，debugger 和显式硬额度仍精确。
旧 no-epoch ABI 边界没有统一抹除。后续内存优化并不自动证明这些 JIT 缺口已解决。

## 解释器全轮验收与遗留

最终 Phase 4 直接对照 pre-plan `cc7a3203` 的四轮交错结果如下，均为
**旧版本耗时/新版本耗时**，越大越好。它们不是 JIT/native 比，也不是各轮
增益相乘。各工作量输出通过校验；应用计时保留正常启动、加载、I/O 和退出成本。

| 全轮工作量 | 加速比 | 判断 |
| --- | ---: | --- |
| gzip 两种输入 | 3.561x / 3.568x | 有显著收益，最终仍约 10.736x / 11.163x native |
| CoreMark | 2.407x | 正式每 lane >10 秒并通过 CRC；1000 次迭代 pilot 不计分 |
| 固定 cpu-memory | 7.348x | 固定工作量收益，不外推为所有访存或整应用收益 |
| Vim 默认启动 | 1.207x | 收益低于 2.0x 应用目标下界 |
| Python imports | 1.184x | 同上 |
| GCC build/run | 1.075x | 同上 |
| 持续 SMP | 1.217x | 同上；不代表近线性 CPU 扩展 |

**最终未达标**：完整访存距 native 的 5–8x 目标仍未满足，private 的 two-block/
stream 仍约 45x / 24–26x native。累计 .text 增长 Apple 85672B、Linux 93648B，
超过 64KiB。部分 checked/shared cell 最终仍回退约 2–9%；历史 `readonly`
实际是可写双 View 工作量，不可解释成不可变 ROM 测试。

| 阶段 | 回退、修复或尚未实现 | 额外成本/保留边界 |
| --- | --- | --- |
| Phase 1 data TLB | integer 初轮耗时 Linux +33.5–36.8%、Apple +30.5–32.9%；guarded/readonly 也退化。只读最初更慢的样本单独保留 | 冷分配、Rc 及 O(touched) 行清理；共享/有 backing/可执行写等保留 checked 处理，不声称全流量直通 |
| Phase 2 compact traces | 获得 1.01–2.06x 增量收益，但不足以完成整轮门槛；初版遗漏 perf pacing 精确要求已修正并重测受影响应用 | 每解码页常规 16KiB 行+4KiB 冷字+16B sentinel；短显式额度的 exact drain 仍走 checked 访存。extended compare/LUT 仍有 framed helper |
| reservation 修复 | 活动 exclusive 期间冷写页借用的精确失效问题已复现并修复 `201b9419` | 此项是正确性修复，不能当作可关闭的优化或为了回退 Phase 2 单独去掉 |
| Phase 3 cached extensions | integer 比配对上一阶段慢约 Linux 5–7%、Apple 8–12%；部分 stream/shared 也更慢 | 每 provider 512B 静态 dispatch 表；counter/FPSR/CRC、固定比例转换、其他 FP 格式、交错结构访存等保留相应 checked/helper 路径；未实现全指令无栈化 |
| Phase 4 fusion | integer +10–12% 恢复多数上一阶段回退，但部分内存 cell 和 Python/cpu-memory 相比 Phase 3 仍慢约 1.5%，Linux private stream 0.945x | 仅已经到达的同页邻接指令，成对访存完整 span ≤64B；其他宽度、vector pair、分散 span 保留原处理。总热体每 provider <20KiB，不等于整个二进制增长 <64KiB |

原生 hot 计时有约 55us 与 191–206us 双峰，原始括号样本都保留，不把某个异常
native 分母或单个快 cell 当整轮通过。修过的 spill、active reservation、代码
自修改/延迟 writeback 问题均由对应回执定位；无额外 guest 逐写 revision
等价承诺，借用仍按原 slice 发布模型运作。没有新增第二个解释器引擎。

## Thunk/Vulkan 全轮验收与遗留

本轮各阶段主要测量对象不同，**没有一份覆盖全部阶段的旧/新完整应用 FPS
累计对照**。下面每行只对该轮配对基线或注明的同二进制开关负责，不能把这些
局部倍数相乘成“整个 Vulkan 已加速多少倍”。实际 GPU 输出验收与 CPU 开销
微基准分开保留。

| 阶段 | 实测与原目标 | 性能回退、未实现及范围 |
| --- | --- | --- |
| Phase 0 通用开销 | 8B native memset entry 1.849x Apple / 2.400x Linux；并非全部查询均 1.5–3x | Apple Context 0.962x、properties 0.902x、physical init 0.910x；波动/回退保留，不归因成单一原因。默认时钟已去除，计时诊断另有成本 |
| Phase 1 coherent | unchanged upload 12–15x、download 10.5–13.3x、dense download 4.5–4.9x | **20–40x 整体同步未达标**；内核计时不含 transport、guest 权限、scoping、GPU。shared/hardware 等不能跳页的 provider 仍比较字，不增普通写计数器 |
| Phase 2 索引/descriptor | lookup 4.1–4.2x；4096 资源交错 retain 72–78x；bind 1.6–3.0x；32 条更新 2.7–3.3x | 混合 descriptor copy 的 snapshot/index、不可变 sampler 源查找仍有临时分配或线性工作；这些单项没有建立完整 Zink/一般 descriptor mix/FPS 门槛 |
| Phase 3 tape | viewport 1.970x Apple / 1.700x Linux；每 publication Rust 分配 old fixed/new fixed/tape 为 131/3/0 | **所有命令零分配未实现**；复杂 barrier、dynamic rendering、sync2、query 等仍分配，driver C 分配不在计数器内。测例 tape 为 1024 条，变长大 payload 不保证每批千条 |
| Phase 4 submit/fence | 1024 roots submit 79.5x Apple / 14.1x Linux；32 次 no-fence submit 为 1 create/31 reset | 录制准入 +62%/+36%；单独 fence 池耗时不稳定，有更慢控制臂；解析/冷快照/不同 scope 合并仍分配。64 只限空闲池，WSI acquire backing 不能混用 |
| Phase 5 native continuation | 同候选二进制开关：Registry 1.067x/1.019x，Vulkan metadata 1.070x/1.077x（Apple/Linux） | **专门 JIT 五指令终端未实现**，原三 MOV JIT 块仍在；`<15ns` 调用往返目标和大幅整体 roundtrip 收益未建立，不把短 helper 本体耗时当完整往返 |

额外成本逐项保留：Phase 0 每 Registry +15368B，物理设备缓存约 7.5–9KiB；
诊断 entry Apple/Linux 约 50.51/57.97ns，相应默认路径约 25ns。等待退避在长等待
到达 1ms 前可能多出约六次早期 poll/nanosleep。Phase 1 导入 padding 对 16KiB
宿主的 4KiB requirement 可增加 12KiB native budget，净 RSS 取决于 driver 原池。
测试内可导入的 dedicated buffer 已覆盖，不把有 driver/嵌入 policy 限制的所有
buffer 宣称为“100% 永不回退”。

Phase 2 slab 每 live slot 16B、空闲索引 4B，retired slot 保留以避免 ABA；录制
索引最大约半载；descriptor 稠密槽约 16.5B/slot，dynamic range 16B/element。
128-record host envelope 约 9KiB 栈，write payload 1.5KiB；guest batch 增加
6912B。scratch 保留峰值。Phase 3 常用 CopyBuffer 栈约 3KiB；64KiB tape 是
惰性持有，首次增长仍分配；更宽 publication 可能延长 Context lease。
Phase 4 快照持有资源到物理完成，弱 key 留控制块而不留旧 GPU 字节，池保留
native fence。Phase 5 每次 RET completion 多一次执行取指，最多完成 32 次调用
才回已有控制检查；长 native 本体仍可能延长墙钟间隔，CPU 借用不跨 effects。

已修复/排除项也保留来源：Phase 1 serial revision 误用已通过普通写/部分页
回归修复；Phase 5 signal fixture 的竞态在旧版本也复现，测试改为显式 yield，
不加生产全局锁。原 native driver 测试并行 abort 在旧版本同样存在，正式 driver
用例串行通过；这不是所有 driver 并发用例都通过的声明。缺失 patched MoltenVK
造成调用数改变、遗漏 `TRAMES_JIT_STATS=1` 造成计数断言失败、错误 SDKROOT
等单独作为构建/测试设置问题，不能当成功性能样本。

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

### 各迭代回退边界

下面补充“关闭某开关”不能恢复的部分；完整选项名及作用域见上表，不把开关
回退、源码 revert 和性能回退混为一项。

| 迭代 | 可以配置回退 | 仍需源码回退/必须配对的内容 |
| --- | --- | --- |
| JIT 1 / Bias | 没有独立 Phase 1 总开关 | Session、bias 表、arena/links 和范围公式不随后续 region 开关消失；需要与所有依赖该 ABI 的后续阶段一起审查，不能只换机器码入口 |
| JIT 2 / 2.2 | `jit_stats`、`jit_cooperative` 分别控制诊断/额度 | 关闭 cooperative 不恢复 legacy ABI；恢复旧 ABI 要配对 emitter、trampoline、link class、cold continuation 和 consumer |
| JIT 3 + follow-up | 四个 region/group/index/alignment flags | 复用缓存、冷布局等内部组织不是独立四个源码快照；关闭区域仅选择其回退路径 |
| JIT 4 | `jit_shared_memory`、`jit_shared_batches` | 公共导出 API、所有权协议及后续内存消费者有依赖；不能通过关闭 batch 绕过 monitor/边界语义 |
| 解释器 1 | `interpreter_data_tlb` | 原 checked handlers 保留；shared/exclusive/写权限契约仍由统一内存模型决定 |
| 解释器 2 + reservation 修复 | `interpreter_cooperative` 只改变普通 worker 精确度 | 34 槽寄存器、紧凑行、tail ABI 没有完整开关；不可单独删除 reservation 正确性修复来做性能回退 |
| 解释器 3 / 4 | `interpreter_cached_extensions`、`interpreter_fusion` | 恢复原扩展/非融合准入，静态 dispatch 表和整个二进制布局并不恢复到历史版本 |
| Thunk/Vulkan 0 | 诊断、quiet unlock、guest reset/wait 分别可控 | validation/property/函数表缓存没有统一 Phase 0 开关；需源码 revert 才恢复其旧布局。host/guest 两侧配置不能混放 |
| Thunk/Vulkan 1 | imports、words、page skip 三个独立 host 变量 | serial revision 修正不是可选一致性策略；driver 不支持的导入仍回退，关 skip 不影响其必要通知 |
| Thunk/Vulkan 2 | object/retain/pool/slot/driver-batch 五个 host 变量 | `OBJECT_TABLE=tree`、`DESCRIPTOR_SLOTS=sparse` 也可选旧容器；guest 128 批/模板和 host capability 必须一起审查，不能仅换 wire 常量 |
| Thunk/Vulkan 3 | guest compact/tape 两变量 | 关闭恢复兼容 wire 路线，不能撤销 host parser/借用/冷热组织；源码恢复应同时处理 root `accelerator/vulkan`、构建清单与 Runtime |
| Thunk/Vulkan 4 | private fences、submission summaries | 仍遵守原物理完成生命周期；关闭不等于删除全部 holder、weak key 或新字段的占用 |
| Thunk/Vulkan 5 | `native_stub_fusion` | CPU fragment/RET 回到原边界，但关闭臂保留一个小 dispatch 分支，并不等于 pre-phase 二进制；已有 reservation/代码写语义继续有效 |
| 内存 0–5 | 六个 host 变量，见上表 | phase5 源码组织、phase2 signal 索引和 phase4 布局无运行时开关；完整阶段逆序回退，保持 DirectPage/JIT consumers 配对 |
| VFS | 尚无本轮开关实现 | 没有可声称验证过的 VFS 回退配置；下一轮实际实现、测量、记录 |

## 源码回退与阶段索引

先用单项开关做受控对照；需恢复整个实现时，在 `main` 做经过验证的 **revert**，
生成新 Runtime commit，并让 iPad/Mac/Linux/Android 配对更新 pin。保留发布历史，
不 reset/强推，不把不同阶段的 guest 能力/内存 API 消费者拆开发布。
回退有依赖的多阶段时按逆序进行；Memory 完整回退为 5→4→3→2→1→0。
Phase 5 本身只影响模块组织，可以单独 revert。下表用于定位，不是已执行的回退。
Thunk/Vulkan 的 guest ICD 在产品 root `accelerator/vulkan`，Runtime pin 本身不包含
这些 C 文件。恢复该部分需配对 root 的源码/guest 产物及对应 Runtime 协议，不能
只移动子模块指针。当前无回滚执行，也不为文档修订再次更换已验证的 Runtime pin。

| 阶段 | Runtime commit | 实现、数值、回退及原始证据 |
| --- | --- | --- |
| JIT 1 + Bias 修订 | `336f85dd` / `42adfc8f` | [Session](../../runtime/docs/validation/jit-phase1-session-20261129.md)、[范围公式](../../runtime/docs/validation/jit-bias-mask-20261129.md)、[产品 pin](jit-phase1-ipad-pin-20261129.md) |
| JIT 2 | `0aa4fc9e` | [resident ABI](../../runtime/docs/validation/jit-phase2-pinned-20261129.md)、[产品 pin](jit-phase2-ipad-pin-20261129.md) |
| JIT 2.2 | `b1c79a2f` | [额度修订](../../runtime/docs/validation/jit-cooperative-budget-20261129.md)、[产品 pin](jit-cooperative-ipad-pin-20261129.md) |
| JIT 3 / follow-up | `9cfb2efd` / `ba12cce7` | [区域](../../runtime/docs/validation/jit-regions-20261130.md)、[跟进](../../runtime/docs/validation/jit-regions-followup-20261130.md)、[初版 pin](jit-regions-ipad-pin-20261130.md)、[跟进 pin](jit-regions-followup-ipad-pin-20261130.md) |
| JIT 4 | `cc7a3203` | [共享页](../../runtime/docs/validation/jit-shared-pages-20261130.md)、[产品 pin](jit-phase4-product-pins-20261130.md) |
| 解释器 1 | `95e25657` | [软件 TLB](../../runtime/docs/validation/interpreter-data-tlb-20261130.md)、[产品 pin](interpreter-phase1-product-pins-20261130.md) |
| 解释器 2 / 修复 | `58659fb6` / `201b9419` | [紧凑 traces](../../runtime/docs/validation/interpreter-compact-traces-20261130.md)、[reservation 修复](../../runtime/docs/validation/interpreter-reservation-loans-20261130.md)、[阶段 pin](interpreter-phase2-product-pins-20261130.md)、[修复 pin](interpreter-reservation-pins-20261130.md) |
| 解释器 3 | `b96d04c7` | [扩展缓存](../../runtime/docs/validation/interpreter-cached-extensions-20261130.md)、[产品 pin](interpreter-phase3-product-pins-20261130.md) |
| 解释器 4 | `d4f5faf7` | [融合及整轮对照](../../runtime/docs/validation/interpreter-fusion-20261130.md)、[产品 pin](interpreter-phase4-product-pins-20261130.md) |
| Thunk/Vulkan 0 | `c6f77a7c` | [基线与调用开销](../../runtime/docs/validation/thunk-vulkan-phase0-20261130.md)、[产品 pin](thunk-vulkan-phase0-product-pins-20261130.md) |
| Thunk/Vulkan 1 | `676498e8` | [coherent 合并](../../runtime/docs/validation/thunk-vulkan-phase1-20261130.md)、[产品 pin](thunk-vulkan-phase1-product-pins-20261130.md) |
| Thunk/Vulkan 2 | `477d3a3d` | [对象与 descriptor 索引](../../runtime/docs/validation/thunk-vulkan-phase2-20261130.md)、[产品 pin](thunk-vulkan-phase2-product-pins-20261130.md) |
| Thunk/Vulkan 3 | `931ab973` | [紧凑 tape](../../runtime/docs/validation/thunk-vulkan-phase3-20261130.md)、[产品 pin](thunk-vulkan-phase3-product-pins-20261130.md) |
| Thunk/Vulkan 4 | `2b952132` | [fence 与提交快照](../../runtime/docs/validation/thunk-vulkan-phase4-20261130.md)、[产品 pin](thunk-vulkan-phase4-product-pins-20261130.md) |
| Thunk/Vulkan 5 | `20cb7ed2` | [native 连续执行](../../runtime/docs/validation/thunk-vulkan-phase5-20261130.md)、[产品 pin](thunk-vulkan-phase5-product-pins-20261130.md) |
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

### 全部迭代的验证范围与证据限制

| 子系统 | 已有验证证据 | 没有据此声称的结果 |
| --- | --- | --- |
| JIT | 原生 ABI canary、精确额度/异常/延迟 writeback、NZCV/向量、链接撤销、159 Linux differential；Apple 默认 154 differential 和 iOS 隔离检查；共享区域六例 TSan | TSan 构建关闭生成的 inline access，不是每条 JIT 指令都被 sanitizer 插桩；Apple 默认 JIT 包差分不代表在 iPad 上启用机器码 JIT；全套 1.30x 没过 |
| 解释器 | 两 provider、1–16 等精确额度矩阵、256KiB 小栈 600 万步、代码自修改、active reservation、frameless 整体汇编审计；真实 CoreMark/应用输出和四轮冻结比较 | 只对列出的 fast body 保证无栈，非所有指令/冷路径；在 Linux host product harness 的结果不代表物理 iPad/手机应用性能 |
| Thunk/Vulkan | 旧/新 ICD 协商回退；C serialization ASan/UBSan；原生 MoltenVK/lavapipe 用例；真实 Apple GPU 五种 compute/render 场景在 1/4 CPU 的字节/像素对照；生命周期/descriptor/pending/failure/unwind 覆盖 | 没有全面 FPS/Zink 应用基准；并行 driver harness 的既有失败仍在；driver C 分配与其他线程不在 Rust caller 分配计数内；微基准的倍数不能相乘 |
| 内存 | Apple 16KiB/Linux 4KiB；权限/COW/ZERO、EOF、epoch/TLB 生命周期、首 monitor/ABA、相邻区域、真实 native batch；86/96 默认/native TSan；最终四包与产品编译 | 不把常用 lookup 延迟当完整信号耗时；不把物理回收示例当干净安装 idle baseline；不是裸机 Linux 数值 |
| VFS | 本轮只有输入计划及所有者修订的文档记录 | 没有 Phase 0 基线、优化代码、性能通过或恢复/持久化新契约测试结果 |

各 phase 回执相邻 manifest 保存原始样本、失败/中间 cohort、脚本、源码与 ELF
指纹（早期个别被成功 retry 覆盖的 setup 日志在原回执中明确说明缺失，不补造）。
仅有本地冻结可执行文件的项，以已提交的 SHA-256 定位；没有把二进制本体都放进 Git。
本次补齐所有迭代资料只修改本文：复用已通过且源码未变的验证，核对引用和提交
身份，不重跑完整 CPU/GPU/网络测试，也不生成新的性能验收样本。

## 下一轮 VFS 的输入修订

下一轮从 Phase 0 的 metadata/小 I/O 基线开始，再推进逻辑 WAL、hostfs 查找、
buffer/path cache、锁和源码结构。原计划的 Strict 默认策略已被所有者指令覆盖：
**所有磁盘层的普通操作，包括 `DiskOptions::default()`，不得每次同步刷盘**。
采用 deferred persistence，显式 fsync/fdatasync/sync、checkpoint、compaction、
有序 shutdown 承担持久化边界；不保留 StrictPerOp 来迁就旧测试，应改测预期契约。
恢复兼容、WAL 格式/崩溃回放与这些边界需要下一轮实际实现和验证。

VFS 各 phase 的遗留范围明确如下，原计划数字全为**待测目标**，不是失败样本：

| Phase | 未实现/未验证内容 |
| --- | --- |
| 0 | M1–M5 基线和冻结比较工具；2 万文件盘上 metadata、热 stat、4KiB read/create、深层 hostfs syscall 计数 |
| 1 | 逻辑 WAL `TRMWAL02`、常驻 WAL FD、create FD 复用、所有层 deferred flush 与旧盘/旧 WAL 恢复兼容；M1 CPU 50–500x、>15000 ops/s 均未测 |
| 2 | 热 metadata 读锁、栈 CString、Linux openat2/ACL ctime 路径及权限边界；stat 2.5–4x、深层调用 -70% 均未测 |
| 3 | scratch 复用、同步文件任务免异步包装、path cache；4KiB read -20–35% 未测 |
| 4 | storage/hostfs 源码与锁粒度收口、全轮恢复/兼容及性能对照未做 |

交错录制/共享页继续优先复用和直接共享资源；不添加普通访存屏障、全局函数锁、
逐次全图扫描、新协调线程或忙等总线。本轮没有修改 VFS 源码，也没有运行 VFS
Phase 0 基线，避免把下一轮范围夹进内存交付。
