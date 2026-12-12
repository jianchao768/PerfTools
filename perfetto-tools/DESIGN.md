# 设计说明

记录本工具集当前的一些设计决策。

## 入口与 bat

当前推荐的启动方式：保留一个轻量级 bat 作为入口，真正的逻辑放在 ps1 或 Python 中。

- `00.startPerfettoViaBAT.bat` 只做三件事：关闭回显，用 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0capture-perfetto-config-20s.ps1" %*` 调用 PowerShell 脚本，最后用 `pause` 停住窗口。
- 不建议再写另一个 bat，也不建议把 ps1 转成纯 bat：参数解析、stdin 管道、编码、错误处理、进度条这些逻辑用纯 batch 写很脆弱，内嵌 PowerShell 到单个 bat 又会带来转义和排错困难。
- 薄壳 bat 的优点是双击可用、参数原样转发，逻辑仍可单独调试。
- 未来如果只保留一个实现，优先保留 Python 版，并把 bat 的调用行改为 `python "%~dp001.capture_perfetto.py" %*`。

## 进度条

- 不建议在 ps1 中实现抓取进度条。
- 原因：PowerShell 版的核心调用 `$configText | & adb ... shell $perfettoCommand` 是阻塞的，等待期间无法刷新界面；要边等边刷新必须引入 job、runspace 或 ProcessStartInfo 轮询，复杂度高。`Write-Progress` 在 bat 控制台和重定向场景下表现不可靠。
- 建议用 Python 实现：`subprocess.Popen` 启动 adb 并把配置写入 stdin，主循环通过 `p.poll() is None` 判断是否结束，按配置中的 `duration_ms` 显示进度。该方案已在 `01.capture_perfetto.py` 中实现。
- 如果坚持在 PowerShell 中实现，优先使用 PowerShell 7 的 `Start-ThreadJob`，或改用 .NET `ProcessStartInfo` 轮询，而不是 Windows PowerShell 5.1 的 `Start-Job` 或 `Write-Progress`。

## 两套脚本分工

- `capture-perfetto-config-20s.ps1`：无进度条的简单实现，供 bat 双击使用。
- `01.capture_perfetto.py`：带进度条和彩色输出的推荐实现。
- 两者的 `-s`、`-c`、`-l` 参数行为保持一致。

## 配置发现

- `-l` / `--list-configs` 列出脚本所在目录 `configs` 下的所有文件后退出，不依赖设备。
- `-c` 支持文件名（自动查 `configs`）、相对路径和绝对路径。
