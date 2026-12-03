# Vulkan 并行录制与 KVM native quantum，2026-12-03

在上一轮设备级 Context 拆分上，完成同设备不同 command pool 的并行录制、tape 内重复查找消除，以及 KVM native handoff 的 quantum timer 复用。原生函数继续在 guest worker 执行，没有新增协调线程、资源服务线程或轮询总线。

实现 Runtime `0468a2e2354343dac94cf69094420223d363e273`。基线 Runtime `60bfa66607cb23645c021eb21e8bba6a15022501`，Mac `e7db24b33e239fde750df028837ed41d839a6d47`，Linux `db3856808df0f7989df70a6a17873c13c34e77e8`。[完整矩阵](vulkan-recording-20261203/summary.json)、[原始证据](vulkan-recording-20261203/evidence.tar.gz)、[所有权设计](../../runtime/docs/architecture/vulkan-context.md)。

## 实现与边界

- 每个 device arena 使用读写 lease。录制取得 arena 读 lease 和原始 command pool 的独占 lease；创建、删除、reset、descriptor update、submit、退役仍取得写 lease。不同 pool 可以并行；同一个 pool 保留 Vulkan 外部同步边界。
- 对象依赖改用 Arc；command 自身状态继续使用局部 RefCell。共享资源的借用计数用 relaxed 原子表示，数据次序复用 arena 读写锁。共享 descriptor pool 的录制成员表使用对象级 mutex。普通 Object 和 ObjectCell 没有独立 Send/Sync；只有私有 OwnedBackend envelope 的 unsafe Send/Sync，条件是共享入口仅经过受审计的 Recorder，不让借用逃逸。模块内 `arc_with_non_send_sync` 豁免专门记录此契约。
- tape/legacy batch 保留一次完整快照和 preflight，每帧借用同一个已解析 command capability，复用 pool 私有 scratch。原有资源、状态、内存权限检查不删除。含 secondary ExecuteCommands 的整包在产生效果前回退到独占路径；失败不会重放已经执行的命令。
- EndCommandBuffer 只结束自身录制，不再顺便回收无关 submission；它不是 GPU completion 观察点。submit、资源和 query 控制路径继续 collect。secondary observation 保留 collect 和独占边界。
- Session 在 busy 时订阅原有 readiness、重试、停放。pool 未释放的失败 try-lock 不发 unlock 通知，避免订阅后的自唤醒忙循环。host `TRAMES_VULKAN_TRACE` 和 acceleration rollback 使用原独占路径。
- KVM 在同一 worker assignment 的原始 native HLT/SVC handoff 间复用 deadline；host native 工作消耗同一 quantum。更短请求缩短 deadline，已过期则先 Yield，fault、非 handoff、assignment 结束清除 guard。native 授权和原始 guest 指令均保持不变。
- guest ICD 新增默认关闭的 `TRAMES_VULKAN_FLUSH_TRACE`，按非空 flush 输出原因、命令数和字节数。它只提供证据，没有修改批处理阈值或 flush 策略。

## 测量方法

Apple Silicon M6 / HVF / 静态 MoltenVK，archive SHA-256 `19af541895294a9e1413171a314c6afebeb0faebfd9ee2be0979f6ae4264220b`。Linux 是 AArch64 Lima/VZ 嵌套 KVM，4 KiB page，内核 `7.0.0-44-generic`，Lavapipe。Linux 延迟不能外推裸机 KVM，Lavapipe 不能代表独显。

固定基线和候选二进制后，顺序运行 Apple/Linux，测量期间不并行构建或测试。4 轮交错 arm，每进程 1 次预热、5 次采样；先取进程中位数，再取轮次中位数。

- host context：每线程 262,144 条 viewport 命令，batch 1/64/1024，1/2/4 线程。shared 为同 Context 不同 instance/device；devices 为同 instance 不同 device；separate 为各线程独立 Context；pools 为同 device 不同 command pool。
- 并发指标为最长 worker 区间 / 所有 worker 调用数，即 aggregate 等效 ns/flush，不是严格同步的单调用 wall latency；不含 guest exit、ICD 序列化、GPU 执行或 FPS。
- gpu-boundary：真实 HVF/KVM guest exit、native 授权、Context 和 Vulkan metadata/tape。Linux SMCCC/MMIO 分开并固定 CPU 2。候选包含本轮完整实现。
- timer-only：两个相同 phase-1 Vulkan 借用优化产物，只差 KVM timer 复用，单独归因。早期 timer 记录曾短暂重叠一次 cargo check，保留作探索记录；结论仅使用后续无构建干扰的 timer-final。
- 复现使用 `tests/performance/hardware-boundary-measure.py OUT apple context`；边界第三参数为 `gpu-boundary`，timer 为 `boundary`，Linux 平台参数为 `linux`。源文件、manifest、锁文件、原始输出、命令和二进制散列随证据保存。

## 录制与硬件边界结果

同设备 command pool，aggregate 等效 ns/flush：

| 宿主 | batch | 线程 | 基线 ns | 候选 ns | 基线/候选 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Apple | 1 | 1 | 75.10 | 52.77 | 1.423× |
| Apple | 64 | 1 | 1808.14 | 1692.58 | 1.068× |
| Apple | 1024 | 1 | 28302.57 | 27191.24 | 1.041× |
| Apple | 1 | 4 | 338.04 | 99.68 | 3.391× |
| Apple | 64 | 4 | 2788.14 | 586.28 | 4.756× |
| Apple | 1024 | 4 | 29996.66 | 9134.73 | 3.284× |
| Linux | 1 | 1 | 94.46 | 70.37 | 1.342× |
| Linux | 64 | 1 | 2865.33 | 2733.69 | 1.048× |
| Linux | 1024 | 1 | 44818.76 | 45301.02 | 0.989× |
| Linux | 1 | 4 | 273.20 | 70.81 | 3.858× |
| Linux | 64 | 4 | 4129.34 | 1059.83 | 3.896× |
| Linux | 1024 | 4 | 50250.24 | 16823.46 | 2.987× |

四 pool、batch 64 的收益为 Apple 4.756×、Linux 3.896×，达到独立录制的量级。单线程 batch 64 的 speedup 为 1.068×/1.048×，Linux 单线程 batch 1024 约慢 1.1%。极小的既有跨设备并行对照也有代价：四线程 shared / batch 1，Apple 52.72 → 61.41 ns（+16.5%，绝对 +8.69 ns），Linux 42.04 → 45.80 ns（+8.9%，绝对 +3.76 ns）。完整矩阵保留这些退化。

分阶段的 borrow-only 对照也保留在 summary：Apple 单线程 batch 64 的四种 host 模式约 1.014–1.041×；Linux 收益较小且波动。这一阶段只说明减少重复查找的局部效果，不与最后的并发收益相乘。

Apple 真实 HVF 边界的 metadata 905.87 → 913.26 ns（约 +0.8%）；tape batch 1/16/64/256/1024 的 speedup 为 1.026/1.022/1.022/1.037/1.034×。这比 host 并行录制收益小得多，符合边界退出成本仍然存在的事实。

## KVM timer 独立归因

相同 phase-1 Vulkan 实现，仅改变 KVM timer；单位 ns/真实 guest 往返：

| Transport | 路径 | 基线 ns | 候选 ns | 基线/候选 |
| --- | --- | ---: | ---: | ---: |
| smccc | svc | 34235.17 | 34234.22 | 1.000× |
| mmio | svc | 44265.07 | 44308.98 | 0.999× |
| smccc | hlt | 35974.24 | 34403.99 | 1.046× |
| mmio | hlt | 45762.17 | 44300.00 | 1.033× |
| smccc | metadata | 36117.58 | 34598.21 | 1.044× |
| mmio | metadata | 46067.44 | 44451.05 | 1.036× |

native HLT 减少 SMCCC 1.570 µs、MMIO 1.462 µs；SVC 对照基本不变。SVC lane 是模拟返回，未执行完整 Linux syscall 语义，不把它称为 getpid 性能。完整候选相对原始基线的 Vulkan metadata/tape 边界 speedup 约 1.035–1.053×，完整 batch/transport 矩阵见 summary。

## Flush 证据

最终候选的产品用例中，Apple 330 次非空 flush / 19,284 条命令，Linux 660 次 / 38,568 条命令，全部原因均为 `end`。每批命令数为 66、6、10；没有看到容量耗尽或控制调用导致的额外拆批。范围仅限本轮 compute/render/concurrent fixture，不能推断实际游戏没有额外 flush。本轮不调整阈值；真实工作负载可启用诊断再决定。

## 正确性与构建

- 最终生产源码 Apple Vulkan 119 项、Linux 104 项全部通过；随后仅增加共享 descriptor pool 回归，两平台各 1 项通过，合计覆盖 120/105。新增测试覆盖同设备不同 pool 真正并发、同 pool busy 不自唤醒、共享 buffer 删除 ID 后依赖保活并完成 GPU 读回、tape/legacy 两协议，以及共享 descriptor interests 在逐个 reset 后释放。
- ObjectCell 测试覆盖借用冲突不破坏原 guard，以及 arena 有序的并行共享读。两个平台的原驱动测试保留；没有把一次运行成功当作 unsafe 契约的证明，契约详见所有权文档。
- Session GPU conformance 16 passed，1 个手工计时项 ignored。KVM SMCCC/MMIO 各 38/38，包含 native/SVC 交替、缩短 deadline、host 耗时、到期 Yield、fault 清理和 guest 指令未改写。
- 关闭 tape 的 legacy batch 产品补验：Apple 6/6、Linux 12/12；每个非空 flush 均核实 tape=0，6 个并发输出匹配 native oracle。该模式观察到预期的 64-record 容量 flush 与 immediate End flush，没有据此改变旧协议阈值。
- Apple HVF 产品 GPU 20/20，Linux 两 transport 40/40。1/4 execution slots；并发录制、compute、coherent、batch-template、headless render。36 个并发输出逐字节匹配原版 native oracle；此组耗时仅作正确性记录。
- Apple/Linux release 产品与 harness 构建通过。Vulkan/Session all-target clippy 通过；显式保留原有 `too_many_arguments` 豁免，vendor smoltcp 警告未改。KVM Linux all-target clippy 和 Apple cfg check 通过。
- 初始共享 buffer 测试误用 query 操作码导致 Unmapped(0)，修正 fixture 为 destroy 后通过；初始 harness workspace 路径冲突和一次 clippy package 选择错误均是构建配置失败，修正后才冻结产物。最终 Apple 产品首次在受限 sandbox 下无法创建 Vulkan instance，取得宿主 GPU 权限后完整通过。构建/fixture 失败日志保留；sandbox 首次失败保存工具输出摘要，成功重跑覆盖了该用例原文件。

最终提交与冻结性能产物的生产执行逻辑相同；后来仅多一项测试及一处注释修正。版本 pin 元数据重建另记，不称为已重新测量的二进制。没有重跑不受影响的完整 syscall/CPU/network 验收，没有 APK/IPA 安装、移动端性能或 FPS 结论。

## 配对引用交付

Runtime `0468a2e2354343dac94cf69094420223d363e273` 已推送 main；Mac `56e85dbc5fb2ba218f8ca7d27a5a24b3da551bc5`，Linux `8fd296f5a97991679a9ed2fa3737a983bf9635cc`，Android `0ff5787ba55ebb21428dbfbaeedb20c9e0c9ac78` 同步引用。iPad 根仓随本记录提交同一 Runtime pin。

Mac/Linux 新 pin release 构建成功；Mac `--version` 与 Linux `doctor --json --require-kvm` 核实嵌入 Runtime 提交及 KVM 能力。新产物散列及检查输出见 [引用交付记录](vulkan-recording-20261203/pin-integration.json)。证据包包含逐文件 SHA-256 manifest，打包后逐项回读核验。
