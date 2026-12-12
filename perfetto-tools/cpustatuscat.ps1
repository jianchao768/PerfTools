Write-Host "=============================== CPU / GPU CONFIG: ================================"

adb wait-for-device
if ($LASTEXITCODE -ne 0) {
    throw "adb wait-for-device failed (exit code: $LASTEXITCODE)"
}

# Run all node reads in one adb shell session to avoid per-node round trips.
$remoteScript = @'
read_value() {
    test -r "$1" && cat "$1"
}

read_labeled_node() {
    test -r "$1" || return 0
    printf '%-25s %s\n' "$2" "$(cat "$1")"
}

printf '\033[1m%s\033[0m\n' 'CPU CONFIG:'
printf '%-10s %s\n\n' 'CPU online:' "$(read_value /sys/devices/system/cpu/online)"
printf '%-15s %8s %10s\n' 'CPU cluster' 'min' 'max'
printf '%-15s %8s %10s\n' 'CPU0 (LITTLE)' "$(read_value /sys/devices/system/cpu/cpu0/cpufreq/scaling_min_freq)" "$(read_value /sys/devices/system/cpu/cpu0/cpufreq/scaling_max_freq)"
printf '%-15s %8s %10s\n' 'CPU4 (big)'    "$(read_value /sys/devices/system/cpu/cpu4/cpufreq/scaling_min_freq)" "$(read_value /sys/devices/system/cpu/cpu4/cpufreq/scaling_max_freq)"
printf '%-15s %8s %10s\n' 'CPU7 (prime)'  "$(read_value /sys/devices/system/cpu/cpu7/cpufreq/scaling_min_freq)" "$(read_value /sys/devices/system/cpu/cpu7/cpufreq/scaling_max_freq)"
echo

echo 'SCHED THRESHOLDS:'
# 8250 / 8550
read_labeled_node /proc/sys/walt/sched_upmigrate   'walt/sched_upmigrate'
read_labeled_node /proc/sys/walt/sched_downmigrate 'walt/sched_downmigrate'
# 6490
read_labeled_node /proc/sys/kernel/sched_upmigrate   'kernel/sched_upmigrate'
read_labeled_node /proc/sys/kernel/sched_downmigrate 'kernel/sched_downmigrate'
echo

printf '\033[1m%s\033[0m\n' 'GPU CONFIG:'
# Qualcomm KGSL. Nodes vary by kernel/SoC, so unavailable nodes are skipped.
read_labeled_node /sys/class/kgsl/kgsl-3d0/gpuclk               'gpuclk'
read_labeled_node /sys/class/kgsl/kgsl-3d0/max_gpuclk           'max_gpuclk'
read_labeled_node /sys/class/kgsl/kgsl-3d0/min_gpuclk           'min_gpuclk'
read_labeled_node /sys/class/kgsl/kgsl-3d0/devfreq/cur_freq     'devfreq/cur_freq'
read_labeled_node /sys/class/kgsl/kgsl-3d0/gpu_busy_percentage 'gpu_busy_percentage'
'@

adb shell $remoteScript
if ($LASTEXITCODE -ne 0) {
    throw "adb shell status collection failed (exit code: $LASTEXITCODE)"
}

Write-Host "=================================================================================="
