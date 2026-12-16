# Android Simpleperf 工具

在 Windows x64 上使用。工具随附 Python 和精简版 NDK，可以从其他工作目录调用启动器。`record`、`app` 和 `stat` 使用当前环境 `Path` 中的 `adb.exe`。离线 `report`、`-h` 和 `-l` 无需 ADB。PowerShell 只负责启动随附的 Python。换机型或测试场景时，复制一份 [TOML 配置](profiles/raphael_camera.toml)，修改其中的包名、进程名、事件和采样参数。

## 使用

在工具目录执行以下命令。

| 功能 | 命令 |
| --- | --- |
| 列出工具自带的 TOML 配置 | `.\simpleperf-start.ps1 -l` |
| 一次全局采集并按进程出报告 | `.\simpleperf-start.ps1 record --config .\profiles\raphael_camera.toml` |
| App 冷启动采样 | `.\simpleperf-start.ps1 app --config .\profiles\raphael_camera.toml` |
| 事件计数 | `.\simpleperf-start.ps1 stat --config .\profiles\raphael_camera.toml` |
| 离线重出报告 | `.\simpleperf-start.ps1 report 'D:\capture\perf.data' --config .\profiles\raphael_camera.toml -o 'D:\capture\new-reports'` |

用 `-h` 查看子命令、通用参数和工具位置，用 `report -h` 等方式查看单个子命令的选项。`-c` 是 `--config` 的缩写。省略配置时使用程序内置默认值。多台设备同时在线时，用 `-s`（`--serial`）或配置中的 `device.serial` 指定设备，例如 `simpleperf-start.ps1 stat -s DEVICE_SERIAL --scope all`。`-o` 可以指定一个新目录或空目录。

启动采集时会显示配置来源、输出目录和实际设备端命令。生成报告前会显示配置来源、输入文件、输出位置、符号来源和各视图的进程筛选条件。

工具自身的终端日志用青色显示配置和进度，绿色显示成功，黄色显示警告，红色显示错误。重定向的日志使用纯文本。在 PowerShell 中设置 `$env:NO_COLOR = '1'` 可关闭终端颜色，设置 `$env:NO_COLOR = ''` 可恢复。

各子命令只校验自己使用的 TOML 配置。未知顶层字段以及使用到的配置节中的未知字段会报出键名，例如 `stat.duration_second`。离线 `report` 使用 `[targets]`。

将本工具的目录加入用户 `Path` 后，可以从其他目录在 PowerShell 里直接运行 `simpleperf-start.ps1`。下文示例采用这种写法。在工具目录直接运行时也可以用 `.\simpleperf-start.ps1`。`-l`（`--list-profiles`）显示启动脚本、配置目录和目录里的 TOML 文件名。同名的随附配置会显示相对于 `profiles` 的路径。用 `-c raphael_camera.toml` 优先选随附配置，用 `-c .\raphael_camera.toml` 明确选当前目录里的文件。

命令行给出的输入和输出相对路径以调用时的当前目录为准，例如 `simpleperf-start.ps1 report .\perf.data -o .\reports`。

如果当前 Windows PowerShell 的执行策略禁止运行 PS1，可以直接使用随附的 Python，例如 `.\Python-3.12.10\python.exe -B .\cli.py record --config .\profiles\raphael_camera.toml`。

- **全局采集**只执行一次 `record -a`。`[targets]` 决定从同一份 `perf.data` 输出哪些进程视图。`all` 是整机视图。进程名可以含空格，例如 `provider = "cameraHostService ARM HEST"`。一个视图也可以用字符串数组匹配多个名称，例如 `provider = ["provider_a", "provider_b"]`。包名也能匹配对应的 `包名:子进程`。没有样本的视图会在 `summary.json` 中标为 `no_samples`。
- **冷启动**需要手动停止目标 App，再运行 `app`。等 Simpleperf 显示等待进程以后，手动打开 App。用 `--package` 可以临时覆盖包名。冷启动超时预算包括 `launch_timeout_seconds`、采样时长及 adb 余量。使用普通 `adbd` 时，App 需要是可调试或允许 shell 剖析的应用。
- **离线报告**可以在设备断开时运行。默认在当前工作目录创建一个 `reports_…` 目录。`-c` 读取 TOML 的 `[targets]` 以追加进程视图，省略时只生成 `all`。事件从 `perf.data` 的样本读取。存在 `perf.data` 同级的 `binary_cache` 时会自动用它解析符号，否则使用录制中已有的符号。
- **stat**按配置抓一组或多组计数。未指定配置和范围时，默认用 `-a` 抓全系统 10 秒，CPU 默认把 cycles 和 instructions 放在同一事件组。内存或缓存事件可以按 SoC 配置。某项失败会保留错误输出和其他项的结果。

`record` 和 `app` 的内置采样参数为 15 秒、`instructions`、每 1,000,000 次事件采一个样本和 `fp` 调用栈。`app` 默认等待启动 60 秒。省略 TOML 时，用 `--package` 指定冷启动的包名。

`record` 和 `app` 默认使用录制内已有的符号。需要补符号时，加 `--symbol-cache` 构建本次的 `binary_cache/`。它会优先找 TOML 的 `symbol_dirs`，并按 build ID 复用工具目录下的 `symbol_cache/`，其余文件从设备获取。支持硬链接的同一卷只存一份同一版本的 ELF，跨卷时从本地共享缓存复制。迁移采集时，可以把同级的 `perf.data` 和 `binary_cache/` 一起复制。

连续采集时，可以用 `--no-report` 跳过出报告，与 `--symbol-cache` 可以一起用。之后用 `--use-run-targets` 重用录制时的目标。它从 `perf.data` 同目录读取 `run.json`，和 `-c` 二选一。冷启动录制重出自己的 `all` 视图。

```powershell
simpleperf-start.ps1 record -c raphael_camera.toml -o .\capture01 --no-report
simpleperf-start.ps1 report .\capture01\perf.data --use-run-targets -o .\capture01\reports
simpleperf-start.ps1 record -c raphael_camera.toml -o .\capture02 --symbol-cache
```

全系统采样与全系统 `stat` 需要已 root 的 `adbd`。`device.root = "auto"` 在这些场景会尝试 `adb root`，冷启动沿用当前的权限状态。`"always"` 会尝试提权，`"never"` 使用设备当前状态。设备端 Simpleperf 由 ABI 自动选择并推送到 `/data/local/tmp`，后续同版本可以复用。

### 选择 stat 采集范围

`-c` 选 TOML，提供进程名、采集时长和事件。`--scope` 只覆盖其中的 `stat.scopes`。临时切换用命令行，经常使用的范围可以直接写进 TOML。

| 范围 | 命令 | TOML 的 `[stat]` |
| --- | --- | --- |
| 整机 | `simpleperf-start.ps1 stat --scope all` | `scopes = ["all"]` |
| 只抓 App | `simpleperf-start.ps1 stat -c raphael_camera.toml --scope app` | `scopes = ["app"]` |
| **分别抓 App 和 Provider** | `simpleperf-start.ps1 stat -c raphael_camera.toml --scope app --scope provider` | `scopes = ["app", "provider"]` |
| **同一窗口抓 App 和 Provider** | `simpleperf-start.ps1 stat -c raphael_camera.toml --scope 'app,provider'` | `scopes = ["app,provider"]` |

每个 `--scope` 对应一个采集范围。整机 `all` 单独指定。PowerShell 里给带逗号的多目标参数加引号，例如 `--scope 'app,provider'`。整机和单目标结果保存为文本，同一窗口采集多个目标时保存逐线程 CSV，并在 `run.json` 的 `process_counts` 里按 PID 汇总。CPU 和内存事件组各跑自己的窗口。

同窗口采集多个目标时，某个 PID 缺少部分事件计数会在终端提示，并写入 `run.json` 的 `missing_counter_events`。该项和整次运行会标记为 `partial`，已有计数和原始 CSV 仍会保存。事件计数为 `0` 算作有数据。检查采集完整性时看 `run.json` 的 `status`，因为缺少部分目标或计数时仍可能返回退出码 `0`。

## 产物

四个子命令默认在当前工作目录下为每次运行新建一个目录。用 `-o` 可以指定输出位置。

```text
record_…/
├─ run.json
├─ perf.data
└─ reports/
   ├─ summary.json
   ├─ all/
   ├─ app/
   ├─ provider/
   └─ cameraserver/
```

有样本的视图包含 `report.txt`、`report_g.txt`、`report.html` 和独立火焰图。`report.html` 可以切换事件。录制文件只有一种事件的样本时，独立火焰图叫 `flamegraph.html`。录到多种事件时，每个视图为自己有样本的事件生成 `flamegraph_<事件>.html`。例如 `event = "instructions,cpu-cycles"` 录到两种事件后，`all/` 会有 `flamegraph_instructions.html` 和 `flamegraph_cpu-cycles.html`。如果同一录制的 `app/` 只有指令样本，该视图的图就叫 `flamegraph_instructions.html`。在线采集和离线 `report` 使用同一规则。已有的 `--trace-offcpu` 录制继续生成一份按线程展示的 `flamegraph.html`。

使用 `--symbol-cache` 时另有 `binary_cache/`。`run.json` 保存采集参数和设备信息，构建缓存时还记录复用及缺失的 build ID 信息。`summary.json` 保存各视图的进程和样本数。`stat` 产出各组文本或 CSV 和 `run.json`。

## 随附依赖

- `Python-3.12.10` 提供解释器和标准库，读取 TOML 使用标准库 `tomllib`。
- `android-ndk-r30/simpleperf` 提供各 ABI 的设备端 Simpleperf、Windows x64 的 Simpleperf 和报告 DLL、官方缓存和 HTML 报告脚本及资源。
- `android-ndk-r30/toolchains/llvm/prebuilt/windows-x86_64/bin` 提供 `llvm-readelf.exe` 及其同目录的运行库。已有的 `llvm-objdump.exe` 和 `llvm-symbolizer.exe` 可供 NDK 的源码和反汇编功能使用。当前四个入口使用这一套精简 NDK 即可。

在线采集前，可用 `Get-Command adb.exe` 查看本机会使用的 ADB。设备需要启用调试并完成授权，使用 USB 时还需 Windows 能识别该设备。

模块职责和修改后的验证入口见 [DESIGN.md](DESIGN.md)。
