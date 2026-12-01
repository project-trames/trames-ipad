# 跨产品 Release QA：首轮发现记录（2026-12-01）

状态：首轮执行与证据收集已完成，进入集中修复。本文不是发版通过报告。
应用启动失败导致的后续步骤按阻塞记录，不视为执行通过；最终验收另行报告。

## 范围与顺序

所有者要求：先完整收集首轮问题，除阻塞项外延后修复；随后集中修复、局部回归，最后完整复测一次并出报告。
覆盖 iPad 主仓、共享 Runtime/CLI、Mac、Linux 以及发行材料索引。
iPad 使用模拟器；Android 产品及真机测试依所有者指示暂不执行。

首轮基线：iPad `a6f22269`，Runtime `7fc4360c`，Mac `af2f6ab6`，Linux `54c022bd`。
iPad 实际 CLI 为 `be4f9a7`，Mac/Linux 为 `978a715`；身份与原有本地状态记录在
`target/release-qa-20261201/round1-sources.json`。CLI 的两版仅相差分发许可文件提交。
Runtime 功能代码在首轮没有因非阻塞失败而修改。

## 首轮结果

| 范围 | 已观测结果 | 待处理 |
|---|---|---|
| Apple 共享 Runtime release/all-features | 3,228 通过，48 忽略 | 不把忽略项计为通过 |
| iPad 主仓内核 conformance | 565 通过，1 失败，7 忽略 | seccomp trap handler 的执行进度断言 |
| 共享 CLI | fmt、Clippy、测试通过 | 保留各产品实际 pin 身份 |
| Linux 主仓 Runtime 流程 | 84 个 shell 步骤已收集；续跑记录为 51 通过、25 失败、8 未在该续跑重跑 | 前序步骤证据、夹具纠正及具体失败见原始记录，不能把步骤数当测试用例数 |
| Linux sanitizer | Rust/std TSan 核心集、C ASan/UBSan 通过 | 使用相应已测试源码结果 |
| Mac 产品构建与打包 | Rust/Clippy、原生任务流/窗口场景、Dev/Stable 构建及唯一目录本地打包通过 | 版本元数据、旧测试预期、活动文件复制、systemd 产品控制流程 |
| iPad 模拟器全套 | 95 通过，5 失败，5 跳过 | vkcube、授权提示、旋转/退出/重开、菜单标签、环境删除交互 |
| Linux KVM 基础应用 | 12 个原生流程及 SMCCC/MMIO × 1/4 CPU 的 48 个 guest 单元全部通过 | 不等同于所有应用功能或性能通过 |
| Linux KVM 网络 | 地址/路由、命名空间/veth/桥接两个原生流程及 8 个 guest 单元通过 | 保留原始输出与构建回执 |
| Linux KVM 服务 | systemd PID1、containerd shim、Docker 生命周期的 3 个原生流程及 12 个 guest 单元通过 | 不以其他平台的结果代替本平台 |
| Linux 显示 | 原生 WSI 与六组显示测试通过；KVM 桌面 13 项通过 | 包含 Wayland/Xwayland、输入、两个终端及存储重开；不声称物理 GPU 验收 |
| Mac hostfs | 12 项跨进程通知、FD 复用及阻塞锁互操作通过 | 首次完整服务镜像启动耗尽就绪窗口的记录保留 |
| io_uring / flock | 解释器 1/2/4 CPU 的 ABI、IPv4/IPv6 TCP 与原始 ELF 锁流程通过 | 不把诊断吞吐样本当性能回归门禁 |
| 崩溃恢复 | 解释器/HVF 均通过：fsync 检查点、SIGKILL、重开、24 个文件及 symlink、独立字节 SHA256 | 未提交数据不属于持久化保证 |
| 新增 prctl 控制 | 原生、解释器、HVF、KVM 四配置通过 | 8 个控制、父进程 53 项检查；auxv 长度依后端实际向量而定 |

## 真实应用

- Node/V8、工具链完整工作流、foot、Firefox 的已执行解释器流程通过。
  Firefox 验证实际像素、JavaScript、输入、尺寸变化和关闭；工具链使用原始 QEMU 作独立指令参考。
- code-server 在 Apple 解释器及 HVF 上均已验证打开、编辑、磁盘保存、关闭重开和集成终端 marker。
  修正的测试输入包括 ARM64/musl `node-pty`，其源码未改、使用既有工具链构建且原生加载通过。
  浏览器修正针对 Mac 快捷键、Monaco 不换行空格/EditContext 及可访问侧栏定位；未放松 guest 文件检查。
- Linux Software JIT：Node 24 版本查询通过，`console.log(1+2)` 超时；单 CPU、V8 jitless 诊断也未消除阻塞。
  code-server 的版本入口在 300 秒内未完成，后续 UI 步骤阻塞。
- Linux KVM：同一 code-server 输入在纠正存储外层布局后版本入口通过，默认 10 秒父子握手超时，后续 UI 阻塞。
  没有提高应用握手超时来充当通过结果。
- vkcube 在解释器及模拟器中仍失败。Wayland info、窗口、SHM、编辑器先行通过；cube 退出 139。
  CPU、内存、Vulkan 的现有单变量回退开关以及全部 CPU 回退组合均未消除失败。
  默认路径诊断记录 `PC=0x1003ee68`、地址 `0x1810000000010`，此前 Wayland surface 操作 110 返回错误。
  guest ICD 的源码、构建配方和二进制哈希匹配，未据此归因于某个优化。
- 原始 Alpine Docker 的 exec/storage 两个解释器流程在 daemon 启动后失败：runc 重开 `/dev/pts` 挂载点返回 EIO。
  Mac containerd shim 的 20 次启动/连接/退出通过；Mac systemd 在明确提供 PTY 后通过，并验证结果文件。
  Mac Docker 完整流程仍失败。

## gVisor：严格原生对照

同一份原始 ELF 共 14,530 个 enabled 用例。参考在 Linux 本地 ext4 临时目录运行，
原生为 13,965 通过、36 失败、525 跳过、4 超时。原生非通过项不作为 guest 的通过证明。
所有声称通过的结果均审计原始 XML、退出状态及用例身份。

| 引擎 | 首轮观测 | 原生通过项上的结论 |
|---|---|---|
| HVF 全量 | 纠正 CPU 数、fusectl 和完整原生等待时序后，先前 35 项全部通过 | 仍有 7 项断言失败、19 项版本门槛跳过；没有把跳过计为通过 |
| 解释器高风险集 | 617 项：607 通过、10 跳过 | 605/605 个原生通过项通过 |
| Software JIT 高风险集 | 617 项：606 通过、10 跳过、1 失败 | `VforkTest.ParentStopsUntilChildExits` 的最短时长断言失败，待复现和修复 |
| KVM 全量 | 13,976 通过、39 失败、506 跳过、8 超时、1 无有效 XML | 原生通过项：13,928 通过、11 失败、19 跳过、6 超时、1 无有效 XML |

KVM/HVF 的重合失败主要涉及 pidfd thread 跟踪及 devpts 卸载。
KVM 另外出现 `/dev/shm` statfs、虚拟 tmp 截断、特殊文件 xattr，以及若干竞态/耗时用例问题。
这些是待分类、复现及修复的集合，不能直接把原生失败或运行资源差异转成产品 bug。
guest 当前声明 `6.0.0-trames`；19 个更高版本门槛跳过须逐项保留原因，不能只提高 uname 来变绿。

四个零用例构建目标单独记录：32bit/time/vsyscall 的上游用例有 x86 条件；
公开 `socketopt_test.cc` 明确没有测试主体。它们没有被算作通过用例。

## 首轮夹具纠正与磁盘

首轮只立即处理了阻塞执行的旧 `Cpu.sp` 测试编译访问、源码元数据挂载、
包索引、原生临时目录、工具/头文件缺失、输入 ABI、存储布局、浏览器交互和输出目录冲突。
Linux 版本 JSON 只在隔离测试副本中先与实际 Runtime 对齐；实际产品 pin 修复留到集中批次。

所有者指出缓存问题后，先清理了其他环境 74 个明确的 Cargo 缓存目录（逻辑 74.43 GiB），
另清理 VM 旧缓存 12.29 GiB 并回收文件系统空闲块。保留源码、根镜像、签名包、
原始 ELF、日志和回执。后续共用现有 target、禁用增量、限制构建并发，并在下一步骤前检查 20 GiB 底线。
基线二进制和 Mac bundles 使用 COW 冻结，未另建整套旧编译环境。
补查另外清理了旧 Xcode 中间缓存约 445 MiB，以及初始清单遗漏的 Runtime 独立
`target` 编译缓存约 12.69 GiB（分目录 `du` 数值）；宿主可用空间回到约 83 GiB。
后续 Apple 构建统一指定主仓 `target`，清理回执分别保存在
`xcode-cache-cleanup-followup-results.json` 和 `runtime-cache-cleanup-followup-results.json`。

性能门禁尚未通过：只冻结了修复前二进制；还须在相同宿主/驱动/输入且安静负载下交错比较修复前后，
不能以本次有并发任务的耗时或历史微基准代替回归报告。

## 证据入口与下一步

原始文件位于 `target/release-qa-20261201/` 与 `target/local-ci/io/release-qa-20261201/`。
重要入口为 `campaign.json`、`round1-sources.json`、各流程 `summary.json`/`result.json`、
gVisor audited/comparison 目录、模拟器 xcresult 和 `baseline-binaries/identity.json`。
输入或等待策略纠正前的失败目录均保留。

下一阶段集中处理实际失败及过时断言，按影响范围局部回归；验证通过后更新实际配对 pin、提交并推送。
随后执行完整最终轮并报告通过、失败、跳过、阻塞及性能结果。此记录不授权发版、打 tag 或上传商店。
