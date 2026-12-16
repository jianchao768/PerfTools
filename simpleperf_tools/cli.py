"""Windows launcher CLI for Android Simpleperf."""

import argparse
from collections import Counter
from datetime import datetime
from decimal import Decimal
from hashlib import file_digest
from pathlib import Path
import re
import shlex
import sys
import time
import tomllib
from uuid import uuid4

from settings import PROFILES_DIR, bundled_profiles, load_run_targets, load_settings
from reports import collect_symbols, generate_reports, matches_process
from tool_runtime import SIMPLEPERF, ToolError, find_adb, log, require_empty, reserve_output, run, write_json


LAUNCHER = PROFILES_DIR.parent / "simpleperf-start.ps1"
TOOL_LOCATIONS = f"启动脚本  {LAUNCHER}\n配置目录  {PROFILES_DIR}"
STAT_CSV_ROW = re.compile(
    # Simpleperf writes thread names without quoting, even when they contain commas.
    r"^.*,(?P<pid>\d+),\d+,(?P<count>\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)(?:\((?P<unit>[^(),]+)\))?,"
    r"(?P<event>[^,]+),"
)


class Device:
    def __init__(self, serial):
        self.adb_path = find_adb()
        listing = run([self.adb_path, "devices"], capture=True, timeout=20).stdout
        devices = {}
        for line in listing.splitlines():
            name, separator, state = line.partition("\t")
            if separator:
                devices[name] = state.strip()
        online = [name for name, state in devices.items() if state == "device"]
        if serial:
            if serial not in online:
                raise ToolError(f"设备 {serial} 不可用（{devices.get(serial, '未连接')}）。")
        elif len(online) == 1:
            serial = online[0]
        else:
            found = ", ".join(f"{name} ({state})" for name, state in devices.items())
            raise ToolError(f"请选择一台已授权设备，用 -s 或 --serial 指定。当前设备：{found or '无'}")

        self.serial = serial
        self.is_root = False
        self.abi = ""
        self.simpleperf = ""

    def adb(self, *args, **options):
        return run([self.adb_path, "-s", self.serial, *args], **options)

    def shell(self, *args, **options):
        return self.adb("shell", shlex.join([str(arg) for arg in args]), **options)

    def remove_file(self, path):
        try:
            result = self.shell("rm", "-f", path, check=False, capture=True, timeout=10)
            if result.returncode:
                log(f"警告：设备临时文件仍在 {path}", "warning", file=sys.stderr)
        except (OSError, ToolError) as exc:
            log(f"警告：清理设备临时文件 {path} 失败。{exc}", "warning", file=sys.stderr)

    def prepare(self, root_policy, need_root):
        self.is_root = self.shell("id", "-u", capture=True, timeout=10).stdout.strip() == "0"
        if not self.is_root and (root_policy == "always" or (root_policy == "auto" and need_root)):
            result = self.adb("root", capture=True, check=False, timeout=15)
            details = (result.stdout + result.stderr).strip()
            if not result.returncode and "cannot run as root" not in details:
                for attempt in range(3):
                    self.adb("wait-for-device", timeout=20)
                    uid = self.shell("id", "-u", capture=True, check=False, timeout=10)
                    if uid.returncode == 0 and uid.stdout.strip() == "0":
                        self.is_root = True
                        break
                    if attempt < 2:
                        time.sleep(0.5)
            if not self.is_root:
                raise ToolError(f"设备 {self.serial} 的 adb root 不可用。{details}")
        if need_root and not self.is_root:
            raise ToolError("全局采集需要 root。请使用已 root 的 adb，或在配置中启用 device.root = \"auto\"。")

        abi_name = self.shell("getprop", "ro.product.cpu.abi", capture=True, timeout=10).stdout.strip()
        aliases = {"arm64-v8a": "arm64", "armeabi-v7a": "arm", "armeabi": "arm"}
        self.abi = aliases.get(abi_name, abi_name)
        if self.abi not in {"arm64", "arm", "x86", "x86_64", "riscv64"}:
            raise ToolError(f"不支持的设备 ABI：{abi_name or '未知'}")
        self.install_simpleperf()
        log(f"设备：{self.serial}，ABI：{self.abi}，adbd root：{self.is_root}")

    def install_simpleperf(self):
        binary = SIMPLEPERF / "bin" / "android" / self.abi / "simpleperf"
        with binary.open("rb") as source:
            digest = file_digest(source, "sha256").hexdigest()[:16]
        self.simpleperf = f"/data/local/tmp/simpleperf-r30-{self.abi}-{digest}"
        exists = self.shell("test", "-x", self.simpleperf, check=False, capture=True, timeout=10)
        if exists.returncode == 0:
            return
        staging = f"{self.simpleperf}-{uuid4().hex}.tmp"
        try:
            self.adb("push", binary, staging, timeout=30)
            self.shell("chmod", "755", staging, timeout=10)
            self.shell("mv", "-f", staging, self.simpleperf, timeout=10)
        except (ToolError, OSError, KeyboardInterrupt):
            self.remove_file(staging)
            raise

    def processes(self, names):
        output = self.shell("ps", "-A", "-o", "PID,ARGS", capture=True, timeout=10).stdout
        processes = {}
        for line in output.splitlines():
            parts = line.split(maxsplit=2)
            if len(parts) >= 2 and parts[0].isdigit() and matches_process(parts[1], names):
                processes[int(parts[0])] = parts[1]
        return processes


def output_path(requested, label):
    if requested:
        return requested.resolve()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return Path.cwd() / f"{label}_{stamp}_{uuid4().hex[:8]}"


def prepare_run(args, settings, output, need_root):
    require_empty(output)
    device = Device(args.serial or settings.serial)
    device.prepare(settings.root, need_root)
    metadata = {
        "mode": args.mode, "profile": str(settings.profile) if settings.profile else None,
        "serial": device.serial, "abi": device.abi, "adbd_root": device.is_root,
        "started_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "targets": settings.targets,
    }
    return device, metadata


def capture_record(args, settings):
    cold = args.mode == "app"
    package = settings.package
    if cold and not re.fullmatch(r"[a-zA-Z0-9_]+(?:\.[a-zA-Z0-9_]+)+", package):
        raise ToolError("冷启动需要有效包名，请使用 --package、[app].package 或 [targets].app。")
    if args.symbol_cache:
        for directory in settings.symbol_dirs:
            if not directory.is_dir():
                raise ToolError(f"符号目录不存在：{directory}")

    output = output_path(args.output_dir, args.mode)
    device, metadata = prepare_run(args, settings, output, need_root=not cold)
    if cold:
        running = device.processes([package])
        if running:
            raise ToolError(f"{package} 已在运行（PID {', '.join(map(str, running))}）。请先停止 App，然后重跑。")
    remote = f"/data/local/tmp/simpleperf-{uuid4().hex}.data"
    target = ["--app", package] if cold else ["-a"]
    command = [device.simpleperf, "record", *target, *settings.record_args, "-o", remote]
    data = output / "perf.data"
    metadata.update(record_command=command, remote_perf_data=remote, status="recording")
    manifest = reserve_output(output, "run.json", metadata)
    log(f"采集配置：{settings.profile or '内置默认值'}")
    log(f"采集目录：{output}")
    log(f"设备端命令：{shlex.join(command)}")
    log("符号缓存：采集后构建" if args.symbol_cache else "符号缓存：使用录制文件内的符号")
    if cold:
        log(f"等待 {package} 启动。Simpleperf 开始等待后请手动启动 App。")
    else:
        log(f"正在全系统采样 {settings.record_duration} 秒，请执行测试操作。")
    try:
        timeout = settings.record_duration + 30 + (settings.launch_timeout if cold else 0)
        device.shell(*command, timeout=timeout)
        staging = data.with_suffix(".data.partial")
        device.adb("pull", remote, staging, timeout=180)
        if staging.stat().st_size == 0:
            raise ToolError("设备端返回了空的 perf.data。")
        staging.replace(data)
    except (OSError, ToolError, KeyboardInterrupt):
        metadata["status"] = "capture_failed"
        write_json(manifest, metadata)
        log(f"如果设备端已生成数据，可从 {device.serial}:{remote} 恢复。", "warning", file=sys.stderr)
        raise
    log(f"原始录制已保存：{data}", "success")
    device.remove_file(remote)
    metadata["status"] = "captured"
    write_json(manifest, metadata)
    metadata["symbols"] = {"status": "skipped"}
    if args.symbol_cache:
        try:
            metadata["symbols"] = collect_symbols(data, device, settings.symbol_dirs)
        except (OSError, RuntimeError, SystemExit) as exc:
            log(f"警告：符号缓存不完整。{exc}", "warning", file=sys.stderr)
            metadata["symbols"] = {"error": str(exc)}
    if args.no_report:
        metadata["report_status"] = "skipped"
        log("已按 --no-report 跳过报告生成。")
    else:
        write_json(manifest, metadata)
        try:
            generate_reports(data, output / "reports", settings.targets,
                             target_source=settings.profile or "内置默认值")
        except (OSError, RuntimeError, SystemExit, KeyboardInterrupt):
            metadata["status"] = "report_failed"
            write_json(manifest, metadata)
            raise
    symbols = metadata["symbols"]
    metadata["status"] = "partial" if "error" in symbols or symbols.get("missing_by_path") else "complete"
    write_json(manifest, metadata)


def summarize_stat_csv(text, pids):
    totals = Counter()
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith(("Performance counter statistics,", "Total test time,")):
            continue
        row = STAT_CSV_ROW.match(line)
        if not row:
            raise ToolError(f"无法解析逐线程 CSV 的第 {number} 行。")
        pid = int(row["pid"])
        if pid in pids:
            totals[pid, row["event"], row["unit"] or ""] += Decimal(row["count"])

    by_process = {}
    for (pid, event, unit), total in sorted(totals.items()):
        count = int(total) if total == total.to_integral_value() else float(total)
        by_process.setdefault(pid, []).append({"event": event, "count": count, "unit": unit or None})
    return by_process


def capture_stat(args, settings):
    groups = [
        (label, option, events)
        for label, option, events in [
            ("cpu", "--group", settings.cpu_events),
            ("memory_cache", "-e", settings.memory_events),
        ]
        if events
    ]
    if not groups or not settings.stat_scopes:
        raise ToolError("stat 至少需要一个事件和一个采集范围。")
    output = output_path(args.output_dir, "stat")
    device, metadata = prepare_run(args, settings, output, need_root=("all",) in settings.stat_scopes)
    metadata.update(status="collecting", scopes=settings.stat_scopes, results={})
    manifest = reserve_output(output, "run.json", metadata)
    scopes_text = " → ".join(",".join(window) for window in settings.stat_scopes)
    source = "--scope" if args.scope else "stat.scopes"
    log(f"采集配置：{settings.profile or '内置默认值'}\n采集范围（{source}）：{scopes_text}\n采集目录：{output}")
    failed = 0
    completed = 0
    for window in settings.stat_scopes:
        scope = "+".join(window)
        grouped = len(window) > 1
        for label, option, events in groups:
            key = f"{scope}_{label}"
            entry = {"scope": scope, "events": events}
            metadata["results"][key] = entry
            log(f"stat {scope} / {label}，{settings.stat_duration} 秒")
            try:
                target = ["-a"]
                if scope != "all":
                    names = [name for item in window for name in settings.targets[item]]
                    processes = device.processes(names)
                    if not processes:
                        entry["status"] = "no_process"
                        log(f"提示：{scope} 当前没有匹配进程，跳过 {label}。", "warning")
                        continue
                    entry["processes"] = processes
                    target = ["-p", ",".join(map(str, sorted(processes)))]
                    if grouped:
                        target.extend(["--per-thread", "--csv"])
                        entry["target_pids"] = {
                            item: sorted(pid for pid, name in processes.items()
                                         if matches_process(name, settings.targets[item]))
                            for item in window
                        }
                        entry["missing_targets"] = [item for item, pids in entry["target_pids"].items() if not pids]
                        if entry["missing_targets"]:
                            log(f"提示：未找到目标 {', '.join(entry['missing_targets'])}，继续采集已找到的进程。",
                                "warning")
                event_list = ",".join(events)
                command = [device.simpleperf, "stat", *target, "--duration", settings.stat_duration,
                           option, event_list]
                entry["command"] = command
                log(f"设备端命令：{shlex.join(map(str, command))}")
                result = device.shell(*command, capture=True, check=False, timeout=settings.stat_duration + 30)
                filename = f"{key}.csv" if grouped else f"{key}.txt"
                body = result.stdout if grouped else result.stdout + "\n" + result.stderr
                (output / filename).write_text(body, encoding="utf-8")
                entry.update(file=filename, returncode=result.returncode)
                if grouped and result.stderr.strip():
                    entry["stderr"] = result.stderr.strip()
                if result.returncode:
                    raise ToolError(f"simpleperf stat 返回 {result.returncode}，详情见 {filename}")
                if grouped:
                    process_counts = summarize_stat_csv(result.stdout, processes)
                    entry["process_counts"] = process_counts
                    if not process_counts:
                        raise ToolError(f"指定 PID 没有返回逐线程计数，详情见 {filename}")
                    entry["missing_counter_pids"] = sorted(processes.keys() - process_counts.keys())
                    if entry["missing_counter_pids"]:
                        log(f"提示：以下 PID 没有逐线程计数：{entry['missing_counter_pids']}", "warning")
                    expected_events = {event.removesuffix(":") for event in event_list.split(",")}
                    missing_events = {}
                    for pid, counts in process_counts.items():
                        observed_events = {counter["event"] for counter in counts}
                        missing = sorted(expected_events - observed_events)
                        if missing:
                            missing_events[pid] = missing
                            log(f"提示：PID {pid} 缺少事件计数：{', '.join(missing)}", "warning")
                    entry["missing_counter_events"] = missing_events
            except (OSError, ToolError) as exc:
                failed += 1
                entry.update(status="failed", error=str(exc))
                log(f"警告：{key} 失败。{exc}", "warning", file=sys.stderr)
            else:
                completed += 1
                partial = (entry.get("missing_targets") or entry.get("missing_counter_pids")
                           or entry.get("missing_counter_events"))
                entry["status"] = "partial" if partial else "complete"
            finally:
                write_json(manifest, metadata)
    all_complete = all(entry["status"] == "complete" for entry in metadata["results"].values())
    metadata["status"] = "complete" if all_complete else "partial"
    write_json(manifest, metadata)
    log(f"stat 输出目录：{output}", "success" if all_complete else "warning")
    if failed or not completed:
        raise ToolError(f"stat 成功 {completed} 项，失败 {failed} 项，详情见 run.json。")


def offline_report(args, settings):
    data = args.perf_data.resolve(strict=True)
    if not data.is_file():
        raise ToolError(f"请输入 perf.data 文件：{data}")
    targets = settings.targets
    target_source = settings.profile or "内置默认值"
    if args.use_run_targets:
        target_source = data.with_name("run.json")
        targets = load_run_targets(target_source)
    output = output_path(args.output_dir, "reports")
    require_empty(output)
    generate_reports(data, output, targets, target_source=target_source)


def parse_args():
    config_help = "工具内的 TOML 文件名或配置路径"
    output_help = "指定一个空目录。省略时在当前目录下新建结果目录"
    parser = argparse.ArgumentParser(
        prog=LAUNCHER.name,
        description="Android Simpleperf 采集与离线报告",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "子命令通用参数（写在子命令之后）\n"
            f"  -c, --config CONFIG    {config_help}\n"
            f"  -o, --output-dir DIR   {output_help}\n\n"
            f"{TOOL_LOCATIONS}"
        ),
    )
    parser.add_argument("-l", "--list-profiles", action="store_true", help="列出工具自带的 TOML 配置")
    commands = parser.add_subparsers(dest="mode")
    descriptions = {
        "record": "一次全系统采集，按配置生成各进程报告",
        "app": "等待 App 冷启动并采样",
        "stat": "采集事件计数",
        "report": "从已有 perf.data 离线出报告",
    }
    for name, help_text in descriptions.items():
        command = commands.add_parser(name, help=help_text, description=help_text)
        config_options = command
        if name == "report":
            config_options = command.add_mutually_exclusive_group()
            config_options.add_argument("--use-run-targets", action="store_true",
                                        help="使用 perf.data 同目录 run.json 中的录制目标")
        config_options.add_argument("--config", "-c", "-Config", help=config_help)
        command.add_argument("--output-dir", "-o", type=Path, help=output_help)
        if name == "report":
            command.add_argument("perf_data", type=Path, help="输入的 perf.data 文件")
        else:
            command.add_argument("--serial", "-s", help="覆盖配置中的 ADB 序列号")
        if name in {"record", "app"}:
            command.add_argument("--no-report", action="store_true", help="跳过报告生成")
            command.add_argument("--symbol-cache", action="store_true",
                                 help="采集后构建符号缓存，按 build ID 跨次复用。默认使用录制文件内的符号")
        if name == "stat":
            command.formatter_class = argparse.RawDescriptionHelpFormatter
            command.epilog = (
                "分别抓（先 app，再 provider）\n"
                f"  {LAUNCHER.name} stat -c raphael_camera.toml --scope app --scope provider\n"
                "同一窗口抓（PowerShell 中保留引号）\n"
                f"  {LAUNCHER.name} stat -c raphael_camera.toml --scope 'app,provider'"
            )
            command.add_argument("--scope", action="append", metavar="TARGET[,TARGET...]",
                                 help="只覆盖 stat.scopes。传 all 或 [targets] 名称，每传一次安排一个采集范围")
        if name == "app":
            command.add_argument("--package", help="覆盖配置中的包名")
    args = parser.parse_args()
    if not args.mode and not args.list_profiles:
        parser.error("请指定子命令，或用 -l 列出配置。")
    return args


def list_profiles():
    print(TOOL_LOCATIONS)
    profiles = bundled_profiles()
    if not profiles:
        log("没有找到 TOML 配置。", "warning", file=sys.stderr)
    for profile in profiles:
        print(profile)


def main():
    args = parse_args()
    try:
        if args.list_profiles:
            list_profiles()
            return 0
        settings = load_settings(args.config, args.mode, package_override=getattr(args, "package", None),
                                 scope_override=getattr(args, "scope", None))
        if args.mode == "report":
            offline_report(args, settings)
        elif args.mode == "stat":
            capture_stat(args, settings)
        else:
            capture_record(args, settings)
    except (OSError, RuntimeError, tomllib.TOMLDecodeError) as exc:
        log(f"错误：{exc}", "error", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        log("操作已中断。", "warning", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
