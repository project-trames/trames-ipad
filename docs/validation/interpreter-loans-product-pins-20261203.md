# 解释器跨 slice 读缓存复用与产品 pin（2026-12-03）

Runtime `499164ef0d648b9225ebc2b02d64473a7f6d7f10` 在 `df2ce926` 批量解码基础上保留同一已准入 View 内的稳定读地址缓存。下一次 CPU 进入时统一核对不复用的执行期身份；新 View、重新准入、硬件模式与异常展开都会阻止旧缓存使用。缓存不持有页所有权，View 销毁之后不会解引用旧指针。

读写占用表分开。每次退出仍结束写页借用并发布修改版本；下一次写入仍经过原有 COW、驻留计费和脏页记录。普通读指令没有新增版本读取、屏障或锁。可写未物化零页隔离仍保留。

Apple 四轮交错对照：固定短 slice 微基准快 3.1%–11.6%；code-server --version 单 CPU 4.942 → 4.933 秒，四 CPU 4.371 → 4.309 秒；gzip 1713.443 → 1702.832 ms。应用小幅差异按波动看待，不声称显著整体提速；微基准不含 guest syscall 内核处理。

Apple/Linux 各 92 个解释器单测与 6 个集成测试通过；内存单测分别 361/365 项通过（各 3 项忽略）、集成各 7 项通过。Apple/Linux 差分分别 154/159 项、严格 Clippy、iOS device/simulator memory/interpreter 检查以及实际 CLI 构建通过。最后额外核对了旧 View 和页所有者销毁后，将带未使用读地址的 Engine 移到另一宿主线程的路径。

iPad、Mac、Linux、Android Runtime pin 同步到该提交并通过现有边界检查。未安装、上传产品或重复无关网络/图形验收。带读计费文件页仍走原路径，因为驻留计费可在字节仍存活时被回收，后续准入优化必须保留重新计费语义。

[实现与原始验证记录](https://github.com/project-trames/trames-runtime/blob/499164ef0d648b9225ebc2b02d64473a7f6d7f10/docs/validation/interpreter-loans-20261203.md)。
