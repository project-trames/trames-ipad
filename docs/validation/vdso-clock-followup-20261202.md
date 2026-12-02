# vDSO 与构建时钟后续修复（2026-12-02）

本批补齐 AArch64 vDSO 的常用时间快路径、getrandom ABI 与受控缓存，并将 Linux 构建验收的工作目录移入 VM 本地文件系统。功能专项 40/40、时钟矩阵 5/5、构建执行 90/90 通过；原先缺失的 6 个构建对比已取得性能资格。完整输入、构建指纹、日志与结果 SHA 见配套 JSON 和压缩证据。

## 实现

- 保留 `LINUX_2.6.39` 版本和 `__kernel_rt_sigreturn`；`clock_gettime` 覆盖 realtime、monotonic、raw、coarse 与 boottime，补充 `clock_getres`、`gettimeofday`。CPU/dynamic/无效 clock ID 继续走原系统调用。
- vvar 是只读、真正共享的文件映射。原 syscall worker 刷新同一发布页；读端以序列号确认一致性，校准超过 250ms、发布冲突或采样精度不足时回退系统调用。没有新增监视、协调或服务线程。
- fork 共享时钟发布；exec 保留原 monotonic/boottime 起点；预算暂停恢复保留原发布对象和序列，避免时钟归零及序列重用。Apple 软件执行使用现有连续计时接口；HVF 明确声明 awake-only 能力，realtime/boottime 保留 syscall，避免跨休眠旧读数。
- `__kernel_getrandom` 提供 opaque 参数查询、每线程整页状态和最多 512 字节的宿主 CSPRNG 批量缓存。状态使用现有 WIPEONFORK/DONTDUMP，已消费字节清零；大请求、特殊/不支持的参数和重入回退原系统调用。没有自建 PRNG 或算法级全局锁。
- 私有 fork 与暂停恢复推进共享随机数 generation，读端在填充及返回前检查，阻止信号处理函数中 fork、重新填充同一 opaque 状态后，旧调用错误复用已清除缓存。
- 生成器编译独立的 freestanding C 与信号返回汇编，拒绝额外分配节/GOT/PLT，并以 rustfmt 规范化生成文件；最终生成字节可重复。

## 共享盘时间戳

原失败包含原生 Linux，问题是 macOS 文件服务器与 VM 独立墙钟下的跨宿主时间域。默认构建/时钟测试现在在 `/var/tmp` 的 VM 本地文件系统运行，只把证据写入共享目录；构建预检拒绝共享文件系统工作目录，并保留写入/fsync/fstat 的未来 mtime 检查。原有严格 stderr、语义及日志 SHA 审计未放宽。`validate-clock.py --shared-work` 保留跨宿主诊断入口。

这解决验收工作目录混用时钟域的问题，不表示两台宿主的绝对墙钟已完全一致，也没有截断文件时间戳、改写应用时钟或关闭警告。


## 构建组结果

原始 12 个编译单元、1/2/4 CPU、原生/新旧 SMCCC/新旧 MMIO，保留 5 轮交错测量。完成 3 次原生校准、12 次预热、75 次测量，共 90 次；退出、语义、空 stderr、原始应用/库身份与全部证据 SHA 审计通过。本地工作文件系统预检 `max_future_ns=0`。

下表是 candidate/baseline 的中位数比值，低于 1 表示本组观察到的改善。6 组均未触发 1.08 退化阈值；不把观察到的差异单独归因于某个 vDSO 改动，也不外推其他工作负载。

| CPU | transport | work 比值 | 含启动 wall 比值 |
|---|---|---:|---:|
| 1 | mmio | 1.0001 | 1.0004 |
| 1 | smccc | 1.0041 | 1.0042 |
| 2 | mmio | 0.9152 | 0.9159 |
| 2 | smccc | 0.8968 | 0.8975 |
| 4 | mmio | 0.9156 | 0.9162 |
| 4 | smccc | 0.9033 | 0.9040 |

## 验证范围

| 验证 | 结果 |
|---|---|
| Apple 解释器，1/4 CPU，ABI + 信号 + 信号内 fork + glibc 公共接口 | 8/8 |
| Linux 解释器，1/4 CPU，同上 | 8/8 |
| Linux KVM，SMCCC/MMIO × 1/4 CPU，同上 | 16/16 |
| Linux 原生软件 JIT，1/4 CPU，同上 | 8/8 |
| Apple/Linux glibc 回归 | 各 18/18 |
| vDSO 单测 / 预算暂停恢复 / 真实 HVF 时间专项 | 5/5、1/1、1/1 |
| Apple counter 校准单测 | 1/1 |
| Apple CLI/FFI、共享 Runtime 受影响 crate、Linux 产品 Clippy `-D warnings`；iOS FFI release check | 通过 |
| Root/Runtime fmt、C `-Wall -Wextra -Werror`、Python 编译与生成器重现 | 通过 |
| 最终时钟矩阵 / 构建组采样与原严格审计 | 5/5、90/90；6 个 candidate 对比获资格 |

软件执行 ABI 探针的 100 余次直接随机数请求仅完成 13 次原系统调用；Apple/Linux 软件执行的 glibc 公共接口和 4 线程的 300 余次附加请求仅使总数升至 23，`gettimeofday` 未发生系统调用，证明新入口实际走到了缓存/时间快路径。所有 fork/exec、缓存部分消耗、校准过期及异常参数断言都保留。KVM 当前未提供 coherent counter sample，时间值/随机数获取保留原 syscall 回退（getres 不依赖计数器）；其 16 项结果证明 ABI/调用方兼容，不作为快路径或缓存命中证据。原始数据保存在 `target/vdso-20261202` 与 `target/local-ci/io/vdso-20261202`；构建复用既有 Apple/Linux Cargo 缓存。归档后清理了本批 16 个中间候选二进制（逻辑大小约 521MiB）及中止轮次的临时工作目录，保留最终候选和全部日志。

中间候选的性能采样因后续 fork/信号与 HVF 计数器能力修复而中止，记录保留，不计为最终性能结果。首次 iOS 检查误继承 macOS `SDKROOT`，已使用显式 iPhoneOS SDK 严格重跑，未放宽编译参数。Linux benchmark 脚本提交检查仅清除一处行末空白，Python AST 完全一致；测试版本与提交版本的源文件和 SHA 对照均已存档，因此未重复性能采样。

本批不代表完整发版矩阵重新通过：未执行 Android、真机 iPad 全量回归、真实宿主休眠或人工全局改钟，也未安装/上传新的 IPA。此前 code-server、KVM 边界用例及其他工作负载性能告警不因本批自动关闭。

共享实现细节：[Runtime vDSO 架构](../../runtime/docs/architecture/vdso.md)。

ABI 对照：[Linux arm64 vDSO 导出](https://github.com/torvalds/linux/blob/master/arch/arm64/kernel/vdso/vdso.lds.S)、[getrandom 查询结构](https://github.com/torvalds/linux/blob/master/include/uapi/linux/random.h)、[glibc getrandom 接入](https://github.com/bminor/glibc/blob/master/sysdeps/unix/sysv/linux/getrandom.c)。实现使用原宿主随机数系统调用，不移植 Linux 内核随机数生成算法。


## 提交

Runtime：`1ae09e7a0c328f276e46f4c43784c181a66a45fa`。配套产品：trames-mac `90d68a18`、trames-linux `1d0da75f`、trames-android `82a9c645`，均直接推送 main。iPad 主仓 pin 与本报告同批提交。
