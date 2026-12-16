"""Read the process inventory, collect symbols and render Simpleperf reports."""

from collections import Counter, defaultdict
from contextlib import chdir
import re
import shlex
import shutil
import sys
from uuid import uuid4

from tool_runtime import HOST_SIMPLEPERF, NDK, ROOT, SIMPLEPERF, ToolError, log, reserve_output, run, write_json


sys.path.insert(0, str(SIMPLEPERF))
SYMBOL_CACHE = ROOT / "symbol_cache"


def matches_process(name, targets):
    basename = name.rsplit("/", 1)[-1]
    return any(
        value == name or value == basename or basename.startswith(value + ":")
        for value in targets
    )


def install_cached_file(source, destination):
    """Publish the ELF atomically, keeping one copy where hard links are supported."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = destination.with_name(f".{uuid4().hex}.tmp")
    try:
        try:
            staging.hardlink_to(source)
        except OSError:
            shutil.copyfile(source, staging)
        staging.replace(destination)
    finally:
        staging.unlink(missing_ok=True)


def shared_symbol_file(build_id):
    if re.fullmatch(r"0x[0-9a-f]{40}", build_id):
        return SYMBOL_CACHE / build_id[2:]
    return None


def restore_cached_symbols(builder, data_dir):
    reused = set()
    for device_path, build_id in builder.binaries.items():
        shared_file = shared_symbol_file(build_id)
        if shared_file is None or not shared_file.is_file():
            continue
        destination = data_dir / builder.find_path_in_cache(device_path)
        if not destination.exists() and builder.readelf.get_build_id(shared_file) == build_id:
            install_cached_file(shared_file, destination)
            reused.add(build_id)
    return reused


def collect_symbols(data, device, lib_dirs):
    from binary_cache_builder import BinaryCacheBuilder, BinarySourceFromDevice, BinarySourceFromLibDirs

    class DeviceSymbols(BinarySourceFromDevice):
        def pull_file_from_device(self, device_path, host_path):
            if self.adb.run(["pull", device_path, str(host_path)]):
                return True
            staging = f"/data/local/tmp/simpleperf-symbol-{uuid4().hex}"
            try:
                copy = shlex.join(["cp", device_path, staging])
                return (
                    self.adb.run(["shell", copy])
                    and self.adb.run(["pull", staging, str(host_path)])
                )
            finally:
                self.adb.run(["shell", "rm", "-f", staging])

        def pull_kernel_symbols(self, file_path):
            if device.is_root:
                self.adb.run(["pull", "/proc/kallsyms", str(file_path)])

    log(f"构建 binary_cache，按 build ID 复用：{SYMBOL_CACHE}")
    with chdir(data.parent):
        builder = BinaryCacheBuilder(str(NDK), disable_adb_root=True)
        builder.device_source = DeviceSymbols(builder.readelf, disable_adb_root=True)
        builder.device_source.adb.adb_path = str(device.adb_path)
        builder.device_source.adb.serial_number = device.serial
        builder.binary_cache_dir.mkdir(exist_ok=True)
        builder.collect_used_binaries(data.name)
        if not builder.copy_binaries_from_symfs_dirs(lib_dirs):
            raise ToolError("无法构建 binary_cache。")
        reused = restore_cached_symbols(builder, data.parent)
        builder.pull_binaries_from_device()
        builder.create_build_id_list()
        cache = data.parent / builder.binary_cache_dir
        index = (cache / "build_id_list").read_text(encoding="utf-8").splitlines()
        cached_ids = set()
        local_source = BinarySourceFromLibDirs(builder.readelf, [])
        for line in index:
            build_id, _, relative_path = line.partition("=")
            cached_ids.add(build_id)
            shared_file = shared_symbol_file(build_id)
            if shared_file is None:
                continue
            local_file = cache / relative_path
            if shared_file.is_file() and local_file.samefile(shared_file):
                continue
            if local_source.need_to_copy(local_file, shared_file, build_id):
                install_cached_file(local_file, shared_file)
            elif local_file.drive == shared_file.drive:
                install_cached_file(shared_file, local_file)
                reused.add(build_id)
        missing = {path: build_id for path, build_id in builder.binaries.items()
                   if build_id and build_id not in cached_ids}
    log(f"缓存中有 {len(cached_ids)} 个 build ID，复用 {len(reused)} 个，缺少 {len(missing)} 个带 build ID 的文件。",
        "warning" if missing else "success")
    return {"cached_build_ids": len(cached_ids), "reused_build_ids": len(reused),
            "shared_cache": str(SYMBOL_CACHE), "missing_by_path": missing}


def read_samples(data, cache):
    from simpleperf_report_lib import ReportLib

    counts = defaultdict(Counter)
    # Keep Windows native file paths relative to support Unicode parent paths.
    with chdir(data.parent):
        report = ReportLib()
        try:
            report.SetLogSeverity("error")
            if cache.is_dir():
                report.SetSymfs(cache.name)
            report.SetRecordFile(data.name)
            offcpu = report.MetaInfo().get("trace_offcpu") == "true"
            while sample := report.GetNextSample():
                process = (sample.pid, report.GetProcessNameOfCurrentSample() or "")
                counts[process][report.GetEventOfCurrentSample().name] += 1
        finally:
            report.Close()
    return counts, offcpu


def event_flamegraph_names(events):
    filenames = {}
    used_names = set()
    for event in sorted(events):
        stem = "flamegraph_" + re.sub(r"[^a-zA-Z0-9_-]+", "_", event)[:100]
        filename = f"{stem}.html"
        suffix = 2
        while filename.casefold() in used_names:
            filename = f"{stem}_{suffix}.html"
            suffix += 1
        filenames[event] = filename
        used_names.add(filename.casefold())
    return filenames


def render_view(data, cache, destination, process_names, offcpu, flamegraphs):
    destination.mkdir()
    filters = []
    if process_names:
        alternatives = "|".join(re.escape(name) for name in process_names)
        filters = ["--include-process-name", f"^({alternatives})$"]
    symfs = ["--symfs", cache.name] if cache.is_dir() else []
    for name, flags in (("report.txt", []), ("report_g.txt", ["-g"])):
        output = destination / name
        temporary = output.with_suffix(".txt.tmp")
        with temporary.open("wb") as stream:
            run([HOST_SIMPLEPERF, "report", *flags, "-i", data.name, *symfs, *filters],
                cwd=data.parent, stdout=stream)
        temporary.replace(output)

    run([sys.executable, SIMPLEPERF / "report_html.py", "-i", data.name, *filters,
         "--ndk_path", NDK, "--no_browser", "-o", destination / "report.html"], cwd=data.parent)
    inferno = [sys.executable, SIMPLEPERF / "inferno" / "inferno.py", "-sc",
               "--record_file", data.name, *symfs, *filters, "--no_browser"]
    if not offcpu:
        inferno.append("--one-flamegraph")
    for event, filename in flamegraphs.items():
        event_filter = [f"--event-name={event}"] if event is not None else []
        run([*inferno, *event_filter, "-o", destination / filename], cwd=data.parent)


def generate_reports(data, output_dir, targets, *, target_source):
    cache = data.parent / "binary_cache"
    has_cache = cache.is_dir()
    views = {"all": [], **targets}
    log(f"报告配置：{target_source}\n输入：{data}\n输出：{output_dir}\n"
        f"符号：{cache if has_cache else '使用录制文件内的符号'}")
    for label, names in views.items():
        log(f"报告视图 {label}：{', '.join(names) if names else '输入文件中的全部样本'}")
    counts, offcpu = read_samples(data, cache)
    events = {event for event_counts in counts.values() for event in event_counts}
    split_names = event_flamegraph_names(events) if len(events) > 1 and not offcpu else {}
    summary = {"perf_data": str(data), "binary_cache": str(cache) if has_cache else None, "views": {}}
    manifest = reserve_output(output_dir, "summary.json", summary)
    failed = []
    for label, names in views.items():
        processes = []
        view_events = set()
        for (pid, name), event_counts in sorted(counts.items()):
            if not names or matches_process(name, names):
                processes.append({"pid": pid, "name": name, "samples": sum(event_counts.values())})
                view_events.update(event_counts)
        count = sum(process["samples"] for process in processes)
        view = {"targets": names, "samples": count, "processes": processes}
        summary["views"][label] = view
        print(f"{label}：{count} 个样本", flush=True)
        if count == 0:
            view["status"] = "no_samples"
            continue

        process_names = sorted({process["name"] for process in processes}) if names else []
        flamegraphs = {None: "flamegraph.html"}
        if split_names:
            flamegraphs = {event: filename for event, filename in split_names.items()
                           if event in view_events}
        try:
            render_view(data, cache, output_dir / label, process_names, offcpu, flamegraphs)
        except (ToolError, OSError) as exc:
            view.update(status="failed", error=str(exc))
            failed.append(label)
            log(f"警告：{label} 报告生成失败。{exc}", "warning", file=sys.stderr)
        else:
            view.update(status="generated", directory=label)

    write_json(manifest, summary)
    if not counts:
        raise ToolError(f"perf.data 中没有样本，详情见 {manifest}")
    if failed:
        raise ToolError(f"部分报告生成失败：{', '.join(failed)}，详情见 {manifest}")
    log(f"报告目录：{output_dir}", "success")
