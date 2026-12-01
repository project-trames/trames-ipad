# prctl 补齐与内核测试修复

Runtime `7fc4360c0011d2f1b54aeb2b17d7db8e6fd9fb5f` 已修复此前 membarrier、
seccomp identity 和未实现 syscall 的三项测试失败，并补齐 prctl。
具体结果、原始失败与重复验证见[Runtime 验收记录](../../runtime/docs/validation/prctl-conformance-20261201.md)；
发布版本见[四产品 pin](prctl-conformance-product-pins-20261201.md)。

这些 fixture 将“共享轮次预算/全局调用量”误当成“每个任务均已完成调用”，且有重复使用
耗尽绝对预算的问题。现在以 guest 完成标记和原有总调用量为等待条件，随后检查原来的
返回值、过滤决策次数、零 checkpoint 等断言。未通过等待“正确结果”来掩盖错误。
完整回归进一步修正了调度、dup/close、TSYNC、socket 完成和 VM 观察门闩的同类等待问题。
生产调度与并发策略没有为了测试添加锁、优先级或新线程。

`prctl` 新增 8 个命令：GET/SET_TIMING、SET/GET_TIMERSLACK、PERF_EVENTS_DISABLE/
ENABLE、GET_TID_ADDRESS、GET_AUXV。只作用于 guest 的实际线程、镜像和事件资源，
支持缺页后续传与 fork/exec 语义；perf 启停依据创建者及继承事件，而非按被观察目标选择。
[完整覆盖、未支持选项、Linux ABI 参考与开销](../../runtime/docs/architecture/prctl.md)。

这次没有重测全部应用性能门槛，也没有更新此前 build56 的安装结果；旧性能负结果和
无线安装失败继续保留。兼容性语义没有增加运行时开关，源码回退以配对版本为界。

最终 Apple/Linux 完整 conformance **各566通过、0失败、7项手动忽略**；另20个独立
进程、每进程11项重复验证全部通过。相关库回归、双端严格lint、四产品编译和iOS
device/simulator FFI检查通过。旧失败日志、隔离复跑及所有中间失败保留在回执中。
