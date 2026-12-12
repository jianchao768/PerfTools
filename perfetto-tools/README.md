# Perfetto 采集工具集

通过 ADB 抓取 Android 设备上的 perfetto trace，支持默认配置、指定设备和指定配置文件。

## 文件说明

| 文件 | 用途 |
|---|---|
| `00.startPerfettoViaBAT.bat` | 双击启动入口，薄壳调用 PowerShell 脚本并转发参数 |
| `capture-perfetto-config-20s.ps1` | PowerShell 采集脚本，无抓取进度条 |
| `01.capture_perfetto.py` | Python 采集脚本，带抓取进度条和彩色输出，推荐 |
| `configs/` | perfetto 文本配置文件 |
| `DESIGN.md` | 设计说明和决策记录 |
| `cpustatuscat.ps1`、`setMaxPerf.ps1` | 其他辅助脚本 |

## 快速开始

双击 `00.startPerfettoViaBAT.bat`，或在命令行运行：

```
.\00.startPerfettoViaBAT.bat
.\00.startPerfettoViaBAT.bat -s 32e98499
.\00.startPerfettoViaBAT.bat -s 32e98499 -c perfetto_cfg.hal_uvc.pbtxt
.\00.startPerfettoViaBAT.bat -l
```

需要抓取进度条时，使用 Python 版：

```
python 01.capture_perfetto.py
python 01.capture_perfetto.py -s 32e98499 -c perfetto_cfg.hal_uvc.pbtxt
python 01.capture_perfetto.py -l
```

## 参数

| 参数 | PowerShell 完整参数 | Python 完整参数 | 说明 |
|---|---|---|---|
| `-s` | `-Serial` | `--serial` | ADB 设备序列号 |
| `-c` | `-Config` | `--config` | 配置文件；默认 `perfetto_cfg.hal.pbtxt` |
| `-l` | `-ListConfigs` | `--list-configs` | 列出 `configs` 下的配置文件后退出 |
| `-h` | `-Help` | `--help` | 显示帮助并退出 |

`-c` 可以只给文件名，脚本会从所在目录的 `configs` 中查找；也支持相对路径或绝对路径。

## 输出

- PowerShell 版：以设备型号、Android 版本、Build ID 和时间戳命名 trace，抓取后拉回当前目录。
- Python 版：以时间戳命名 trace，抓取后拉回当前目录，抓取期间显示进度条。

## 配置

运行 `-l` 可查看当前 `configs` 下可用的配置，例如：

```
perfetto_cfg.hal.gpu.sf.pbtxt
perfetto_cfg.hal.memory.pbtxt
perfetto_cfg.hal.pbtxt
perfetto_cfg.hal.pbtxt.redmi
perfetto_cfg.hal_uvc.pbtxt
```

详细设计见 [DESIGN.md](DESIGN.md)。
