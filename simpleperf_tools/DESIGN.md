# Simpleperf 工具设计

本文记录 `simpleperf_tools_26.12.13` 的当前设计和开发时需要保留的行为。后续修改先从本文定位模块，再核对当前代码。[README.md](README.md) 面向使用者。上级目录的 [26.12.12 开发跟踪](../simpleperf_tools_26.12.12_tracking.md) 和旧脚本用于追溯方案来源。

## 范围和模块

工具面向 Windows x64，四个入口分别负责一次全系统录制并按进程出报告、App 冷启动录制、离线转换和 `stat` 计数。使用者通过 TOML 保存可重复使用的机型与场景参数。

| 文件或目录 | 职责 |
| --- | --- |
| [simpleperf-start.ps1](simpleperf-start.ps1) | 从 `$PSScriptRoot` 找到随附 Python，用 `-B` 启动 Python 入口，转发参数和退出码。 |
| [cli.py](cli.py) | CLI、ADB 设备选择和准备、采集编排、输出位置和运行状态。 |
| [settings.py](settings.py) | TOML 的发现、路径解析和默认值校验。`load_settings()` 把采集参数转换为结构化配置。 |
| [reports.py](reports.py) | 构建符号缓存、读取样本和进程清单、调用 NDK 随附的报告工具。 |
| [tool_runtime.py](tool_runtime.py) | 本机依赖路径、子进程执行、终端日志、输出目录占用检查和 JSON 写入。 |
| [profiles](profiles) | 机型和场景配置。复制 [raphael_camera.toml](profiles/raphael_camera.toml) 可新增配置。 |

工具随附 Python 3.12.10 和精简版 `android-ndk-r30`。Python 提供标准库 `tomllib`，NDK 提供 Windows Simpleperf 和报告 DLL、各 ABI 的 Android 二进制、官方报告脚本和 LLVM 工具。构建符号缓存使用 `llvm-readelf.exe`。`record`、`app` 和 `stat` 依赖当前进程 `Path` 中的 `adb.exe`，在初始化设备时查找。`report`、`-h` 和 `-l` 无需 ADB。

## CLI 和路径约定

- `-h` 显示子命令、通用参数、启动脚本和配置目录的位置。帮助流程在解析参数时结束。`-l` / `--list-profiles` 负责扫描工具自身的 `profiles`，通常显示文件名，遇到同名文件时显示相对于 `profiles` 的路径。两种操作都无需设备。
- `-c` / `--config` 写在子命令之后。`-c raphael_camera.toml` 优先匹配工具自带配置。用 `-c .\raphael_camera.toml` 明确选当前目录的文件，也支持绝对路径。省略配置时使用代码中的默认值，`report` 默认只出 `all` 视图。
- `load_settings()` 按子命令读取配置。顶层键名统一检查，配置节在相应子命令使用时才校验。`report` 读取 `[targets]`，`stat` 只解析 `stat.scopes` 引用的进程目标，`app` 在需要推断包名时读取 `targets.app`。
- `report --use-run-targets` 从 `perf.data` 同目录下的 `run.json` 读取录制目标，与 `-c` 互斥。使用 `record` 的 `targets` 原样重出视图。`app` 的录制始终重出一个 `all` 视图，兼容旧版保存了完整配置目标的 `run.json`。
- 四个子命令省略 `-o` / `--output-dir` 时，在**调用时的当前工作目录**创建独立结果目录。前缀分别是 `record_`、`app_`、`stat_`、`reports_`，名称还含时间戳和随机后缀。
- 命令行传入的相对输入路径和输出路径以当前工作目录为准。TOML 的 `symbol_dirs` 相对路径以 TOML 所在目录为准。随附的配置和二进制以工具目录为准，工具加入 `Path` 后仍遵守这些规则。
- 显式输出目录必须是新目录或空目录。通过独占创建 `run.json` 或 `summary.json` 占用本次运行目录。更新 JSON 时先写临时文件，再替换目标文件。
- 在线运行显示配置来源和每次采集的实际设备端命令。在线和离线出图都在读取样本前打印输入、输出、符号和视图条件，配置来源可以是内置默认值、TOML 或录制的 `run.json`。
- 自有日志通过 `tool_runtime.log()` 逐个检查输出流是否连接终端。Windows 控制台启用 VT 后使用 ANSI 颜色，重定向的输出流及设置了非空 `NO_COLOR` 时使用纯文本。ADB 和 NDK 子进程沿用原来的标准输出和错误流处理方式。

## 在线采集

### 公共设备流程

`-s`（`--serial`）优先于 `device.serial`。都为空时，只在恰好有一台已授权的在线设备时自动选择。采集命令和数据拉取明确使用 `adb -s`。设备对象保存从 `Path` 找到的 ADB 绝对路径，符号缓存中的 NDK ADB 助手复用该路径及设备序列号。

全局 `record` 和包含 `all` 的 `stat` 需要 root。`device.root = "auto"` 在这些模式下按需尝试 `adb root`，`"always"` 在设备尚未 root 时尝试提权，`"never"` 沿用设备当前状态。根据设备报告的 ABI 选用 Android Simpleperf，使用 ABI 和二进制哈希生成远端可执行文件名。推送到唯一的临时路径后再更名，后续可以复用同版本二进制。

### `record` 和 `app`

1. `record` 只执行一次 `simpleperf record -a`。`[targets]` 用于报告阶段，从这一次全局采样生成 App、provider、cameraserver 等视图。目标尚未启动或没有样本时，全局视图仍可生成。
2. `app` 使用 `simpleperf record --app <包名>`。包名依次取 `--package`、`[app].package`、单一的 `targets.app`。检测到 App 已运行时提示先停掉。等待进程后由使用者手动启动 App。在线冷启动报告只生成 `all` 视图，范围由这份 App 录制决定。
3. 每次录制使用唯一的设备端数据路径。将样本拉到本地 `perf.data.partial`，检查文件非空后替换为 `perf.data` 并打印其路径，再按明确路径删除设备上的本次临时数据。拉取失败时保留设备端数据路径，便于恢复。
4. 默认用录制内已有的符号。`--symbol-cache` 启用 NDK 缓存构建器，先从 `symbol_dirs` 查找，再从工具目录的 `symbol_cache/` 按 build ID 复用，最后从同一台设备补齐。共享库只保存带 build ID 的 ELF，启用缓存的运行仍有独立的 `binary_cache/` 和 `build_id_list`。同卷优先用硬链接，其他情况复制。缓存文件用临时文件原子替换。`kallsyms` 和无 build ID 的文件只保留在本次输出。构建缺项时仍会出报告，`run.json` 将运行标记为 `partial`。root 状态下尝试获取设备的 `/proc/kallsyms`。
5. 在线和离线出图共用 `generate_reports()`。`--no-report` 跳过报告生成，在 `run.json` 中记为 `report_status = "skipped"`。同时传 `--symbol-cache` 时仍会构建缓存。可以用已落盘的 `perf.data` 和它同级已有的 `binary_cache` 重跑 `report`。

### `stat`

省略配置范围时 `stat.scopes` 默认为 `["all"]`。可重复的 `--scope` 覆盖配置范围。`all`、单个 `[targets]` 名称和逗号分隔的多目标组各是一个窗口。在一个窗口里，多目标共用一次 PID 查找和一条 `-p PID1,PID2,... --per-thread --csv` 命令。每个事件组独立执行。整机窗口使用 `-a`，单目标窗口保留聚合 `-p` 输出。CPU 组默认用 `--group` 采集 `cpu-cycles` 和 `instructions`，配置过的内存／缓存组用 `-e`。内存／缓存事件的可用性与含义由设备 PMU 决定。

整机和单目标窗口按 `<范围>_<事件组>.txt` 保存 stdout 和 stderr。多目标窗口按 `<目标+目标>_<事件组>.csv` 保存 Simpleperf 的原始逐线程输出，并在 `run.json` 中按 PID 和事件汇总数值，保留原有单位。`target_pids` 保存目标与实际 PID 的关系。部分目标或 PID 缺少计数时保留其余结果并标记 `partial`。已有计数的 PID 缺少部分事件时也标记 `partial`，在 `missing_counter_events` 中按 PID 记录缺失事件。事件计数为 `0` 时视为有数据。无匹配进程的窗口标记 `no_process`，某项失败时仍继续后续项。每项记录设备端参数和返回状态。

## 报告和产物

- `report` 读取宿主机上已有的 `perf.data`，离线生成报告。缓存始终从 **`perf.data` 同目录下的 `binary_cache`** 取用。缺少缓存时使用录制中已有的符号。在线构建的缓存和报告输出目录是不同用途的位置。
- 随附 r30 的 `report_html.py` 在自己的工作目录查找 `binary_cache`，Windows 原生报告工具对路径编码也有约束。因此报告子进程在输入目录运行，向 NDK 工具传入相对数据文件名，向输出端传入已解析的路径。文本报告的 stdout 由 Python 写入目标文件。这样输入目录和输出目录分离时，仍能找到原始样本及其缓存，并支持带空格或中文的目录路径。
- `ReportLib` 从同一份录制按 `(PID, 进程名)` 和事件统计样本数。配置匹配进程全名、可执行文件名或包名对应的 `包名:子进程`。对命中的实际进程名构造 `--include-process-name` 过滤器，用于所有报告格式。全局视图读取全量样本。
- 每个有样本的视图生成 `report.txt`、`report_g.txt` 和带事件切换功能的 `report.html`。两个 HTML 生成器都读取原始 `perf.data`，Inferno 的火焰图 SVG 嵌在 HTML 内。按整份录制实际出现的事件数决定命名，单事件用 `flamegraph.html`，多事件时各视图按实际有样本的事件生成 `flamegraph_<事件>.html`。文件名中的特殊字符用下划线替换，重名时追加数字后缀。`--trace-offcpu` 录制继续生成一份按线程展示的 `flamegraph.html`。
- [随附的 Inferno](android-ndk-r30/simpleperf/inferno/inferno.py) 有一处本地改动，增加了 `--event-name`。多事件时，每张独立火焰图调用一次 Inferno，读取原始 `perf.data` 并在汇总调用栈前按原始事件名过滤。更新随附 NDK 时需要保留这项改动，或验证新版提供等价过滤。
- 在线录制把 `perf.data`、`run.json` 和已生成的 `reports/` 保存在一次运行目录内。`--symbol-cache` 会加入本次的 `binary_cache/`。`run.json` 记录设备、模式、命令和运行状态。`summary.json` 记录输入、缓存、各视图的进程和样本数，以及 `generated`、`no_samples` 或 `failed` 状态。零样本视图保留在摘要中。
- 报告生成中途按 Ctrl+C 时，已生成的文件会留在输出目录，`summary.json` 可能尚未写入这些视图的状态。可以用原来的 `perf.data` 通过 `report -o` 指定新目录重跑。

## 后续验证入口

开发阶段用旧工具目录的一份 `perf.data` 实测了离线出图、同一录制的进程过滤、无匹配样本、空格及中文目录、独立输出目录，以及 PowerShell 7 和 Windows PowerShell 5.1 下的启动方式。用模拟 ADB 检查了在线命令流程和符号缓存的序列号绑定。

- 改 CLI 或路径时，从工具目录之外运行 `-h`、`-l` 和 `report`，分别验证内置配置短名、明确的本地配置路径、默认输出位置和 `-o` 覆盖。
- 改报告时，用已有的 `perf.data` 验证全局视图、一个命中目标、一个无样本目标，并检查输入旁边的缓存能被独立输出目录中的报告使用。
- 改独立火焰图时，分别用单事件和双事件录制验证文件名、每张图的样本数和事件权重。双事件录制加一个只命中单事件的视图，并核对该视图只生成对应事件的图。
- 改终端日志时，在 Windows 控制台验证颜色和恢复默认颜色，再检查 `NO_COLOR` 以及重定向后的 stdout 和 stderr 是否为纯文本。
- 改在线流程时，复核设备选择、一次全局录制、冷启动等待、失败恢复和 `stat` 的部分结果。设备端权限、实际采样效果、符号覆盖和 PMU 事件仍需要对应真机验证。
