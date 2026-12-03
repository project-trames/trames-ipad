# Vulkan Context 设备并发修复，2026-12-03

已将进程 Context 的全局原生调用锁拆到完整的原始 instance/device 对象图。不同设备可以在各自 guest worker 上同时执行，包括同一个 instance 创建的多个 device。没有增加协调线程、资源服务线程或轮询总线。

实现提交：Runtime `368d8b5bfbc6d44658bed0418737fdd7d582d8a9`；最终引用 `60bfa66607cb23645c021eb21e8bba6a15022501`（后者只修正文档链接）。基线 Runtime `6b8513b4be78e12df8f165bf5602c85072e3544b`。Mac 基线产品 `102f5ab5aefa5993d70ccdceaf9076a703cb43c4`，Linux `3f2499d4bc083c72d3b125a9256243759204fede`；沿用上一轮已验证的 HVF/KVM 短调用优化。

[汇总数据](vulkan-context-20261203/summary.json) / [原始证据](vulkan-context-20261203/evidence.tar.gz) / [所有权与生命周期设计](../../runtime/docs/architecture/vulkan-context.md)。证据包包含逐文件 SHA-256 manifest，生成后回读全部核验。

## 改动与边界

- `PreparedCall` 通过原有 CpuMemory 读取一次参数快照，同一组值用于路由、Wayland 身份解析和调用，避免 guest 并发改写参数后跨对象图执行。默认设备借用 Context，避免每次 Arc 增减；其它设备只短暂读取路由表，然后持有原对象图能力。
- 每个完整 Backend 对象图保留原先的互斥访问、Readiness 和退役逻辑。内部 Rc/RefCell 不跨图共享，`OwnedBackend: Send` 仍只允许整体移动；未给普通 Object 添加 Send/Sync。跨图 surface 由 Rc 改为 Arc，并以编译期约束检查共享能力的 Send+Sync。
- 次设备创建 swapchain 时短暂借用原 surface，释放原图后才获取 device lease。已接受的调用和 swapchain 持有原生 Arc；原 surface ID 删除不销毁仍在使用的对象。多个图不持有同一个非线程安全 Rc。
- Session 按实际设备和必要 surface 的可用性订阅、重试、停放；poll/cancel/retire 和显示暂停也按所属对象图处理。创建与关闭的交错由已有退役回调及关闭/发布握手覆盖。
- **同设备的多个 command pool/queue 仍共享设备锁**。它们的 Rc 资源依赖和可变状态尚未拆开，本次不声称解决通常单设备应用的多线程录制扩展性。下一步若继续优化，应单独拆 command-pool/recording 与共享 resource 生命周期，不能直接删锁。

## 环境与方法

Apple Silicon M6，真实 HVF，静态 MoltenVK archive SHA-256 `19af541895294a9e1413171a314c6afebeb0faebfd9ee2be0979f6ae4264220b`。Linux 为 AArch64 Lima/VZ 嵌套 KVM，4 KiB host pages、内核 `7.0.0-44-generic`、Lavapipe；Linux 绝对延迟不代表裸机 KVM，也不代表真实独显驱动。

使用 `tests/performance/hardware-boundary.{py,rs}` 与 `hardware-boundary-measure.py`。基线/候选使用相同扩展后的 harness 和依赖版本；仅基线通过 `--vulkan` 指向从精确基线 commit 提取的 Vulkan crate，manifest 中的 workspace 字段展开为相同值、路径改为同一套未变依赖。两个 harness 的 Cargo.lock 和构建脚本在证据中。候选源文件散列已与 Mac 工作副本、Linux 构建 snapshot 逐项核对。

先构建冻结产物，再运行 4 轮交错基线/候选，每进程 1 次预热、5 次计时；取进程中位数，再取轮次中位数。测量时没有并行构建/测试。

- `context`：每线程 262,144 条 viewport 命令，batch 1/64/1024，1/2/4 线程；初始化/销毁排除在计时外，真实 native 驱动录制。`shared` 为同 Context 不同 instance/device，`devices` 为同 instance 不同 device，`separate` 为各线程独立 Context 对照，`pools` 为同 device 不同 command pool 对照。
- 并发指标是 **aggregate 等效 ns/flush = 最长 worker 的区间耗时 / 所有 worker 的调用总数**，不是严格同步的 wall-clock 单次延迟。它隔离宿主 Context/驱动录制，不含 HVF/KVM 退出、guest ICD 序列化、GPU 执行或 FPS。
- `gpu-boundary`：真实 HVF/KVM 单线程 guest 边界、native 授权、Context、Vulkan metadata/tape；Linux 分 SMCCC/MMIO 并固定 CPU 2。其余 Context 并发实验不固定单 CPU。
- 复现：生成/构建/冻结 `OUT/{apple,linux}-{base,candidate}`，运行 `python3 tests/performance/hardware-boundary-measure.py OUT apple context`，边界改第三参数为 `gpu-boundary`；Linux 改平台为 `linux`。具体命令、原始输出、源文件与产物散列在证据中。

## 并发结果

下面 batch 固定为 64，列出 1/4 线程。完整矩阵见 summary.json。

### Apple / MoltenVK

| 路径 | 基线 ns | 候选 ns | 基线/候选 |
| --- | ---: | ---: | ---: |
| context-shared / 1线程 | 1800.23 | 1812.17 | 0.993× |
| context-shared / 4线程 | 2784.31 | 611.54 | 4.553× |
| context-separate / 1线程 | 1796.02 | 1797.88 | 0.999× |
| context-separate / 4线程 | 595.36 | 604.29 | 0.985× |
| context-devices / 1线程 | 1793.41 | 1822.64 | 0.984× |
| context-devices / 4线程 | 2772.41 | 621.29 | 4.462× |
| context-pools / 1线程 | 1796.48 | 1799.94 | 0.998× |
| context-pools / 4线程 | 2774.33 | 2804.46 | 0.989× |

### Linux / Lavapipe

| 路径 | 基线 ns | 候选 ns | 基线/候选 |
| --- | ---: | ---: | ---: |
| context-shared / 1线程 | 3068.02 | 2921.12 | 1.050× |
| context-shared / 4线程 | 3987.24 | 1023.46 | 3.896× |
| context-separate / 1线程 | 2865.06 | 2848.24 | 1.006× |
| context-separate / 4线程 | 997.64 | 1019.49 | 0.979× |
| context-devices / 1线程 | 2840.46 | 2850.27 | 0.997× |
| context-devices / 4线程 | 4001.52 | 1114.18 | 3.591× |
| context-pools / 1线程 | 2983.83 | 2841.47 | 1.050× |
| context-pools / 4线程 | 3986.13 | 4026.46 | 0.990× |

4 线程同 instance 多设备由 Apple 2772.41 → 621.29 ns（4.46×）、Linux 4001.52 → 1114.18 ns（3.59×）。独立 Context 的 batch-64 对照基本持平，同设备 pools 没有稳定收益。这说明收益来自取消不同设备间的额外串行化，不能外推为游戏或渲染器整体加速。

极小调用存在代价：Linux 1 线程 batch-1 host 对照由约 74–76 ns 增至约 91–92 ns；同设备 4 线程 pools batch-1 从 209.03 → 273.60 ns（约 +31%），其绝对差约 65 ns/flush。新增参数准备和 admission 记账对这种纯极短锁竞争控制可见；batch-64 同设备对照约 +1%。这些退化保留在完整矩阵，没有把结构改进当作所有负载的性能提升。

## 实际硬件调用边界

### Apple HVF

| 路径 | 基线 ns | 候选 ns | 基线/候选 |
| --- | ---: | ---: | ---: |
| metadata ×1 / host | 911.85 | 934.32 | 0.976× |
| tape ×1 / host | 935.43 | 952.38 | 0.982× |
| tape ×16 / host | 1356.69 | 1368.86 | 0.991× |
| tape ×64 / host | 2707.68 | 2698.57 | 1.003× |
| tape ×256 / host | 7865.88 | 7906.91 | 0.995× |
| tape ×1024 / host | 29779.62 | 29478.20 | 1.010× |

metadata 增加约 22.5 ns（2.5%），tape ×1 约 17 ns（1.8%）；更大 batch 大致持平。当前保留设备并发能力及其少量短调用成本，未宣称单线程 native 更快。

### Linux 嵌套 KVM

| 路径 | 基线 ns | 候选 ns | 基线/候选 |
| --- | ---: | ---: | ---: |
| metadata ×1 / smccc | 36829.11 | 36895.81 | 0.998× |
| metadata ×1 / mmio | 47123.59 | 47187.88 | 0.999× |
| tape ×1 / smccc | 37512.16 | 37627.56 | 0.997× |
| tape ×1 / mmio | 47488.93 | 47535.18 | 0.999× |
| tape ×16 / smccc | 38591.14 | 38152.54 | 1.011× |
| tape ×16 / mmio | 48704.12 | 48881.16 | 0.996× |
| tape ×64 / smccc | 41018.97 | 41221.45 | 0.995× |
| tape ×64 / mmio | 51460.11 | 51201.65 | 1.005× |
| tape ×256 / smccc | 49299.45 | 49042.29 | 1.005× |
| tape ×256 / mmio | 58829.13 | 59202.51 | 0.994× |
| tape ×1024 / smccc | 78140.77 | 78582.85 | 0.994× |
| tape ×1024 / mmio | 89615.45 | 89263.90 | 1.004× |

两种 transport 基本持平；本轮变化远小于嵌套退出的绝对成本。没有重跑或修改与本轮无关的 syscall/getpid/gzip；上一轮的验证按源码未变复用。

## 正确性与构建

- Apple Vulkan 初次全套 114/114，加新增通用退役测试 1/1；最终借用优化后重跑受影响 Context 12/12、surface 1/1、completion wake 1/1。按未改测试复用规则，总覆盖 115 项通过。
- Linux 初次 99 项通过，新增 pending-job 测试错误地假定 Linux 也有 MoltenVK completion observer，1 项失败。确认现有实现 `available() = cfg!(trames_moltenvk)`，将该测试限制到对应平台，另补跨平台 busy-child 退役测试通过；最终 Context 11/11。按未改测试复用，总覆盖 100 项通过。Linux completion observer 本轮仍未实现，初始失败日志保留。
- Interpreter Session GPU conformance：16 passed，1 个手工 timing test ignored；覆盖 worker 停放、取消、native peer 执行和新调用 API。
- 新增 `tests/fixtures/vulkan-concurrent.c`：同 instance，1 device/1 thread、4 devices/4 threads、1 device/4 pools；每线程 16 轮 × 64 次 fill，fence 后映射读回逐轮断言。共享 queue 提交按 Vulkan 要求外部同步，command recording 在 queue 锁外。原版 Linux native Vulkan 三种配置全部通过。
- 完整产品 GPU：Apple HVF 20/20；Linux SMCCC/MMIO 40/40。分别用 1/4 execution slots，基线/候选并发 fixture，以及候选 compute、coherent memory、batch-template、headless render。全部 36 个并发 fixture 输出逐字节匹配原版 native oracle，非仅与旧 Trames 互相比对。该组是正确性测试，进程 wall time 不作为提速指标。
- 两平台 release 产品构建通过。`cargo clippy --release --offline -p trames-vulkan -p trames-session --all-targets -- -D warnings -A clippy::too_many_arguments` 均通过；唯一显式豁免为未修改的 `worker_syscalls.rs::sleep_wait` 的 8 参数原有 lint，供应商 smoltcp 警告不变。
- `cargo fmt --all -- --check`、两仓 diff whitespace 检查和 `runtime/scripts/check-execution-boundaries.py` 通过。初始基线 manifest 配置错误导致的拒绝构建日志保留；测量使用修正后成功构建的冻结产物。

测量产品是在最终源码、旧嵌入 Runtime revision 元数据下冻结，散列见 summary；随后同步四产品引用。版本元数据更新后的构建与版本冒烟另行记录，不把它们误称为已经重新测量的二进制。Android 只有 Runtime pin 更新；没有新 APK/IPA 安装、发布或移动端性能验收。

## 配对引用交付

Mac 与 Linux 的最终引用 release 构建均通过；签名后的 Mac `--version` 和 Linux `doctor --json --require-kvm` 报告同一个 Runtime `60bfa66607cb23645c021eb21e8bba6a15022501`，Linux doctor 无问题。最终二进制单独记录散列，未替换用于测量的冻结产物。

- trames-mac: `e7db24b33e239fde750df028837ed41d839a6d47`
- trames-linux: `db3856808df0f7989df70a6a17873c13c34e77e8`
- trames-android: `1f870b6e95252cd3fa29f56ecd5f8ba0a01844e0`
- iPad：本报告所在提交同时更新 runtime gitlink 与 runtime-version.json。
