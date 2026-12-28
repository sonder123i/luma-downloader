param([string]$Sdk = "E:/AndroidSdk",[switch]$Emulator)
$ErrorActionPreference = "Stop"
$adb = Join-Path $Sdk 'platform-tools/adb.exe'
$root = (Resolve-Path "$PSScriptRoot/..").Path
$pkg = 'app.link.mobile.m1verify'
$probe = 'app.link.mobile.m1probe'
$selector = @('-d')
if ($Emulator) {
    $selector = @('-s', 'emulator-5578')
    $name = & $adb @selector emu avd name
    if (!($name -contains 'LumaM1test' -or $name -contains 'LumaP034')) {throw 'Unexpected AVD'}
}
function Invoke-DeviceCommand {
    $out = & $adb @selector shell @args
    if ($LASTEXITCODE) { throw 'Device command failed' }
    $out
}
function Confirm-PackageDigest($package, $relative) {
    $path = (Invoke-DeviceCommand pm path $package) -replace '^package:', ''
    if ($path -notmatch '^/data/app/[A-Za-z0-9_~./=-]+/base.apk$') {throw 'Unexpected APK'}
    $hash = ((Invoke-DeviceCommand sha256sum $path) -split '\s+')[0]
    if ($hash -ne (Get-FileHash "$root/build/m1-device/$relative").Hash) {throw 'Wrong candidate'}
}
Confirm-PackageDigest $pkg 'candidate/outputs/apk/dev/link-mobile-dev.apk'
Confirm-PackageDigest $probe 'probe.apk'
$key = 'm1' + [Guid]::NewGuid().ToString('N').Substring(0,16)
$log = "$root/.tmp/$key-soak.log"
$screenOff = $false
Invoke-DeviceCommand input keyevent KEYCODE_WAKEUP
Start-Sleep -Seconds 1
$remote = "/data/local/tmp/$key-soak.log"
# Keep the actual instrumentation output on the device if the ADB client disconnects.
$remoteCmd = "umask 077; set -C; timeout 1940 am instrument -w -r -e phase soak -e key $key $probe/app.link.mobile.M1Probe >$remote"
$proc = Start-Process $adb -ArgumentList "$selector shell `"$remoteCmd`"" -WindowStyle Hidden -RedirectStandardError "$log.err" -PassThru
Write-Output (Split-Path $log -Leaf)
try {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $count = 0
    while (!$proc.WaitForExit(1500)) {
        if ($timer.Elapsed.TotalSeconds -gt 1950) {throw 'Device soak timeout'}
        $rows = @(Invoke-DeviceCommand cat $remote)
        $rows | Set-Content $log
        if (!$screenOff -and ($rows -match 'm1=running')) {
            if (!((Invoke-DeviceCommand dumpsys activity services $pkg) -match 'isForeground=true')) {throw 'No foreground service'}
            Invoke-DeviceCommand input keyevent KEYCODE_HOME
            Invoke-DeviceCommand input keyevent KEYCODE_SLEEP
            $screenOff = $true
        }
        $now = @($rows -match 'm1=sample').Count
        if ($screenOff -and $timer.Elapsed.TotalSeconds -gt (120+60*$now)) {
            throw 'No fresh application heartbeat. Check OEM suspension and storage progress.'
        }
        if ($now -gt $count) {
            if (!((Invoke-DeviceCommand dumpsys activity services $pkg) -match 'isForeground=true')) {throw 'Service lost'}
            $count = $now
        }
    }
    Invoke-DeviceCommand cat $remote | Set-Content $log
    Get-Content $log -Tail 9
    if (!$screenOff -or $count -lt 30 -or !(Select-String -Path $log -Pattern 'result=PASS' -Quiet)) {throw 'Soak incomplete'}
    if ((Invoke-DeviceCommand dumpsys activity services $pkg) -match 'ServiceRecord.*GeneralTransferService') {throw 'Service not released'}
    "PASS $count samples"
    Invoke-DeviceCommand rm $remote
} finally {
    if (!$proc.HasExited) {
        try { Invoke-DeviceCommand am force-stop $pkg } finally { if (!$proc.WaitForExit(5000)) {$proc.Kill($true)} }
    }
    if ($screenOff) {Invoke-DeviceCommand input keyevent KEYCODE_WAKEUP}
}
