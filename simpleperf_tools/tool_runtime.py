"""Shared paths and subprocess helpers for the bundled tools."""

import json
import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
NDK = ROOT / "android-ndk-r30"
SIMPLEPERF = NDK / "simpleperf"
HOST_SIMPLEPERF = SIMPLEPERF / "bin" / "windows" / "x86_64" / "simpleperf.exe"
LOG_COLORS = {"info": 36, "success": 32, "warning": 33, "error": 31}


class ToolError(RuntimeError):
    pass


def enable_windows_console_color(file):
    import ctypes
    from ctypes import wintypes
    import msvcrt

    handle = wintypes.HANDLE(msvcrt.get_osfhandle(file.fileno()))
    mode = wintypes.DWORD()
    kernel32 = ctypes.windll.kernel32
    if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
        return False
    # ENABLE_PROCESSED_OUTPUT and ENABLE_VIRTUAL_TERMINAL_PROCESSING.
    color_mode = mode.value | 0x0001 | 0x0004
    return mode.value == color_mode or bool(kernel32.SetConsoleMode(handle, color_mode))


def log(message, level="info", *, file=None):
    if file is None:
        file = sys.stdout
    if not os.environ.get("NO_COLOR") and file.isatty():
        if os.name != "nt" or enable_windows_console_color(file):
            message = f"\x1b[{LOG_COLORS[level]}m{message}\x1b[39m"
    print(message, file=file, flush=True)


def find_adb():
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        directory = entry.strip('"')
        if directory:
            candidate = Path(directory) / "adb.exe"
            if candidate.is_file():
                return candidate.absolute()
    raise ToolError("在 Path 中找不到 adb.exe。请把已有 adb.exe 所在目录加入 Path，再重新打开 PowerShell。")


def require_empty(path):
    if path.exists() and (not path.is_dir() or any(path.iterdir())):
        raise ToolError(f"输出路径已被占用，请指定新目录：{path}")


def reserve_output(path, manifest_name, data):
    require_empty(path)
    path.mkdir(parents=True, exist_ok=True)
    manifest = path / manifest_name
    with manifest.open("x", encoding="utf-8") as output:
        json.dump(data, output, ensure_ascii=False, indent=2)
        output.write("\n")
    return manifest


def write_json(path, data):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def run(args, *, cwd=None, capture=False, check=True, timeout=None, stdout=None):
    command = [str(arg) for arg in args]
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    try:
        result = subprocess.run(
            command, cwd=cwd, env=env, capture_output=capture, stdout=stdout,
            encoding="utf-8", errors="replace", timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise ToolError(f"命令超时 ({timeout}s)：{subprocess.list2cmdline(command)}") from exc
    if check and result.returncode:
        details = "\n".join(text.strip() for text in (result.stdout, result.stderr) if text)
        message = f"命令失败 ({result.returncode})：{subprocess.list2cmdline(command)}"
        raise ToolError(f"{message}\n{details}" if details else message)
    return result
