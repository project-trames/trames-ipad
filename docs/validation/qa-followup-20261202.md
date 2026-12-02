# 复测遗留修复：Unix bind、musl构建与验收（2026-12-02）

本批修复并局部验证已知遗留项，未重新运行完整发版矩阵，不能替代[完整复测报告](release-retest-20261202.md)。App Store审核问题暂放；没有修改审核资料、重新上传或安装IPA。原有59→60版本号改动继续保留。

## 生产故障

普通Unix bind的内部等待被错误标为可中断。真实四线程程序400次bind：原生Linux没有EINTR，修复前KVM持久化存储出现52次；修复后SMCCC/MMIO × 1/4核 × 3轮全部通过，共4800次bind、0次EINTR。Apple解释器1/4核各400次通过。新增fixture及CI入口会检查持久化路径、caught signals和实际发布结果。

修复只改变普通LocalBind的等待分类，保留原OFD、地址、FUSE路径及原资源同步，不添加服务线程或串行化整个调用。Apple/Linux namespace测试13项、FUSE绑定/取消测试2项、受影响包clippy及iOS FFI release check通过。

## 构建与验收修正

| 项目 | 修正与验证 |
| --- | --- |
| musl CLI链接`__memcpy_chk`失败 | ARM64 musl C依赖误用了glibc头文件；先复用原musl toolchain，并明确绑定target CC/AR。静态CLI链接成功，实际guest程序执行成功。未添加兼容假符号或屏蔽FORTIFY。 |
| raw ICMP loopback断言 | 原生IPv4 raw socket先收到自己的请求；仅跳过精确匹配的请求，仍在原5秒总预算内校验实际响应、ID、payload和checksum。原生IPv4/IPv6与解释器1/4核通过。 |
| Vulkan lifecycle | 使用既有有界poll处理Pending，设备销毁/编译取消后仍校验无结果发布。真实lavapipe全例程通过。 |
| JIT计数与clippy | 正常计时关闭统计，另行启用统计核对786432条内存指令及输出/退休/零fallback；Native单测164通过、4 ignored。Apple/Linux clippy通过。 |
| allocator计数契约 | 混合线程/fork程序的所有header都可能进入共享region；要求实际使用准入内存路径，保留分配/释放/journal/多worker断言。owned-page单测继续严格要求direct loads、零load callback和页面身份不变；8个应用配置及该单测通过。 |
| systemd-nspawn夹具名称 | 去掉随机machine名称的尾部连字符；未改变产品systemd行为。 |
| 格式检查 | Runtime81个、产品FFI3个文件分别以纯格式提交处理；逐文件与原HEAD经rustfmt的输出精确比对。格式检查通过。 |

## containerd Shutdown契约

新Runtime下原始20轮shim用例先取得native/SMCCC1/4/MMIO1通过，MMIO4在第5轮Shutdown遇到EOF，原记录保留。原生2000轮严格响应对照通过，未把该对照当成EOF可以接受的依据。

核对[containerd 1.7.24客户端](https://github.com/containerd/containerd/blob/v1.7.24/runtime/v2/shim.go#L403)及其实际依赖[ttrpc 1.2.5](https://github.com/containerd/ttrpc/blob/v1.2.5/client.go#L463)后，验收对齐上游：仅允许Shutdown响应头之前干净关闭，继续验证Connect返回的原PID、完整响应或合法关闭，以及最终waitpid退出状态0。截断头/体和其他RPC的EOF仍失败，协议测试覆盖这些边界。

修正后完整native＋KVM四配置各20轮全部通过。不是生产I/O串行化或忽略shim崩溃；原程序、超时和退出检查保留。harness测试Apple19通过/1平台跳过，Linux20通过。

## 证据与限制

结构化回执：[qa-followup-20261202.json](qa-followup-20261202.json)。原始日志位于`target/qa-followup-20261202`和`target/local-ci/io/qa-followup-20261202`，压缩回执附带SHA。编译复用既有Apple/Linux缓存，没有新建Cargo缓存。

早期Linux解释器复测被另一个测试控制器恢复共享快照的旧文件干扰；其失败不计为最终结果，源码哈希受控的串行回归另行保留。参数错误、SDK选择错误、零用例filter和原断言失败均保留，不作为通过证据。

本批没有解决或复测全部遗留：Linux code-server的JIT握手保持此前停靠，KVM终端问题仍在；KVM gVisor的4个超时/完成顺序断言、性能阈值告警及共享盘build性能资格仍保留。glibc导出超时已由[后续修复](cli-export-followup-20261202.md)解决。Android和真机完整矩阵未执行。


共享盘时钟/构建性能资格已由[后续 vDSO 与时钟批次](vdso-clock-followup-20261202.md)补测关闭（5/5 时钟、90/90 构建执行及严格审计、6 个比较）。本记录的其他遗留项保持原状态。

KVM 计数器、匿名映射和缓存切换已由[后续定向修复](kvm-followup-20261202.md)交付；该批 77 项核心内存、16 组 vDSO 与双通道硬件回归通过。code-server 终端及原始 gVisor 超时仍未关闭，具体最终结果和云端收尾记录见该报告。
