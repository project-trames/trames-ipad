# 下一轮六条性能主线：交付与遗留 — 更新至 2026-12-01

本轮输入为所有者的 `next-round-acceleration-plan.md`，按 VFS、内存、JIT、解释器、
Thunk/Vulkan、工程收口依次推进。每个子阶段独立验证、提交与配对 pin。
功能错误必须修复；性能未达标调查后记录并继续，保留优化开启。
Track 6 直接移除旧细粒度性能变量，不保留兼容别名。

| 主线 | 当前交付 | 尚未交付 |
| --- | --- | --- |
| VFS | Phase 0–3；延迟持久化、hostfs、读缓冲与同步完成，Runtime `0b7c1d8f` | Phase 4 纯拆分已通过双宿主类型检查 |
| 内存 | 本轮尚无新交付 | 稳定直读、分片锁、已证明 provider 的共享 raw 路径 |
| JIT | 本轮尚无新交付 | span 快检、扫描窗口、局部寄存器提升、共享 CFG |
| 解释器 | 本轮尚无新交付 | 热 handler 去泛型、checked 分派、合格共享数据借用 |
| Thunk/Vulkan | 本轮尚无新交付 | 录制、页级观察、专用 native terminal/continuation |
| 工程收口 | 本轮尚无新交付 | 算术审计与独立 A/B、粗配置替换、触及模块拆分 |

完整规则和输入指纹在 [Runtime 台账](../../runtime/docs/roadmap/next-round-acceleration-20261130.md)。
上一轮的数值、失败和回退证据保留在[全部迭代审计](acceleration-round-summary-20261130.md)，
不因新指标口径自动改写旧结论。

## VFS Phase 0 实测

Apple 16KiB 本地 APFS / Linux VM 4KiB 本地 ext4，生产基线 `2d81ac5f`。
四个独立进程重复每个固定工作量；初始化、校验、最终同步和清理不计时。

| 工作量 | Apple ops/s | Linux ops/s |
| --- | ---: | ---: |
| 2 万文件 + 5000 次创建/改名/删除 | 60.733 | 69.586 |
| 目录创建/删除 | 69.493 | 63.379 |
| hostfs 热 stat，1 worker | 130025 | 21281 |
| hostfs 热 stat，4 worker 总量 | 110133 | 31285 |
| 4KiB read / pread | 1821867 / 1894394 | 2049565 / 2011714 |
| 8 层目录 stat / open-close | 74015 / 33845 | 8674 / 6757 |

Apple 热 stat 四线程出现负扩展；Linux 单线程 stat 分配诊断为 179 次分配、
约 707KiB 累计请求字节/次。它是瞬时分配总量，不是 RSS，也不单凭计数认定原因。
两宿主 public read/pread 约 3.5 次分配/次；返回 owned Vec 的必要分配仍须区分。
这些是未来优化的基线，不是性能目标已通过。

Apple VFS 1310、Linux 1318 项通过，各两项原手动忽略；严格基准 Clippy 和 release
构建通过。Apple 沙箱网络/时钟失败项原样重跑通过；Linux 共享卷 chmod fixture
失败后，原二进制在 ext4 全部通过。失败和重试均保留，不以修改生产锁规避。

[详细基线与原始回执](../../runtime/docs/validation/vfs-phase0-20261130.md)及
[配对产品 pin](vfs-phase0-product-pins-20261130.md)。本阶段生产代码未变，复用上一轮
产品/iOS 编译结果；没有 app 安装或发版。

## VFS Phase 1 交付（2026-12-01）

普通磁盘操作默认不逐次刷盘，覆盖私有盘和 overlay 上层；没有 StrictPerOp。
逻辑 WAL、常驻日志 FD、创建 FD 复用、已覆盖序号、失败回滚/停止写入、延迟对象回收、
关闭与显式同步边界，以及绑定文件内容的能力侧文件已交付。独立 Swift 读取器同步更新。

四组交错 P0/P1 进程中，M1 Apple **59 -> 39,161 ops/s（661×）**，Linux
**71 -> 115,184 ops/s（1615×）**。M4 为 23,766 / 99,689 ops/s。
Apple 1320 / Linux 1328 项功能通过，各两项原手动忽略；Swift 402 例、四端产品及
设备/模拟器构建检查通过。没有安装新 App 或进行真实断电验收。

遗留不能被大幅加速掩盖：Apple 私有盘 stat 正式中位数慢 **9.0%**，补充四个独立
候选进程后仍未定位原因，保留开启并继续调查。M1 峰值进程 RSS Apple 增 **7.66MiB**，
Linux 减 **2.59MiB**；它不是单个镜像结构的 live heap 统计。边界诊断中，写入 8MiB
后的全量同步 Apple / Linux 仍需 **293 / 1397ms**，普通操作计时不含这些成本。
旧盘可导入，新格式不能仅靠回退旧代码降级；回退必须保留延迟策略和兼容读取器。

[详细回执与负面记录](../../runtime/docs/validation/vfs-phase1-20261130.md)及
[四端配对 pin / 构建证据](vfs-phase1-product-pins-20261130.md)。
Phase 2 预备源码与 Phase 1 冻结测量分离，没有混入已测交付。

## 尚未通过与回退边界

- Phase 1 已实现私有盘/上层的普通延迟刷盘；完整同步仍扫描所有受纳文件，目录回收、
  冷路径全量比较、镜像驻留和绑定能力摘要都有成本，详见回执。
- Phase 1 的序号、读取器兼容、旧盘导入、失败回滚和回退限制已验证归档；真实断电和
  物理设备性能仍未验证。Phase 2 的 hostfs / ACL 成本和 Phase 3 的 read 分配尚待优化。
- 日志不完整帧、原子性、共享 raw/原子互操作、准确页观察和 native effects 不能靠
  乐观假设放行。没有覆盖的 provider 保留原路径并列为未实现，避免普通访存额外税。
- 原 JIT 双峰物理原因未证实；新中性微基准和 B5 查找新指标单列，历史结果继续可查。
- 回退 Phase 0 仅需主线 revert 基准/登记/文档并配对 pin，不改变任何磁盘格式。
  后续算法回退和配置迁移在对应子阶段补充；本轮尚未删除旧变量。

## VFS Phase 2 交付

hostfs 热查询保持未变的命名空间代次，减少共享写锁、重复名字分配、FD/stat 查询。
Linux openat2 和小缓冲 ACL 读取已启用。正式中位数单线程 stat：Apple
128014 -> 137448 ops/s（1.074×，**未达到 3×**），Linux 21715 -> 69089（3.182×）。
四线程总吞吐提升 1.573× / 4.461×，已经正向扩展，但仍不线性。深目录 stat/open
Apple 1.100×/1.075×，Linux 4.425×/4.755×。两宿主每次 stat 分配降至 23 次、426 字节。

Apple 私盘 read/pread 正式样本慢 2.6% / 5.5%，随后独立四轮交错控制为
1.017×/1.008×，没有复现；两组均保留，不能据此删除正式负面结果或认定物理原因。
首轮 Linux 与 syscall 诊断重叠，整轮剔除但留存，补跑后正式仍为四轮、顺序平衡。
初始完整库回归 1321/1330 项，最终 hostfs 默认与关闭各 43/52 项、严格 lint、
四端编译及 iOS 设备/模拟器目标通过；没有 App 安装。未变 Swift 证据复用 Phase 1。

未实现无条件 ctime ACL 缓存；保留新鲜权限观察，不添加普通写计数器。
每个闲置 worker 最多可保留 16 个 metadata FD 与 grant root；M2 峰值进程 RSS
Apple +0.094MiB，Linux 近似不变。回退本阶段不改变格式，必须保留 Phase 1 延迟策略。
[完整数值、失败、成本、回退与未实现项](../../runtime/docs/validation/vfs-phase2-20261130.md)，
[产品配对证据](vfs-phase2-product-pins-20261130.md)。

## VFS Phase 3 交付

原读请求持有可复用输出跨等待/copyout，普通 position 内联；同步就绪工作直接完成，
实际等待保留原请求。pread 原 OFD 的保留错误由回归发现并修复，不能提前释放文件锁。

1.5× 目标未达到：guest direct read Apple / Linux 为 1.072× / 1.025×，pread
1.012× / 0.998×；原 owned-Vec M3 约持平，Apple read 慢 1.5%。每次输出少一次分配
及 4096 字节请求，普通 read 再少一个 16 字节 position Box；4MiB 工作集仍大于原
256 页缓存，剩余约 1.5 次分配/操作。闲置 worker 额外缓存最多 64KiB，活动输出另计。

Apple VFS 1323 项通过、2 项原忽略；Linux 最终全量进程 1331 通过、1 次 store 重开
EBUSY、2 忽略，原样单项及十个相同 ELF 独立进程均通过。原因未定，保留到主线边界，
没有生产重试。两端 direct 各 410 项、关闭模式 8+2 项、strict lint 和四端/iOS 检查通过。
正式 Apple M4 慢 7.0%，独立四轮控制反为 1.044×，不复现；私盘 stat 正式慢 3.2%，
这些均保留，不用补充样本替换正式结果。保持优化开启并继续下一阶段。

[完整回执、失败、成本、未实现和回退](../../runtime/docs/validation/vfs-phase3-20261130.md)，
[四端配对](vfs-phase3-product-pins-20261130.md)。Phase 4 仅移动正文，已核对 5135 行
的完整片段等价；lib.rs 由 6847 行降至 1718 行，后续验证和交付独立进行。
