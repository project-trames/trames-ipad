# 下一轮性能计划：交付和遗留索引

> 2026-12-01：此前四项开放机制已补齐；当前状态、适用范围、性能负结果与剩余验证失败见[补齐回执](four-gaps-20261201.md)。以下保留当时的完整记录。

六条主线已按子阶段完成这一轮的实现、验证或可行性审计，并发布到main。
**部分提案没有实现，部分性能门槛没有达到，不能称为全目标通过。**
当前Runtime为`8f773d25de071211d736033e10e57dbf2641918c`，四产品已配对该版本。

完整的全部phase、回退、未实现、未达标、开销、原始回执和下一轮缺口见
[最终六主线矩阵](../../runtime/docs/validation/next-round-outcome-20261130.md)。
[逐阶段台账](next-round-acceleration-20261130.md)保留过程与输入指纹；
[上一轮所有迭代快照](acceleration-round-summary-20261130.md)继续保留旧数字与失败。

本轮落地包括VFS逻辑WAL和普通延迟持久化、稳定RAM行与stripe、JIT页内窗口/冷寄存器/
共享CFG、解释器公共handler与checked回调、Vulkan延迟录制与相等staging优化、native前缀
终端/RET缓存，以及17个细开关移除和五个大文件的渐进拆分。

最近对应回执：VFS元数据661×/1615×；enabled native往返组件1.068–1.125×；最终解释器
.text增量Apple51,744B、Linux51,280B，通过<64KiB，尚未到<50KiB。
不同阶段基线不相乘。JIT最近大包gzip2.622×native，未到1.70；解释器最近完整应用回执
11.286×native，未到8.5–9.5；这些应用计时不是本次结构拆分后全部重跑的矩阵。

关键开放项是：无租约共享零RMW、可靠O(1)页脏token、no-exit native/IBTC continuation、
全局overflow-checks关闭及其独立A/B；相关前置证明未闭合，源码保持原有相应边界。
Apple hostfs、小I/O、部分共享/checked单元、Vulkan录制+5%和submit50×门槛也仍有缺口。
最新6B四轮112进程保留Apple原始B3四worker吞吐−9.77%、GuardedB2−6.19%、空录制等
负结果，未用有利重跑替换，也未将原因归结为尚未证实的硬件机制。

[当前配置迁移与回退限制](../../runtime/docs/architecture/acceleration-configuration.md)：
17个旧细变量立即移除、无别名；保留CPU环境`[flags]`和诊断。Memory/Vulkan/VFS粗开关
是宿主进程范围，尚未提供这三个子系统的逐VM manifest flags。普通磁盘操作不逐次fsync；
回退不得恢复StrictPerOp，也不能直接用旧WAL reader/writer打开新v5/WAL02存储。

语义阶段已做Apple/Linux定向回归、四轮交错与四产品/iOS编译检查；6C只有测试结构变化，
以主体哈希、编译和定向测试验证并复用未变生产检查。571项conformance命名空间保留；
memory严格全目标lint不再保留历史例外。MacHVF/LinuxKVM检查不等于软件CPU性能验收，
Apple没有原生JIT速度数据，Linux是现有Lima VM，没有新真机安装或设备性能验收。

## 最终配对pin提交

| 仓库 | 配对提交 |
| --- | --- |
| trames | `75423159c8dd2f34d85f57cb419e7917e42b811d` |
| trames-mac | `9fe898cfa5c64a6245472434cd51c9f6865125dc` |
| trames-linux | `1607dc40e0bee492af703f4ad85e5c554f6043c7` |
| trames-android | `39152fe71008b17b77cd37fabf2aa377a953942a` |

上表记录Runtime pin提交；本索引后续仅文档提交不改变这些源码配对关系。
原有CLI子模块差异及Mac未跟踪.DS_Store未纳入本轮提交。
