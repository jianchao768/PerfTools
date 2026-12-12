# capture_perfetto.ps1 --------------------
# 自动捕获 perfetto trace 文件
# version: 2026.12.12
# --------------------

[CmdletBinding()]
param(
    [Alias('s')]
    [ValidateNotNullOrEmpty()]
    [string]$Serial,

    [Alias('c')]
    [ValidateNotNullOrEmpty()]
    [string]$Config = 'perfetto_cfg.hal.pbtxt',
    #[string]$Config = 'perfetto_cfg.hal.pbtxt.redmi',

    [Alias('l')]
    [switch]$ListConfigs,

    [Alias('h')]
    [switch]$Help
)

$ErrorActionPreference = "Stop"

# 设备信息获取方式：
#   A -> 普通设备：getprop 拼 system_name_build_version_build_id
#   B -> ODC 设备：ver_info.txt 的 Meta_Build_ID
#   C -> 预留
$DeviceInfoMethod = 'A'

function Get-DeviceProperty {
    param(
        [Parameter(Mandatory=$true)]
        [string]$Prop,

        [string]$Fallback = 'unknown'
    )

    $value = ((& adb @adbDeviceArgs shell getprop $Prop) -join '').Trim()
    if ([string]::IsNullOrWhiteSpace($value)) { return $Fallback }
    return $value
}

function Get-MetaBuildId {
    $verInfo = (& adb @adbDeviceArgs shell cat /vendor/firmware_mnt/verinfo/ver_info.txt 2>&1) -join "`n"
    if ($LASTEXITCODE -ne 0) { return '' }

    $metaBuildId = $null
    try {
        $metaBuildId = ($verInfo | ConvertFrom-Json -ErrorAction Stop).Metabuild_Info.Meta_Build_ID
    }
    catch {
        $metaBuildIdMatch = [regex]::Match(
            $verInfo,
            '(?m)^\s*"?Meta_Build_ID"?\s*:\s*"?([^",\s]+)'
        )
        if ($metaBuildIdMatch.Success) {
            $metaBuildId = $metaBuildIdMatch.Groups[1].Value
        }
    }

    if ([string]::IsNullOrWhiteSpace($metaBuildId)) { return '' }
    return $metaBuildId
}

$configDirectory = Join-Path $PSScriptRoot 'configs'
if ($Help) {
    @'
Usage: .\capture-perfetto-config-20s.ps1 [-s SERIAL] [-c CONFIG] [-l] [-h]

Options:
  -s, -Serial       Select an ADB device by serial number.
  -c, -Config       Config filename in configs, or a relative/absolute path.
                    Default: perfetto_cfg.hal.pbtxt
  -l, -ListConfigs  List available configs and exit (no ADB required).
  -h, -Help         Show this help and available configs, then exit (no ADB required).

Examples:
  .\capture-perfetto-config-20s.ps1
  .\capture-perfetto-config-20s.ps1 -s 32e98499
  .\capture-perfetto-config-20s.ps1 -s 32e98499 -c perfetto_cfg.hal_uvc.pbtxt
  .\capture-perfetto-config-20s.ps1 -l
  .\capture-perfetto-config-20s.ps1 -h

Available configs:
'@
}
if ($ListConfigs -or $Help) {
    Get-ChildItem -LiteralPath $configDirectory -File |
        Sort-Object Name |
        Select-Object -ExpandProperty Name
    return
}

# A bare filename is resolved in configs; other paths are resolved normally.
if ([System.IO.Path]::GetFileName($Config) -eq $Config) {
    $configPath = Join-Path $configDirectory $Config
}
else {
    $configPath = $Config
}
if (-not (Test-Path -LiteralPath $configPath -PathType Leaf)) {
    throw "Config file not found: $configPath. Use -ListConfigs (-l) to list available configs."
}
$configPath = (Resolve-Path -LiteralPath $configPath).Path

$adbDeviceArgs = @()
if ($PSBoundParameters.ContainsKey('Serial')) {
    if ([string]::IsNullOrWhiteSpace($Serial)) {
        throw 'Device serial (-s) must not be blank.'
    }
    $adbDeviceArgs = @('-s', $Serial)
}

Write-Host "wait adb connect ..."
& adb @adbDeviceArgs wait-for-device
#& adb @adbDeviceArgs root
#& adb @adbDeviceArgs remount

# 时间戳（无语言依赖）
$CURR_TIME = (Get-Date -Format "yyyy_MM_dd_HH_mm_ss")

$DEVICE_INFO = switch ($DeviceInfoMethod) {
    'A' {
        $sn = Get-DeviceProperty 'ro.product.system.name'
        $bv = Get-DeviceProperty 'ro.build.version.release'
        $bi = Get-DeviceProperty 'ro.system.build.id'
        "${sn}_${bv}_${bi}"
    }
    'B' {
        Get-MetaBuildId
    }
    'C' {
        # 以后新基线在这里加
        ''
    }
    default {
        ''
    }
}

if ([string]::IsNullOrWhiteSpace($DEVICE_INFO)) {
    $traceFile = "perfetto_${CURR_TIME}.perfetto-trace"
}
else {
    $traceFile = "perfetto_${DEVICE_INFO}_${CURR_TIME}.perfetto-trace"
}

# 通过标准输入把配置传给设备端 perfetto。
# 官方推荐做法：老版本 Android 上 SELinux 禁止 perfetto 直接读 /data/local/tmp 下的配置，
# 因此用主机端 stdin 管道（Get-Content | adb shell perfetto -c -），无需设备端 cat，也无需推送配置。
Write-Host "Using config: $configPath"
$configText      = Get-Content -LiteralPath $configPath -Raw
$perfettoCommand = "perfetto --txt -c - -o /data/misc/perfetto-traces/$traceFile"
$configText | & adb @adbDeviceArgs shell $perfettoCommand
if ($LASTEXITCODE -ne 0) {
    throw 'Perfetto capture failed.'
}

# 拉取结果
& adb @adbDeviceArgs pull "/data/misc/perfetto-traces/$traceFile" "."
if ($LASTEXITCODE -ne 0) {
    throw 'adb pull trace failed.'
}
Write-Host "Trace saved: $traceFile"
