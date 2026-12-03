# HVF/KVM syscall 与 native 调用边界，2026-12-03

本轮测量并优化硬件执行后端的调用边界。Runtime 生产源码没有修改；原始 guest SVC/HLT 指令、guest 内存权限与并发模型保持不变。短调用继续在当前 worker 执行。

交付提交：[Mac `102f5ab`](https://github.com/project-trames/trames-mac/commit/102f5ab5aefa5993d70ccdceaf9076a703cb43c4)、[Linux `3f2499d`](https://github.com/project-trames/trames-linux/commit/3f2499d4bc083c72d3b125a9256243759204fede)。[汇总数据](hardware-boundary-20261203/summary.json) / [原始证据包](hardware-boundary-20261203/evidence.tar.gz)。证据包逐文件 SHA-256 manifest 已回读核验。

## 版本与环境

- Runtime：`6b8513b4be78e12df8f165bf5602c85072e3544b`，基线与候选相同。
- Mac 基线：`56ce89c9dc651bd00c1968752235aed40bb890b2`。
- Linux 基线：`3cbcf7f`。候选源文件与产物散列见 evidence。
- Apple Silicon M6，真实 Hypervisor.framework；静态链接已验证的 MoltenVK archive，SHA-256 `19af541895294a9e1413171a314c6afebeb0faebfd9ee2be0979f6ae4264220b`。
- Linux 为现有 Lima/VZ 中的 AArch64 **嵌套 KVM**，4 KiB host pages、内核 `7.0.0-44-generic`。GPU 控制使用 Lavapipe。以下 Linux 绝对延迟不代表裸机 KVM。
- 复用现有 Cargo cache、guest CLI 与 Vulkan fixture。修正产品 `runtime-version.json` 中落后于已提交 gitlink 的 revision；没有切换 Runtime 代码。

## 调用路径与成本归属

硬件执行普通指令 → SVC 或授权 native HLT → EL1 保存完整状态至 mailbox → HVC/SMCCC 或 MMIO → 当前宿主 worker 分发 → mailbox 恢复 → guest。

普通 memcpy/memset 在硬件后端执行原始 AArch64 指令，并非每次都经过 native Registry。短 syscall 与同步 Vulkan 调用不需要协调线程 RPC。KVM 的 MMIO 通知还需要完成退出的额外 KVM_RUN。两后端仍保存/恢复完整 GPR、SIMD 与架构状态，本轮没有省略 guest 可见寄存器。

Vulkan 已有命令 tape、descriptor batching、状态/属性缓存及快照等机制。本轮测量其现有路径，未引入另一层封送、权限检查或同步。

## 已落地的优化

### HVF

1. 仅在完整私有 HVC 退出后复用 EL1 PC/PSTATE，省去重新设置两次宿主寄存器。异步/不完整保存仍采用完整恢复。
2. HVC 返回分支经过原有 TLB/映射维护入口，确保宿主 syscall/native 修改映射后仍执行必要维护。
3. 同一个 worker assignment 内，连续短 syscall/native 调用共用本 quantum 的绝对 deadline，省去重复设置 CNTV_CVAL/CNTV_CTL。宿主处理时间计入 quantum；更短预算会提前重设 timer。
4. Yield、等待、错误或 assignment 结束清除保留的 deadline。worker 可在同一 assignment 内开启下一 quantum。

### KVM

完成的 mailbox 已含 stopped guest 的 FPCR/FPSR。宿主据此比较下次输入，用两个标志位让 EL1 只恢复发生变化的控制寄存器，移除热恢复路径的两条 MRS 和重复比较。冷/异步入口仍恢复两者；映射 fault 续跑维持原 FP bank。没有修改 KVM timer/signal 生命周期。

这项结构简化在当前嵌套环境**没有稳定的端到端提速**，不以理论指令减少代替实测收益。

## 测量方法

源文件：`tests/performance/hardware-boundary.{py,rs}`，控制器 `hardware-boundary-measure.py`。
基线/候选在计时前分别构建、冻结；4 轮交错顺序，每进程 1 次预热、5 次计时，取进程中位数再取轮次中位数。Linux 单 CPU 边界测试固定 CPU 2。测量期间不并行构建或运行其他测试。

复现时先用 `hardware-boundary.py --product PRODUCT --backend hvf|kvm --output HARNESS`
生成独立 manifest，再以产品既有 target cache 构建 release；HVF 需同一 MoltenVK 链接配置及 Hypervisor entitlement。将冻结产物放为 `OUT/apple-base`、`OUT/apple-candidate`（Linux 对应 `linux-*`），执行
`python3 tests/performance/hardware-boundary-measure.py OUT apple boundary`；Linux 将平台参数换成 `linux`。第三参数 `context` 运行较长的并发控制，不带第三参数运行全矩阵。不要将重新构建放进采样区间。具体构建器、产品 getpid/信号与工作负载控制脚本和 fixture 来源散列保存在证据包。

- `svc`：真实 SVC 往返，宿主模拟返回 42；不含完整 Session/syscall 处理。
- `hlt`：实际标准五指令 native stub、授权与返回，宿主模拟返回值。
- `metadata`：真实 Vulkan op 79，校验写回数据。
- `tape`：真实 Context/后端/驱动的 viewport 命令录制，batch 1/16/64/256/1024；固定已封送的 packet，不计 guest ICD 序列化，也不是 GPU 执行/FPS。
- 完整 `getpid`：同一个未改写的静态 guest ELF，通过产品 Session/worker/syscall 路径，每轮 300,000 次，guest 内部计时，不含产品启动；4 轮交错。
- 每条 CPU 微基准检查返回值、PC 和原始代码字节；不是依赖吞吐量判断正确性。

### Apple 最终候选

单位 ns/次；tape 的“次”是一次 flush。

| 路径 | 基线 | 优化后 | 耗时变化 |
| --- | ---: | ---: | ---: |
| SVC 边界 | 917.9 | 813.9 | -11.3% |
| native HLT 边界 | 936.2 | 828.1 | -11.6% |
| Vulkan metadata | 995.9 | 890.5 | -10.6% |
| tape ×1 | 1004.2 | 904.7 | -9.9% |
| tape ×16 | 1414.5 | 1308.6 | -7.5% |
| tape ×64 | 2677.3 | 2630.4 | -1.8% |
| tape ×256 | 7671.5 | 7702.5 | +0.4% |
| tape ×1024 | 29444.0 | 29142.3 | -1.0% |
| 完整 getpid | 1021.8 | 905.2 | -11.4% |

收益集中在每次跨边界约 0.10 µs 的固定开销；大 batch 已摊薄该成本，不能据此宣称整体渲染提速。

### Linux KVM

| 路径 | SMCCC 基线→候选 ns/次 | MMIO 基线→候选 ns/次 |
| --- | ---: | ---: |
| SVC 边界 | 33981.9 → 34001.7 | 43893.9 → 43953.7 |
| native HLT 边界 | 35883.9 → 35887.4 | 45709.6 → 45660.0 |
| Vulkan metadata | 35962.3 → 35995.6 | 45747.6 → 45751.5 |
| tape ×1 | 36408.6 → 36359.1 | 46252.0 → 46208.1 |
| tape ×64 | 39988.6 → 39960.9 | 50056.3 → 49982.7 |
| tape ×1024 | 79227.1 → 78664.0 | 88501.6 → 89003.5 |
| 完整 getpid | 34758.8 → 34882.2 | 44779.5 → 44867.8 |

当前 SMCCC 的 SVC 约 34 µs，MMIO 约 44 µs；transport/嵌套退出成本远大于本次 FP 热路径简化。native HLT 比 SVC 多出的约 2 µs 也包括额外 guest 指令、授权和 timer 生命周期等，未逐层隔离，不能全部归因于某一项。

### 普通工作负载

同一个 Alpine BusyBox 对确定性 4 MiB 文件执行 `gzip -c | gzip -dc | sha256sum`，基线与候选均校验完整 SHA-256，4 轮交错，1/4 CPU。Apple 每次导入 archive；Linux 预先导入私有 VFS store，重开运行；不能跨平台比较这些绝对值。

| 环境 | 1 CPU 基线→候选 ms | 4 CPU 基线→候选 ms |
| --- | ---: | ---: |
| Apple | 143.04 → 142.60 | 111.03 → 109.93 |
| KVM SMCCC | 587.02 → 586.64 | 546.63 → 542.22 |
| KVM MMIO | 606.25 → 607.81 | 557.49 → 561.91 |

这是启动到退出的 wall time，整体持平，未声称普通应用普遍提速。

## Vulkan Context 并发证据与后续优先级

`trames-vulkan/src/context.rs` 的 Mutex 覆盖 Backend 内部 Rc/RefCell 对象图；当前正确性依赖该所有权边界，不能直接删锁或给内部对象声明 Send/Sync。

补充较长控制实验：每线程 262,144 条命令、batch 64，排除创建/销毁，比较共享一个 Context 与每线程独立 Context。下表为基线 aggregate 等效 ns/flush（最长 worker 计时 / 总调用数），越低越好。

| 环境与 Context | 1 线程 | 2 线程 | 4 线程 |
| --- | ---: | ---: | ---: |
| Apple，共享 | 1780.3 | 2020.4 | 2753.8 |
| Apple，独立 | 1768.7 | 947.1 | 590.4 |
| Linux，共享 | 2893.3 | 3867.4 | 3977.8 |
| Linux，独立 | 2880.7 | 1563.2 | 985.6 |

共享 Context 不随线程数扩展；独立 Context 4 线程约为单线程吞吐的 3 倍。这是串行化瓶颈证据，**不是删除锁可获得 3 倍加速的预测**：各线程有独立 device/command buffer，未证明同一 device 拆分后的收益；直接 Context 调用的锁等待也不等同于 Session parking/wake 成本。

下一优先级是按 device/queue/command-pool 对象梳理所有权与实际共享资源，保留 Vulkan 原有外部同步责任，避免全 Context 串行化；其次是实测 workload 的 tape flush 原因、handle lookup 和 snapshot 成本。KVM 则优先在裸机复测 transport 与 native timer 成本，再决定是否改变后者。以上尚未实施。

## 验证与证据

验证汇总及最终产物散列见同名目录 `summary.json`；原始采样、构建/测试日志、运行命令、输入散列、源文件 diff 在 `evidence.tar.gz`。不把缓存、根文件系统或二进制提交进仓库。

- 最终 HVF 真实硬件测试 63/63，包括交替 SVC/HLT 的寄存器保真、timer 复用、host 时间计费、同 assignment 的 Yield 后续开及更短预算。
- KVM SMCCC 与 MMIO 各 37/37，包括 FP 控制变化/不变/冷入口以及已有异步恢复测试。
- HVF、KVM 各自通过 Apple 与 Linux 的 all-targets Clippy/cfg 构建检查；vendor smoltcp 原有警告另留日志。
- 产品级信号、alternate stack、autodisarm、counter/privileged access：Apple 1/4 CPU，Linux 两 transport × 1/4 CPU；输出对照同一 guest ELF 的 Linux 原生运行。
- Apple 真实 MoltenVK：disabled、compute 1/4 CPU、coherent、descriptor template、headless render，6/6。
- Linux Lavapipe：两 transport × 1/4 CPU × compute/coherent/batch-template/headless render，16/16；同源 guest fixtures 校验计算数据与渲染结果。
- gzip 管道：Apple 16 次、Linux 32 次均通过。同一个 Linux fixture 最初直接向目录型 `--rootfs` 传 archive 被拒绝，改用 `--store --rootfs` 导入后验收；共享挂载上的 symlink 解包也不可用，未修改产品以迁就夹具。
- 元数据修正后另行构建两产品并检查版本报告；此前冻结的性能产物保留不覆盖。执行源码未变，已通过的性能/硬件/GPU验证复用，避免把版本字符串更新当作新一轮性能变化。

首版 HVF 候选错误地在 Yield 后保留已过期 deadline，导致真实 Session 在同一 assignment 内无法续开 quantum，GPU 验证超时。该候选未发布；保留其日志与首版采样，但所有交付性能数字使用 `apple/final/` 修正产物。新增回归测试直接覆盖该生命周期。最终 GPU 首次重测曾因设置 `MVK_CONFIG_LOG_LEVEL=0` 而缺少验收脚本要求的释放日志失败，恢复级别 3 后原脚本 6 项全部通过；没有放宽断言。

这是后端调用边界的定向验证，不代表完整网络/桌面/发行验收。没有安装应用或发布安装包。
