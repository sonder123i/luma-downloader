param([ValidateSet(34,35)][int]$Api=35,[string]$Sdk='E:/AndroidSdk',
      [ValidateSet('swiftshader','off','swangle','lavapipe','host')][string]$Gpu='host',[switch]$WithVulkan,
      [switch]$LongLock)
$ErrorActionPreference='Stop'
$root = (Resolve-Path "$PSScriptRoot/..").Path
$env:ANDROID_HOME=$Sdk
$env:ANDROID_AVD_HOME="$root/.tmp/m1-app-avd"
$name = if ($Api -eq 35) {'LumaM1test'} else {'LumaP034'}
if (!(Test-Path "$env:ANDROID_AVD_HOME/$name.ini")) {throw 'Missing isolated AVD'}
if (Get-NetTCPConnection -State Listen -LocalPort 5578,5579 -ErrorAction SilentlyContinue) {throw 'Busy port'}
if ((Get-CimInstance Win32_OperatingSystem).FreeVirtualMemory -lt 6291456) {throw 'Low memory'}
$log="$root/.tmp/p0-$name-$Gpu-$([DateTime]::Now.ToString('HHmmss'))"
$options="-avd $name -no-window -no-audio -no-snapshot -no-boot-anim -gpu $Gpu -cores 2 -memory 2048 -port 5578 -camera-back none -camera-front none"
if (!$WithVulkan) {$options += ' -feature -Vulkan'}
$p=Start-Process "$Sdk/emulator/emulator.exe" -WindowStyle Hidden -ArgumentList $options -RedirectStandardOutput "$log.log" -RedirectStandardError "$log.err" -PassThru
Write-Output (Split-Path $log -Leaf)
while (!$p.WaitForExit(5000)) {
    $free=(Get-CimInstance Win32_OperatingSystem).FreeVirtualMemory
    $seconds=[int]((Get-Date)-$p.StartTime).TotalSeconds
    "$seconds $free" | Add-Content "$log.mem"
    if ($seconds -gt $(if ($LongLock) {2700} else {780}) -or $free -lt 2300000) {
        $avd = & "$Sdk/platform-tools/adb.exe" -s emulator-5578 emu avd name
        if ($avd -contains $name) { & "$Sdk/platform-tools/adb.exe" -s emulator-5578 emu kill }
        if (!$p.WaitForExit(15000)) {$p.Kill($true)}
        break
    }
}
"Exit $($p.ExitCode)" | Tee-Object -FilePath "$log.mem" -Append
