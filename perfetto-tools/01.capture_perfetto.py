#!/usr/bin/env python3
"""Capture a perfetto trace from an ADB device with a live progress bar.

The total duration is read from the selected text config (duration_ms).
"""

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path


#DEFAULT_CONFIG = "configs/perfetto_cfg.hal.pbtxt.redmi"
DEFAULT_CONFIG = "configs/perfetto_cfg.hal.pbtxt"
DEVICE_TRACE_DIR = "/data/misc/perfetto-traces"
GREEN = "\033[32m"
RED = "\033[31m"
RESET = "\033[0m"


def resolve_config(config_arg):
    """Resolve a bare filename against the bundled configs directory."""
    candidate = Path(config_arg)
    if candidate.is_file():
        return candidate
    fallback = Path(__file__).resolve().parent / "configs" / config_arg
    if fallback.is_file():
        return fallback
    raise SystemExit(RED + "Config file not found: %s" % config_arg + RESET)


def read_duration_ms(config_text):
    """Extract duration_ms from a perfetto text config."""
    match = re.search(r"duration_ms\s*:\s*(\d+)", config_text)
    if not match:
        raise SystemExit(RED + "duration_ms not found in config." + RESET)
    return int(match.group(1))


def build_adb_command(serial, perfetto_command):
    cmd = ["adb"]
    if serial:
        cmd += ["-s", serial]
    cmd += ["shell", perfetto_command]
    return cmd


def render_progress(elapsed, total, width=30):
    """Return a single-line progress string, capped at 100%."""
    ratio = min(1.0, elapsed / total) if total > 0 else 0.0
    filled = int(width * ratio)
    bar = "=" * filled + "-" * (width - filled)
    return GREEN + "\r[%s] %5.1f%%  %5.1fs / %5.1fs" % (
        bar,
        ratio * 100,
        elapsed,
        total,
    ) + RESET


def main():
    # Enable ANSI escape sequence support on Windows consoles.
    os.system("")

    parser = argparse.ArgumentParser(
        description="Capture a perfetto trace with a live progress bar."
    )
    parser.add_argument("-s", "--serial", help="ADB device serial")
    parser.add_argument(
        "-c",
        "--config",
        default=DEFAULT_CONFIG,
        help="Perfetto text config path, or a bare filename inside configs/",
    )
    parser.add_argument(
        "-l",
        "--list-configs",
        action="store_true",
        help="List available configs in configs/ and exit.",
    )
    args = parser.parse_args()

    if args.list_configs:
        configs_dir = Path(__file__).resolve().parent / "configs"
        if configs_dir.is_dir():
            for path in sorted(configs_dir.iterdir()):
                if path.is_file():
                    print(path.name)
        return

    config_path = resolve_config(args.config)
    config_text = Path(config_path).read_text(encoding="utf-8")
    duration_ms = read_duration_ms(config_text)
    total_s = duration_ms / 1000.0

    trace_name = "perfetto_%s.perfetto-trace" % time.strftime("%Y%m%d_%H%M%S")
    perfetto_command = "perfetto --txt -c - -o %s/%s" % (
        DEVICE_TRACE_DIR,
        trace_name,
    )

    print("Using config: %s" % config_path)
    print("Expected duration: %.1fs" % total_s)

    cmd = build_adb_command(args.serial, perfetto_command)
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
        )
    except FileNotFoundError:
        raise SystemExit(RED + "adb not found. Make sure adb is on PATH." + RESET)

    try:
        proc.stdin.write(config_text)
    except BrokenPipeError:
        pass
    finally:
        proc.stdin.close()

    start = time.monotonic()
    while proc.poll() is None:
        elapsed = time.monotonic() - start
        sys.stdout.write(render_progress(elapsed, total_s))
        sys.stdout.flush()
        time.sleep(0.1)

    # End the progress line before printing any captured perfetto output.
    sys.stdout.write("\n")
    sys.stdout.flush()

    # perfetto prints only a couple of log lines through adb, so reading its
    # output after the process exits is safe and keeps the bar from mixing
    # with adb's output.
    output_text = proc.stdout.read()

    if proc.returncode != 0:
        if output_text.strip():
            sys.stderr.write(output_text)
        sys.stderr.write(
            RED
            + "Perfetto capture failed with exit code %d.\n" % proc.returncode
            + RESET
        )
        sys.exit(proc.returncode)

    # Keep the "Wrote ... bytes into ..." summary, but skip the
    # "Connected to the Perfetto traced service" startup line.
    for line in output_text.splitlines():
        if not line.strip():
            continue
        if "Connected to the Perfetto traced service" in line:
            continue
        print(line)

    print("Pulling trace ...")
    pull_cmd = ["adb"]
    if args.serial:
        pull_cmd += ["-s", args.serial]
    pull_cmd += ["pull", "%s/%s" % (DEVICE_TRACE_DIR, trace_name), "."]
    result = subprocess.run(pull_cmd)
    if result.returncode != 0:
        sys.stderr.write(RED + "adb pull failed.\n" + RESET)
        sys.exit(result.returncode)
    print(GREEN + "Trace saved: %s" % trace_name + RESET)


if __name__ == "__main__":
    main()
