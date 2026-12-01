# 下一轮六条性能主线：本轮收口与遗留

> 2026-12-01：此前四项开放机制已补齐；当前状态、适用范围、性能负结果与剩余验证失败见[补齐回执](four-gaps-20261201.md)。以下保留当时的完整记录。

本轮输入为所有者的 `next-round-acceleration-plan.md`，按 VFS、内存、JIT、解释器、
Thunk/Vulkan、工程收口依次推进。每个子阶段独立验证、提交与配对 pin。
功能错误必须修复；性能未达标调查后记录并继续，保留优化开启。
Track 6 直接移除旧细粒度性能变量，不保留兼容别名。

| 主线 | 当前交付 | 仍开放 |
| --- | --- | --- |
| VFS | Phase0–4，逻辑WAL/延迟持久化、hostfs、小读、模块拆分 | Apple hostfs与小I/O未全面达到目标；显式sync仍有成本 |
| 内存 | 2A稳定直读、2B-1按需stripe、2B-2 canonical行/短回调 | 完整共享零RMW；原始未准入B4与部分B3目标 |
| JIT | 3.5A/B/C/D均交付 | 最近完整微基准10/12；应用gzip1.70×目标未达到 |
| 解释器 | 4.5A/B；4.5C完成可行性审计 | 无租约SharedDataTlb未实现；checked回退/gzip目标；最终.text通过64KiB但略高于50KiB |
| Thunk/Vulkan | 5.5A延迟录制、5B相等staging跳merge、5C前缀终端与RET缓存 | O(1)页token、no-exit continuation未实现；录制/submit仍有未达标 |
| 工程收口 | 6A审计记录、6B删除17细变量、6C纯结构及最终.text刷新 | 全局overflow仍true，false-profile A/B未执行；生产大文件仍可继续拆分 |

完整的**全部子阶段、负回退、未实现、成本和回退边界**见
[本轮最终矩阵](../../runtime/docs/validation/next-round-outcome-20261130.md)。
本轮phase工作已跑完；没有把部分实现或未达标改写为通过。下文保留各阶段当时的进度，
以最终矩阵和本页顶部为当前状态。配置以[迁移表](../../runtime/docs/architecture/acceleration-configuration.md)为准，旧细变量无效。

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

## VFS Phase 4 与主线收口

5135 行实现纯移动至七个模块，lib.rs 6847 -> 1718 行；72 个私有方法仅调整为
原父级可见。完整片段规范化哈希相等，正文、条件、cfg、属性及字符串均未改。
原四个真实命名空间结构写入点保留；已证明的热查询写锁问题由 Phase 2 处理。

两宿主全量 VFS 1323 / 1332、direct 各 410 项通过；原忽略项保留。四端、iOS、lint
和主线边界库回归通过，Linux 实际原生 JIT 136 项通过；Apple 仍是原平台回退。
P3 的一次 Linux store 重开 EBUSY 在此干净全量中未复现，旧记录和原因未定状态保留。

四轮交错约持平，但正式 Apple M4 慢 3.6%、stat 慢 2.1%，Linux M1 慢 2.7%；
独立 Apple M4 四轮为 1.042×，不复现，不能替换正式样本。无算法加速或 RSS 归因声明。
[VFS4 完整回执 / 正文证明](../../runtime/docs/validation/vfs-phase4-20261130.md)，
[产品配对](vfs-phase4-product-pins-20261130.md)。

VFS 0–4 实现轮次完成，**不代表全部性能目标通过**。Apple hostfs 3×、小 I/O 1.5×
仍未达标；无条件 ctime ACL 缓存、多 iovec/注册缓冲复用、cache-fill 分配消除未实现。
普通磁盘操作仍默认延迟刷盘，显式同步成本及新格式回退边界不变。接下来推进内存 2A。


## 内存 2A 交付

稳定私有读指针与硬件保护别名分开，Guarded 软件标量读在原区域锁下使用精确宽度
ARM asm；硬件静止期入口退休回收的读行。无新增普通写 RMW、计数器、屏障或线程。
B2 ReadOnly 耗时 Apple -64.2%、Linux -66.8%，通过；B3 Apple 1.353×/1.056×
未达到 2.8–4×，Linux 4.148×/2.513×。B4 伪共享仍待 2B；优化继续开启。

原生代码内存库 334/338 项、三项原忽略，两种开关模式通过；四端/iOS 编译及生产
strict lint 通过。测试 lint 的三项既有告警单独记录，留待 Track 6，未隐瞒或源代码压制。
每默认 View 表额外 16KiB，最多 64 个 spare 额外 1MiB；协调器行仍 24B。
Linux B5 正式完整信号慢 20.9%，独立四轮控制约 +0.26%，不复现、原因未定。

[内存 2A 完整回执、失败、成本和回退](../../runtime/docs/validation/memory-2a-20261130.md)。
下一步 2B-1，在原静止期准入选择条带锁，避免运行中混合锁域。


## 内存 2B-1 交付

现有完整静止期准入选择条带后端，运行中新建的页在下一静止期处理；没有普通写计数器。
16B Guard 的空闲指针位记录锁域，CPU/原生/JIT/原子/回调统一使用选中的物理锁字。
后端指针与 held 分离 136B，修复第一、二版引入的 cache line 共享开销；224 个中间
样本和源码保留。每页头部 +8B，启用页锁表 +1024B，未触及的稀疏 VMA 不分配锁表。

单独冻结的相同准入基准 B4 两/四 worker：Apple 6.114×/8.617×，Linux
4.827×/7.493×，四核吞吐较两核 1.632×/1.634×。**原无准入 B4 仍未达标**，没有
用新口径替换历史指标；原 B3、B2 Guarded 等仍有 4–11% 回退，保持启用继续处理。

最终内存 native 340/344、默认 317/320、实际 Linux JIT 138、TSan 97/109 项通过；
原忽略和既有测试 lint 例外保留，四端/iOS 检查通过。
[内存 2B-1 原始样本、失败、额外开销与回退](../../runtime/docs/validation/memory-2b1-20261130.md)。
下一步 2B-2 共享 raw 与原子语义审计；条带锁本身不构成零 RMW 的证明。


## 内存 2B-2 交付与明确缺口

缓存 canonical RAM 与锁域、直接 Frame token、精确标量 asm、原区域锁下 raw bulk，
没有新增普通写计数器/屏障。通用 <=16B FnOnce 回调栈暂存一次；原生有序原子继续操作
实际 canonical 地址。原静止期处理 active/spare 翻译行，延迟 source 刷新实际锁域；
去掉刷新可复现绕过已持有 stripe 的负向回归，修复后通过。

112 个正式样本输出通过。B2 Guarded Apple/Linux 1.533×/1.490×；条带已准入 B4
在 2B-1 上再提升 1.56–1.67×。原无准入 B4 仍未达到 >=3×，Apple 已准入 B3
四线程慢 0.67%，继续开启并保留记录。任意 Rust 回调引用及 FnOnce 原子与普通写的
线性化缺口未消除，**不能宣称共享页零 RMW 已实现**。未实施方案、额外成本、失败、
回退和完整样本见[2B-2 回执](../../runtime/docs/validation/memory-2b2-20261130.md)。

最终 native 内存 348/352、默认 324/327、解释器各 83、真实 Linux JIT 138、
TSan 103/116 项通过；原忽略及既有测试 lint 例外保留，四端/iOS 编译通过。
下一阶段 JIT 3.5A；内存未达标项不隐藏，也不因此停止后续主线。


## JIT 3.5A 交付

Span 缓存命中直接走原生入口，保留动态边界、NZCV、原借用退休和冷恢复；x26 固定为
BiasTlb，普通/fast 版本同时支持必执行同块 R+W 探测合并。后向链接先经过原冷晋升，
没有逐指令计数器。Span 缓存 +32B，新增探测和重复 fallback 代码成本均记录。

四轮交错、32 个进程输出一致；Linux 3.67MiB gzip 365.736 → 354.212ms，1.033×，
仍为 native 2.639×，**未达 <=1.70×**。原 memory-hot 保留；新独立地址对照的
12 单元门槛通过 6 项，共享格仍失败；serial/private neutral 等负向样本完整保留。
Apple 仍是既有 fallback，不冒充真实 Apple JIT。原生 142、差分 159、Apple 差分
154 项及双端 strict lint 通过。初次漏统计配置/旧断言失败、资源开销、复用检查和
回退见[JIT 3.5A 回执](../../runtime/docs/validation/jit-35a-20261130.md)。继续 3.5B。


## JIT 3.5B 交付

结构化多早退、双向小步长指针采用页内窗口；内部访存不查 TLB，窗口耗尽回原调度借下页，
未映射页/部分状态/指针更新/精确退休均与解释器对照。现有 jit_regions 可关闭新窗口。
任意内部菱形 CFG 与共享早退租约仍待后续，未宣称完整 longest_match 覆盖。

32 进程四轮交错输出一致，新扫描 serial/private 14.251×/2.927×；private仍为native
1.381×。3.67MiB gzip 约慢0.12%，native2.620×，门槛仍6/12，未达标和原微基准
负向样本保留。Loop头部Vec、每早退元数据及代码岛开销记录在
[3.5B 回执](../../runtime/docs/validation/jit-35b-20261130.md)。原生146、差分159、双端
strict lint及产品jit host构建通过，未变/排除的产品与Apple fallback检查复用。继续3.5C。


## JIT 3.5C 交付

按完整循环逻辑寄存器使用掩码，把真实 cold guest [16,17,18,24,25,26,27,28] 放到
完全空闲物理槽；显式编译期映射，不改全局 ABI。入口保留尚未落回 CPU bank 的活值，
出口/故障/Rust桥接恢复原 ABI。Span 已消掉的基址读取不额外提升；无循环内映射检查。

32 个正式进程输出通过。冷寄存器基准 serial/private 2.746×/2.748×、约native0.995×，
gzip反而慢0.47%，为native2.643×，12单元仍6/12。原memory-hot原始行为与负向样本
保留；编译期对象、入口/出口流量、text/RSS、不能提升的范围及回退见
[3.5C 回执](../../runtime/docs/validation/jit-35c-20261130.md)。原生149、差分159、双端
strict lint及产品jit host构建通过。继续3.5D，共享租约与primary布局。


## JIT 3.5D 交付

Shared-primary inline checks preserve private cold fallback and original region guards.
Structured early-exit loops use bounded shared leases; complete loops use <=four pages.
Final154 native /159 exact differential, strict lint both hosts, product jit host
build and scoped TSan stress pass. Four alternating cohorts/32 processes, plus
separate first32 source/ELF samples retained. Gate 10/12; gzip3.67MiB
351.017ms, 2.673x native, <=1.70x miss.
Compiler/text/longer-lease costs, negatives, corrected capability assumption,
unleased zero-RMW/general CFG gaps and rollback in [receipt](../../runtime/docs/validation/jit-35d-20261130.md).
Continue Interpreter4.5A; all remaining tracks stay in scope.


## Interpreter 4.5A delivery

One erased State/static handler table, direct pure tails and four cold provider
callbacks. Normalized exact preplan crate/current deps comparison: cumulative
text Apple55,616B /Linux60,928B, strict64KiB passes, desired50KiB still misses.
Both hosts84units+integrations, Apple154/Linux159 differential, strict lint,
four products+iOS release checks pass. D default-feature test cfg failure fixed
and old reuse claim corrected. Four alternating cohorts/36 processes; gzip3.67MiB
11.291x native, 1.004x baseline. Negatives, costs,
source proof and rollback in [receipt](../../runtime/docs/validation/interpreter-45a-20261130.md). Continue4.5B.


## Interpreter 4.5B delivery

Const-tag checked callbacks remove dynamic-tag dispatch; one pure exact-drain
switch avoids remaining arithmetic duplication. +120B/provider cold table; no
duplicate512B checked dispatcher. Existing data=None packing already bypassed
fast tails; data=Some declined double expansion remains a gap. Four cohorts/36
processes, gzip3.67MiB11.286x native, 1.006x baseline.
Both hosts84units+integrations, Apple154/Linux159 differential, strict lint,
actual interpreter consumer/iOS checks pass; HVF/KVM checks exclude interpreter.
Text, all negative cells, costs and rollback in [receipt](../../runtime/docs/validation/interpreter-45b-20261130.md). Continue4.5C
contract assessment, then5.5A.


## Interpreter 4.5C assessment

Optional unleased writable SharedDataTlb is **not implemented**: opaque FnOnce
atomics/large callbacks still require exclusion; existing private raw accesses
and page tokens do not prove concurrent ordinary access. Structured JIT leases
are a narrower delivered case. No fake zero-RMW/2–3x claim, counter/fence or
new serialization. [Concrete counterexample, scope and follow-up contract](../../runtime/docs/validation/interpreter-45c-20261130.md).
Docs only: reuse exact4.5B validation/cohorts, no duplicate tests/builds. Continue5.5A.


## Vulkan/Thunk 5.5A delivery

Flat pending dependency indices, deferred necessary root clones, compact sorted
Vec scopes and direct end builder. Implicit Begin stale-summary bug fixed while
old captures retain physical-fence ownership. Apple77/Linux78 units, actual
driver26/12, strict lints, four products+iOS and10 final guestGPU cases pass.
Final32 four-arm cohorts plus separate first32 exact-source samples retained.
1024-root full recording1.178x Apple/1.163x Linux gain; Apple total overhead+36.3%
vs old-off stillmisses5%, Linux controls variable. Submit38.316x/14.901x misses50
(current matched prephase43.283x/14.561x alreadybelow50). Initial driver/sandbox
config errors, cold-trial limits, costs, negatives and rollback in [receipt](../../runtime/docs/validation/thunk-55a-20261130.md).
Continue5.5B/5.5C; do not label unmet goals complete.


## Vulkan/Thunk 5.5B partial delivery

Owned staged CPU input equal to shadow skips word merge and preserves GPU bytes.
No new buffer/page state/store counter/fence. Four cohorts/32 processes: clean
kernel1.82–2.57x Linux/1.96–2.01x Apple; actual4MiB staged provider1.34–1.68x,
shared O(1) token skip remains unimplemented. Negative sparse/dense/down controls retained enabled; late
dirty-tail extra scan remains unmeasured. True O(1) shared dirty tokens **not
implemented**, scanned bytes remaincounted, existing writer grants lack complete
observation/retirement proof. Apple78/Linux79 units, actualdriver26/12, strict
lint, four products+iOS and affectedguest1/4coherent bytechecks pass.
[Full scope, writer gap, costs and rollback](../../runtime/docs/validation/thunk-55b-20261130.md). Continue5.5C.


## Vulkan/Thunk 5.5C partial delivery

Linux JIT four-word reached prefix terminal plus pointer-free code-identity RET
cache; full Registry five-word authorization and effect loan boundary preserved.
Four cohorts28 processes: enabled native-route component1.068–1.125x; disabled
negative controls retained. Largegzip350.596→352.107ms,2.622x native misses1.70.
157 native/159 differential/84 interpreter+integrations, Apple154 fallback,
45 actual-worker filtered tests, strictboth, four products+iOS pass. No-exit
Session/DataTlb/BiasTlb/Span retention and directIBTC continuation unimplemented;
op79 writes guest memory. Costs, failures, rollback and scope in [receipt](../../runtime/docs/validation/thunk-55c-20261130.md).
Continue Track6 engineering closure.


## Engineering 6A audit gate

Selected security arithmetic sites inspected; global release overflow checks
remain true because cross-object journal/residency/descriptor bounds are not
fully proved. No false-profile A/B or claimed gain. [Concrete outstanding
proof obligations](../../runtime/docs/validation/engineering-6a-20261130.md). Continue6B/6C, retain this implementation gap.


## Engineering6B delivered

17 fine environment variables removed with no aliases; Snapshot loses3 policy
bools/hot branches; stable rows/reuse/version/export policy fixed. Memory/VFS
coarse controls retained, Vulkan onecoarse control added. CPU manifest flags and
diagnostics stay. Process-level scope and full rollback limits explicit. Four
cohorts112 processes, all checksums match; Apple original4-workerB3 .9023x,
GuardedB2 .9381x and empty-record regressions retained, causes unproved. Both-host
on/off units, driver26/12+off coherent1/1, native157/differential159, interpreter84,
four products+iOS pass. Strict memory lint retains only old items-after-test
exception until6C. [Migration/receipts/costs](../../runtime/docs/validation/engineering-6b-20261130.md). Continue6C/final index.


## Engineering6B delivered

17 fine environment variables removed with no aliases; Snapshot loses3 policy
bools/hot branches; stable rows/reuse/version/export policy fixed. Memory/VFS
coarse controls retained, Vulkan onecoarse control added. CPU manifest flags and
diagnostics stay. Process-level scope and full rollback limits explicit. Four
cohorts112 processes, all checksums match; Apple original4-workerB3 .9023x,
GuardedB2 .9381x and empty-record regressions retained, causes unproved. Both-host
on/off units, driver26/12+off coherent1/1, native157/differential159, interpreter84,
four products+iOS pass. Strict memory lint retains only old items-after-test
exception until6C. [Migration/receipts/costs](../../runtime/docs/validation/engineering-6b-20261130.md). Continue6C/final index.


## Engineering6C delivered / final engineering closure

Five touched files' inline test bodies externalized with exact SHA/reconstruction
proof, unchanged571 conformance tests and explicit original child paths. Both-host
moved tests/compilation pass, Linux17 nativeJIT tests pass. All-target memory lint
now strict without old exceptions. Production bodies unchanged;6B product/iOS/
throughput checks reused. Final normalized text refresh Apple+51744B/Linux+51280B,
strict64KiB passes, desired50KiB stillmisses544/80B. Process6250/Direct3266/nativeJIT
4014 lines remain; progressive split only. [Proof, receipts and costs](../../runtime/docs/validation/engineering-6c-20261130.md).
All six tracks have been implemented/assessed for this round; performance misses
and incomplete protocols remain explicitly open, not silently passed.


## Engineering6C delivered / final engineering closure

Five touched files' inline test bodies externalized with exact SHA/reconstruction
proof, unchanged571 conformance tests and explicit original child paths. Both-host
moved tests/compilation pass, Linux17 nativeJIT tests pass. All-target memory lint
now strict without old exceptions. Production bodies unchanged;6B product/iOS/
throughput checks reused. Final normalized text refresh Apple+51744B/Linux+51280B,
strict64KiB passes, desired50KiB stillmisses544/80B. Process6250/Direct3266/nativeJIT
4014 lines remain; progressive split only. [Proof, receipts and costs](../../runtime/docs/validation/engineering-6c-20261130.md).
All six tracks have been implemented/assessed for this round; performance misses
and incomplete protocols remain explicitly open, not silently passed.
