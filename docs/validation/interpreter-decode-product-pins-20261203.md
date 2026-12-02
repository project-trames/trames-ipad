# 解释器批量冷解码与产品 pin（2026-12-03）

Runtime `df2ce926c634ec279e69fe7add5a76de674739ca` 在已发布的 `8e234538` 基础上增加同页最多 16 条的取指和解码，复用批内融合输入。未知 provider、可写代码及具有额外可观察取指行为的 Memory backing 仍逐条读取；View 对已规范化文件页复用现有加载、计费和访问边界。预解码不会提前执行访存或退休指令。

Apple 宿主四轮交错对照：固定冷解码量提速 1.48–1.79 倍；code-server --version 单 CPU 中位数 5.002 → 5.021 秒，四 CPU 4.426 → 4.328 秒，gzip 1691.435 → 1686.073 ms。应用结果基本持平或小幅波动，不据此声称显著启动提速。结构性减少解码重复工作仍保留。

Apple/Linux 的内存单测分别 360/364 项通过（各 3 项忽略），内存集成各 7 项通过；解释器各 90 个单测和 6 个集成测试通过（89 个全量加 1 个随后新增的定向测试）。Apple/Linux 差分分别 154/159 项、严格 Clippy、iOS device/simulator memory/interpreter 检查以及实际 CLI 构建通过。iPad、Mac、Linux、Android pin 快进到同一 Runtime，并通过各自现有边界检查；未重新构建 APK、安装或上传产品，也未重复无关网络/图形验收。

[实现与原始验证记录](https://github.com/project-trames/trames-runtime/blob/df2ce926c634ec279e69fe7add5a76de674739ca/docs/validation/interpreter-decode-20261203.md)。跨 syscall DataTlb 复用与带计费文件数据页准入仍在后续工作范围内。
