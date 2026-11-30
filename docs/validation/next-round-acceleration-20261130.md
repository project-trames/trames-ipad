# 下一轮六条性能主线：交付与遗留 — 2026-11-30

本轮输入为所有者的 `next-round-acceleration-plan.md`，按 VFS、内存、JIT、解释器、
Thunk/Vulkan、工程收口依次推进。每个子阶段独立验证、提交与配对 pin。
功能错误必须修复；性能未达标调查后记录并继续，保留优化开启。
Track 6 直接移除旧细粒度性能变量，不保留兼容别名。

| 主线 | 当前交付 | 尚未交付 |
| --- | --- | --- |
| VFS | Phase 0，Runtime `5dbe21a9`，基准与四轮数据 | Phase 1 逻辑 WAL/延迟持久化正在实现；Phase 2–4 待推进 |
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

## 尚未通过与回退边界

- Phase 0 只增加手工基准，不改变生产持久化；普通操作不逐次刷盘的目标尚未交付。
  后续必须覆盖全部磁盘层、显式同步和有序关闭，不保留 StrictPerOp。
- 逻辑 WAL 必须保存 checkpoint 覆盖序号并同步更新独立 Swift File Provider 读取器。
  新格式迁移、旧镜像兼容、失败回滚和旧 Runtime 的回退限制需随 Phase 1 验证交付。
- 日志不完整帧、原子性、共享 raw/原子互操作、准确页观察和 native effects 不能靠
  乐观假设放行。没有覆盖的 provider 保留原路径并列为未实现，避免普通访存额外税。
- 原 JIT 双峰物理原因未证实；新中性微基准和 B5 查找新指标单列，历史结果继续可查。
- 回退 Phase 0 仅需主线 revert 基准/登记/文档并配对 pin，不改变任何磁盘格式。
  后续算法回退和配置迁移在对应子阶段补充；本轮尚未删除旧变量。
