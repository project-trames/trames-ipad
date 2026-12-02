# KVM 遗留修复与定向复测（2026-12-02）

本批处理 KVM 计数器、匿名内存准入与缓存地址空间切换，保留原始应用、库和 syscall 指令。复用既有 Apple/Linux Cargo 缓存、Lima ARM64 Linux 4 KiB KVM 环境及原始 Debian/gVisor/code-server 夹具。没有重跑完整发版矩阵，也没有安装或上传 IPA。

## 已合入的共享内存接口

Runtime `23fbc2a75343be6491774be5847b3c5744f69921` 增加对已准入私有 RW 匿名范围的只读查询。按范围记录准入时的 COW 代次：准入后的 fork 会撤销资格，准入前已发生的 fork 不会永久禁用后续新分配的内存。部分保护/解除映射、RSS 额度、cgroup 与 userfault 继续走原有逐页路径。查询不创建描述符、不接触页面、不为未访问页收费。

Apple 内存单测 333 passed / 3 ignored；ARM64 Linux 336 passed / 3 ignored。Apple host 的 KVM cfg 构建及 Linux KVM Clippy（warnings denied）通过。Mac、Android、Linux 与 iPad 配套 pin 同步到同一 Runtime 提交；Android 未执行本轮平台测试。

## KVM 实现

- `View::check` 会物化单页；将既有匿名范围准入移到它之前，避免第一笔访问先建立独立页而永久排除规范范围。
- 符合共享 Runtime 资格的范围使用可选 2 MiB stage-1 block。部分 4 KiB 权限变化先撤销整块，再用原逐页路径重建；文件、共享、代码及需逐页发布的映射保留原路径。块映射不触碰数据，host 借用仍使用同一物理门控。
- 支持 `KVM_CAP_COUNTER_OFFSET` 的 VM 在创建任何 vCPU 前固定零偏移。宿主 CNTVCT/CNTFRQ 与多个 vCPU、重建 VM 的实际 guest 指令对齐；不支持的内核继续使用 SVC fallback。
- code-server 的只读宿主采样（54 个 user-mode 样本，诊断用途）发现缓存根切换时全量遍历 `Page` 的开销。删除这一无条件遍历，改用共享 Runtime 的 mapping/COW/source-retirement 代次和区间日志校验；过期 weak owner 仍在受影响映射检查中撤销。新增 inactive discard/replacement 回归，保留 ASID/TLBI 与 dirty epoch 发布。

两种 transport 的 36 项 KVM 库单测各通过，均执行真实硬件 ignored 项。包括宿主/guest 计数器、真实 CPU 写入尚无单页包装的远端页面、稀疏驻留、前后两次 fork 隔离、4 KiB 权限撤销、相邻 host 借用、失活根修改与存储退休。原本的 root 元数据上限和弱物理所有权保留。

## 原始负载与资格

候选 v4 的核心内存验收 77/77：原生参考与 SMCCC/MMIO × 1/2/4 核。时钟验收与独立审计 5/5，保留 45 秒原始观测；共享盘时钟资格复用上一批源码未变的通过结果。

v3、v4 的 vDSO 各 16/16：双 transport × 1/4 核 × ABI、signal、signal-fork、glibc public getrandom。实际 fallback 计数为 ABI 随机数 13 次、glibc 随机数 23 次、gettimeofday 0 次；不是仅凭返回值推断快路径。`tests/integration/vdso.py --expect-fast` 现在可要求 KVM 的实际 syscall 计数。

最终候选 v5（缓存根优化）的独立复测结果见下方最终回执；早期候选与诊断不冒充最终通过。原始 readv 的 2 GiB 缓冲、gVisor 的工作量/断言、30 秒预算与 code-server 的默认 10 秒握手均保留。没有序列化 io_uring 的独立 I/O，也没有人为制造 guest 竞态错误。

## 诊断与未关闭项

本批开始时的冻结基线（上一批 final-v5）的五项 gVisor 定向重跑为 1 passed / 4 timeout；这次 io_uring 顺序用例通过不意味着历史完成顺序波动已修复。其 flags=0 的独立请求仍可能乱序完成，保留原始断言结果。

大内存 readv 在放宽到 120 秒的独立诊断中，旧候选约 98 秒完成；加入准入顺序/块映射的 v3 约 54 秒完成，其中约 42 秒后才进入 readv。30 秒资格仍失败。这些放宽预算的结果只用于排除死锁和分解耗时。

v4 code-server 文件打开、编辑、重开及实际文件保存通过，终端命令发送后预期文件不存在，仍失败。v4 结束后才启动独立内存诊断构建；完整源码、命令、顺序与计时保留。JIT code-server 握手继续保持此前停靠，不纳入本批 KVM 通过项。

## 证据与构建身份

[结构化回执及逐文件 SHA](kvm-followup-20261202.json) 绑定压缩原始日志、命令、XML、原始 ELF hash、源文件 hash、构建结果与冻结产物。生产最终候选为 `a88233eacd7337c62be2f09000c66778b9922db07739df3989f8adb56ea0cc4d`。源码快照复用原构建目录，其 Git 基线不能代表工作树；逐文件 manifest 记录了实际测试源代码。最终配套 Runtime pin 是上述已推送提交，元数据同步不作为另一次完整产品验收。

阶段性候选、放宽超时诊断、原始失败及后续重试分别保留。没有新增 Cargo target 或 VM 镜像；保留最终冻结二进制与原缓存，废弃候选只在日志/指纹归档后清理。

## 最终复测与交付

最终 v5 冻结候选：核心内存 **77/77**、vDSO **16/16**，两种 transport 的硬件单测各 **36/36**。计数器未再变动，复用 v4 的 **5/5** 时钟验收。

| 原始遗留用例（4 核、jobs=2、30 秒） | SMCCC | MMIO |
| --- | --- | --- |
| `ReapedTaskNeverReportsPIDZero` | 超时 | 超时 |
| `BeneathRaceWithMount` | 通过，29.67 秒 | 超时 |
| `InRootRaceWithMount` | 超时 | 超时 |
| `readv.TruncatedAtMax` | 超时 | 超时 |
| `IOUringTest.ThreeREADVSingleEnterTest` | 通过 | 通过 |

完成顺序历史波动继续保留为未关闭；单次通过不等于修复。v5 code-server 实际文件保存/重开通过，终端命令已发送，但预期结果文件仍为 ENOENT，因此完整验收失败。该轮浏览器流程约 301 秒；不是通过或性能达标声明。

云端收尾修复单独提交：可移植解释器测试现在在 AArch64 要求原 ordered-loan 命中，在其他架构要求无此命中，保留原架构状态/结果断言；Apple 该测试与 all-target/all-feature Clippy 通过。依赖记录重新生成后 178 个已审阅包、126 份原许可证原文不变，仅更新既有 Cargo.lock 指纹。Mac 两个文件纯格式修正逐文件与原提交经 edition=2021 的 rustfmt 输出精确一致。上述断言/格式/元数据变化复用已通过的产品 CPU、内存、网络和图形结果。

最终 Runtime pin 为 `5c0f3ffe37e7a212368004a3c32abb1bd1f41f04`，包含基础 API 提交与 CI 收尾；KVM 生产修复提交保持 `74ca9a4`，后续 pin 只快进、不重写历史。最新云端任务状态另有回执，未把排队或运行中的任务计为通过。保留原有 iPad 59→60 工程改动，未纳入本批提交。

诊断记录中 `diagnostic-overlap.json` 的 reason 为不精确模板文案；其 `file_error=null`，控制器在 v4 全流程结束后才启动诊断构建。此字段没有作为失败或性能资格依据。
