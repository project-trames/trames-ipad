# 解释器文件页读取缓存与产品 pin（2026-12-03）

Runtime `cc37f5866b00f4d5c0cf57b9b6e108b704564ef6` 在 `499164ef` 的 View 内读缓存复用基础上，为带读计费文件映射加入 512 项元数据缓存。命中后仍使用原有驻留计费检查与读访问保护；回收、额度不足、权限变化及 EOF 返回原有精确检查路径，不导出文件页原始字节指针。写借用和 acquire 操作保留原有边界。

文件读取使用独立尾调用入口，已拒绝缓存的页直接走原 checked 路径，避免给普通匿名内存处理函数引入临时缓冲和额外调用。可写未物化零页不影响其他稳定缓存的修复保持启用，不以应用统计是否显著获益为条件。

Apple 四轮交错对照：固定文件读取微基准快 1.49–1.91 倍；code-server --version 1 CPU 5.008 → 5.010 秒，4 CPU 4.397 → 4.455 秒。局部读取加速不等于同幅度的应用启动加速；应用结果、匿名内存对照及全部中间回退记录见下方报告。

Apple/Linux 各 96 个解释器单测与 6 个集成测试通过；内存单测分别 362/366 项通过（各 3 项忽略）、集成各 7 项通过。Apple/Linux 差分分别 154/159 项、严格 Clippy、iOS device/simulator memory/interpreter 检查及实际 CLI 构建通过。内存生产代码未变后的结果直接复用。

iPad、Mac、Linux、Android 的 Runtime pin 同步并通过现有边界检查。未安装或上传产品，未重复无关网络/图形验收。

[实现、原始验证和五个优化方向的完成记录](https://github.com/project-trames/trames-runtime/blob/cc37f5866b00f4d5c0cf57b9b6e108b704564ef6/docs/validation/interpreter-backed-20261203.md)。
