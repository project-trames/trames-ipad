# 跨仓 Release QA 脚手架

所有者已授权执行跨产品完整测试及集中修复，首轮发现记录见
[release-qa-20261201-round1.md](../../docs/validation/release-qa-20261201-round1.md)。
本轮 iPad 使用模拟器，Android 产品及真机暂不执行；最终完整复测和报告仍须单独完成。
默认入口仍只生成计划；手动脚手架自测工作流不启动产品验收。

## 范围与入口

统一入口在 iPad 主仓的 `scripts/run-release-gate.py`，兼容 Python 3.9+，不新增 Python 依赖。
所有配置都在本目录，避免在多个产品仓复制一套测试调度代码。

| 名称 | 默认路径（相对 `--root`） | 覆盖 |
| --- | --- | --- |
| ipad | `.` | iPad 产品、FFI、解释器集成与真机 |
| runtime | `runtime` | 共享内核、内存、CPU、图形、gVisor、性能与 sanitizer |
| cli | `cli` | 共享前端原有 Linux/macOS 检查 |
| mac | `../trames-mac` | Mac 产品构建、HVF、桌面、容器与生命周期 |
| linux | `../trames-linux` | Linux 产品、KVM、应用、系统服务、显示和硬件 |
| android | `../trames-android` | 软件 CPU、APK 和 Android app-UID 真机验收 |
| private | `../trames-private` | 指定版本的发行材料与真机证据索引；当前不是 Git 仓库 |

可用 `--repo runtime=/path/to/trames-runtime`、`--repo cli=/path/to/trames-cli`
或任意其他仓库名称覆盖路径。各产品自己的 runtime/cli 子模块也递归记录实际身份；
顶层 override 不会改动产品的子模块 pin。community 属于社区材料，不属于产品运行时验收。

```sh
# 只打印完整的跨宿主/跨引擎矩阵，不创建输出文件，不执行测试
python3 scripts/run-release-gate.py --hosts all --list

# 生成全部计划与明确的缺口清单；不会启动构建、guest、浏览器或设备
python3 scripts/run-release-gate.py --hosts all --dry-run

# 只查看 Linux 产品与共享组件
python3 scripts/run-release-gate.py --repositories linux,runtime,cli --hosts linux --list

# 使用独立共享组件检出目录
python3 scripts/run-release-gate.py --repo runtime=../trames-runtime --repo cli=../trames-cli --list
```

`--tier N` 累计包含 Tier 0 到 N，默认 3。
`--engines interpreter,hvf` 过滤 CPU 引擎；无 CPU 引擎的构建/静态检查仍保留。
当前支持的 CPU 矩阵为 macOS Interpreter/HVF、Linux Interpreter/JIT/KVM，
Windows 仅为 Android 设备/构建调度宿主。JIT 指 Software JIT，HVF/KVM 验收各自独立。
设备任务用 `engine_hosts` 显式声明调度宿主，例如 Mac 可以控制 Android 真机上的 JIT；
此时引擎描述设备执行路径。Windows 进程清理与 PowerShell 执行适配仍待验证。
`--only` 使用 `--list` 中宿主后缀之前的精确 task ID，例如 `cli.verify`。
所有过滤条件都会写入回执；局部通过只表示选定范围通过。

## 已接入与待接入

`manifest.json` 的每项测试具有稳定 ID、所属仓库、Tier、宿主和引擎，以及以下三者之一：

- `argv`：无 shell 拼接的参数数组，退出码和声明的 JSON 断言共同决定结果。
- `workflow`：委托已有 `scripts/run-local-ci.py` 执行原工作流的 shell 步骤，复用原有断点机制。
- `blocked`：尚未接好的适配器或验收条件，必须写出具体原因；运行时保持阻断。

目前可调度各仓格式检查、runtime 执行边界检查，以及 CLI verify、runtime software-jit、
Mac build、Android software-cpu 原有工作流。工作流中的工具链/系统包/cache actions
不由本入口安装；执行机需预先具备原工作流要求的环境。
原工作流的有条件步骤、矩阵变量和 PowerShell 不能直接交给 bash 本地适配器，
清单已经为这些入口保留明确的阻断项，没有删除原测试来制造可执行状态。

后续实施需要完成以下适配，再去掉相应 `blocked`：

1. 给真实应用脚本绑定生产引擎和不可变 fixture，并隔离运行 store。
2. 对 code-server 强制检查 `result.json` 的 `browser.opened_file`、
   `browser.reopened_file`、`browser.editing_verified`、`browser.terminal_verified`。
3. 给 Wayland/vkcube 补齐实际呈现帧及 Apple 原生像素验收。现有 `wayland.py`
   只证明协议/FFI/帧生命周期，不能替代像素验证。
4. 以原生 Linux 相同 ELF 与完整 inventory 建立 gVisor 精确用例分类，
   保留原有 XML/退出状态核验，并补齐 JIT/KVM transport。
5. 实现明确持久化边界的强杀恢复测试；冻结可比性能基线及原始样本。
6. 按本轮范围绑定 iPad 模拟器；真机与 Android 产品验收不计为本轮通过项。

`gvisor.json` 和 `performance.json` 是待填充的基线契约，当前 `baseline_ready=false`。
它们尚未驱动测试或做结果分类，关联任务保持 blocked。
不能把空 required、空 xfail、未比较的性能数据或已有截图解释为验收通过。

## 执行与证据协议

实际执行必须添加 `--execute`，且只能选择当前宿主。不会通过 SSH 自动部署到其他机器。
完整矩阵需要在对应宿主分别运行；当前没有跨宿主合并成发版许可的实现。
脚手架不打 tag、不上传安装包、不修改商店信息。

```sh
# 以下命令会运行真实 CLI 检查
python3 scripts/run-release-gate.py --only cli.verify --execute --resume
```

扩展任务时，外部二进制、rootfs、包树、原生参考与基线必须声明在 `inputs` 中，
再通过 `--input NAME=/absolute/path` 传入。文件或目录内容参与指纹，缺失时阻断。
不要对既有用户 store 进行破坏性测试；执行适配器负责从 fixture 创建独立 store 并清理。

路径占位符支持 `{root}`、`{repository}`、`{repo:NAME}`、`{input:NAME}`、
`{output}`、`{engine}`、`{host}`、`{python}`，只做字面替换，不做 shell 展开。
引擎占位符必须接入实际 backend 选择，不能仅写日志或设置未消费的环境变量。
例如 JSON 验收契约为：

```json
{
  "evidence": [
    {
      "path": "{output}/result.json",
      "checks": [
        {"pointer": ["browser", "opened_file"], "equals": true},
        {"pointer": ["browser", "reopened_file"], "equals": true},
        {"pointer": ["browser", "editing_verified"], "equals": true},
        {"pointer": ["browser", "terminal_verified"], "equals": true}
      ]
    }
  ]
}
```

默认输出在忽略提交的 `target/release-gate/`：

- `summary.json` / `summary.md`：当前选择范围的总回执。
- `runs/<UTC时间+唯一ID>/summary.json`：每次运行的归档回执。
- `runs/<ID>/<task.host.engine>/`：原始 stdout/stderr、单项结果与声明的验收证据。
- `workflow-cache/<task.host.engine>/<输入指纹>/`：已有本地 CI 的步骤日志与续跑状态。

指纹包含实际 tracked/untracked 源文件、执行位/符号链接、递归子模块 HEAD/源码、
入口与清单、宿主/Python、执行时 Rust 版本、环境摘要及显式 fixture 内容。
日志不保存环境变量明文；各应用原始日志仍须按原测试的数据处理要求管理。
源码在执行中变化会使结果 invalidated，并停止后续任务；失败项重跑不改变旧日志。

`--resume` 只复用指纹匹配且日志/JSON 证据 SHA-256 全部仍匹配的成功项。
工作流任务不复用外层 PASS，而是交给原有本地 CI 核对步骤，避免丢失构建产物。
当前跨仓依赖按整个所选范围保守失效；尚未实现 crate 级依赖裁剪。
工具链、SDK、GPU driver 等额外身份须在接入对应适配器时绑定，当前结果不构成发版许可。

隔离构建前先清理其他环境的旧编译缓存，保留源码、输入、基线二进制和测试证据，
将删除目录和实际结果写入回执。Apple 共用主仓 `target`，Linux 共用本轮已有 target；
禁止增量编译，主构建最多 2 个 jobs，下一步骤前检查至少 20 GiB 可用空间。
不因重跑或诊断再复制整套编译环境。

状态区分 planned、not_run、blocked、passed、failed、timed_out、infrastructure_error、
invalidated 和 interrupted。只有实际执行且所选项全部 passed 才置 `passed=true`。
执行存在阻断/失败返回 1，配置错误返回 2，用户中断返回 130；计划生成成功返回 0，
但 `passed` 始终为 false。超时/中断终止测试进程组，避免后台 guest 残留。

## 本阶段验证

```sh
PYTHONDONTWRITEBYTECODE=1 python3 tests/release-gate/harness_test.py
```

仅创建临时 Git 仓库和假工作负载，检查计划隔离、断言、证据篡改、续跑失效、
源码变化、子模块身份、超时清理、矩阵和 schema，不构建 Trames、不启动 guest 或设备。
手动工作流 `.github/workflows/release-qa-scaffold.yml` 仅在 macOS/Linux 跑这些自测和清单检查。
