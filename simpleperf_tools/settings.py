"""Read a reusable Simpleperf preset."""

from collections import Counter
from dataclasses import dataclass, field
import json
from pathlib import Path, PureWindowsPath
import re
import tomllib

from tool_runtime import ROOT, ToolError


PROFILES_DIR = ROOT / "profiles"
RECORD_KEYS = {"duration_seconds", "sample_period", "event", "call_graph", "symbol_dirs"}
PROFILE_KEYS = RECORD_KEYS | {"device", "app", "stat", "targets"}


@dataclass
class Settings:
    profile: Path | None
    serial: str = ""
    root: str = "auto"
    targets: dict[str, list[str]] = field(default_factory=dict)
    symbol_dirs: list[Path] = field(default_factory=list)
    record_args: list[str] = field(default_factory=list)
    record_duration: int = 15
    package: str = ""
    launch_timeout: int = 60
    stat_duration: int = 10
    stat_scopes: list[tuple[str, ...]] = field(default_factory=list)
    cpu_events: list[str] = field(default_factory=list)
    memory_events: list[str] = field(default_factory=list)


def read_option(table, key, default):
    value = table.get(key, default)
    if type(value) is not type(default):
        raise ToolError(f"TOML 中 {key} 应为 {type(default).__name__}。")
    return value


def positive(table, key, default):
    value = read_option(table, key, default)
    if value < 1:
        raise ToolError(f"TOML 中 {key} 应为正整数。")
    return value


def strings(value, key):
    if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
        raise ToolError(f"配置项 {key} 应为字符串数组。")
    return list(dict.fromkeys(item.strip() for item in value))


def check_keys(table, allowed, prefix=""):
    for key in table:
        if key not in allowed:
            raise ToolError(f"TOML 中未知配置项：{prefix}{key}。")


def read_section(data, name, allowed):
    table = read_option(data, name, {})
    check_keys(table, allowed, f"{name}.")
    return table


def bundled_profiles():
    paths = sorted((path for path in PROFILES_DIR.rglob("*.toml") if path.is_file()),
                   key=lambda path: str(path).casefold())
    counts = Counter(path.name.casefold() for path in paths)
    return {
        path.name if counts[path.name.casefold()] == 1 else str(path.relative_to(PROFILES_DIR)): path
        for path in paths
    }


def resolve_profile(profile):
    value = str(profile)
    path = Path(value)
    if path.is_absolute() or value.startswith(("./", ".\\")) or (value != path.name and path.is_file()):
        return path.resolve(strict=True)
    for name, source in bundled_profiles().items():
        if Path(name) == path:
            return source.resolve()
    return path.resolve(strict=True)


def parse_targets(table):
    if not isinstance(table, dict):
        raise ToolError("targets 应为目标名到进程名的映射。")
    targets = {}
    for label, value in table.items():
        if (not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", label)
                or label == "all" or PureWindowsPath(label).is_reserved()):
            raise ToolError(f"无效的目标名：{label}。请使用小写字母、数字、下划线或连字符。")
        names = strings([value] if isinstance(value, str) else value, f"targets.{label}")
        if not names:
            raise ToolError(f"targets.{label} 至少需要一个进程名。")
        targets[label] = names
    return targets


def load_run_targets(manifest):
    try:
        metadata = json.loads(manifest.read_text(encoding="utf-8-sig"))
        if not isinstance(metadata, dict) or metadata.get("mode") not in ("record", "app"):
            raise ToolError("需要 record 或 app 生成的 run.json。")
        # App recordings always produce only the all view, including older manifests.
        if metadata["mode"] == "app":
            return {}
        return parse_targets(metadata.get("targets"))
    except (OSError, ValueError, ToolError) as exc:
        raise ToolError(f"无法从 {manifest} 读取录制目标。{exc}") from exc


def load_stat_scopes(stat, scope_override):
    source = "--scope" if scope_override is not None else "stat.scopes"
    values = scope_override if scope_override is not None else read_option(stat, "scopes", ["all"])
    groups = [tuple(strings(value.split(","), source)) for value in strings(values, source)]
    if any("all" in group and len(group) > 1 for group in groups):
        raise ToolError(f"{source} 中的 all 需要单独指定。")
    return list(dict.fromkeys(groups))


def load_settings(profile, mode, *, package_override=None, scope_override=None):
    profile = resolve_profile(profile) if profile else None
    data = tomllib.loads(profile.read_text(encoding="utf-8-sig")) if profile else {}
    check_keys(data, PROFILE_KEYS)
    settings = Settings(profile)

    if mode in {"record", "report"}:
        settings.targets = parse_targets(data.get("targets", {}))
    if mode == "report":
        return settings

    device = read_section(data, "device", {"root", "serial"})
    settings.serial = read_option(device, "serial", "").strip()
    settings.root = read_option(device, "root", settings.root)
    if settings.root not in {"auto", "always", "never"}:
        raise ToolError("device.root 应为 auto、always 或 never。")

    if mode == "stat":
        stat = read_section(data, "stat", {"duration_seconds", "scopes", "cpu_events", "memory_events"})
        settings.stat_duration = positive(stat, "duration_seconds", settings.stat_duration)
        settings.stat_scopes = load_stat_scopes(stat, scope_override)
        settings.cpu_events = strings(read_option(stat, "cpu_events", ["cpu-cycles", "instructions"]), "stat.cpu_events")
        settings.memory_events = strings(read_option(stat, "memory_events", []), "stat.memory_events")
        selected = dict.fromkeys(scope for group in settings.stat_scopes for scope in group if scope != "all")
        if selected:
            targets = read_option(data, "targets", {})
            for scope in selected:
                if scope not in targets:
                    raise ToolError(f"stat 的目标未在 [targets] 中定义：{scope}")
            settings.targets = parse_targets({scope: targets[scope] for scope in selected})
        return settings

    settings.record_duration = positive(data, "duration_seconds", settings.record_duration)
    sample_period = positive(data, "sample_period", 1_000_000)
    event = read_option(data, "event", "instructions").strip()
    if not event:
        raise ToolError("event 不能为空。")
    call_graph = read_option(data, "call_graph", "fp")
    if call_graph not in {"fp", "dwarf", "none"}:
        raise ToolError("call_graph 应为 fp、dwarf 或 none。")
    settings.record_args = ["--duration", str(settings.record_duration), "-e", event, "-c", str(sample_period)]
    if call_graph != "none":
        settings.record_args.extend(["--call-graph", call_graph])
    symbol_dirs = strings(read_option(data, "symbol_dirs", []), "symbol_dirs")
    if profile:
        settings.symbol_dirs = [(profile.parent / path).resolve() for path in symbol_dirs]

    if mode == "app":
        app = read_section(data, "app", {"package", "launch_timeout_seconds"})
        settings.launch_timeout = positive(app, "launch_timeout_seconds", settings.launch_timeout)
        if package_override:
            settings.package = package_override
        elif "package" in app:
            settings.package = read_option(app, "package", "").strip()
        else:
            targets = read_option(data, "targets", {})
            if "app" in targets:
                names = parse_targets({"app": targets["app"]})["app"]
                if len(names) == 1:
                    settings.package = names[0]
    return settings
