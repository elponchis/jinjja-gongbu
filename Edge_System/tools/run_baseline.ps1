# Baseline measurement runner (docs/TEST_LOG.md)
#
# Runs yolov5 detect.py on the webcam for a fixed time, saves the log to
# docs/logs/base<Round>.log, takes full-screen captures into docs/captures/,
# stops automatically and prints the counts.
#
# Usage (from anywhere):
#   powershell -ExecutionPolicy Bypass -File C:\jinjja-gongbu\Edge_System\tools\run_baseline.ps1 -Round 1
#
# Round 1: sit without phone / Round 2: phone on desk, untouched / Round 3: lie on desk
# Put this terminal and the detection window side by side before the first capture (30 s).

param(
    [Parameter(Mandatory = $true)][ValidateSet(1, 2, 3)][int]$Round,
    [int]$Seconds = 300,
    [int[]]$ShotAt = @(30, 150, 270)
)
$ErrorActionPreference = 'Stop'

Add-Type 'using System.Runtime.InteropServices; public class DpiUtil { [DllImport("user32.dll")] public static extern bool SetProcessDPIAware(); }'
[DpiUtil]::SetProcessDPIAware() | Out-Null
Add-Type -AssemblyName System.Windows.Forms, System.Drawing

$repo   = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$yolo   = Join-Path $repo 'Edge_System\yolov5'
$py     = Join-Path $repo 'Edge_System\venv\Scripts\python.exe'
$logDir = Join-Path $repo 'docs\logs'
$capDir = Join-Path $repo 'docs\captures'
New-Item -ItemType Directory -Force $logDir, $capDir | Out-Null
$log = Join-Path $logDir "base$Round.log"
if (Test-Path $log) { throw "$log already exists. Delete it first if you want to re-run this round." }

function Save-Screen([string]$name) {
    $b = [System.Windows.Forms.SystemInformation]::VirtualScreen
    $bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.CopyFromScreen($b.Left, $b.Top, 0, 0, $bmp.Size)
    $path = Join-Path $capDir $name
    $bmp.Save($path, [System.Drawing.Imaging.ImageFormat]::Png)
    $g.Dispose(); $bmp.Dispose()
    Write-Host "  [capture] $path" -ForegroundColor Cyan
}

Write-Host "=== Baseline round $Round ($Seconds s) ===" -ForegroundColor Yellow
Write-Host "Path  : $yolo"
Write-Host "Log   : $log"
Write-Host "Start : $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"

$cmdArgs = "/c $py -u detect.py --weights yolov5s.pt --source 0 --view-img > $log 2>&1"
$p = Start-Process cmd.exe -ArgumentList $cmdArgs -WorkingDirectory $yolo -NoNewWindow -PassThru

$start = Get-Date
$done = @{}
while ($true) {
    $el = [int]((Get-Date) - $start).TotalSeconds
    if ($p.HasExited) { Write-Host "detect.py exited early (code $($p.ExitCode)). Check the log." -ForegroundColor Red; break }
    foreach ($s in $ShotAt) {
        if ($el -ge $s -and -not $done.ContainsKey($s)) {
            $done[$s] = $true
            Save-Screen ('base{0}_{1:D3}s_{2}.png' -f $Round, $s, (Get-Date -Format 'HHmmss'))
        }
    }
    if ($el -ge $Seconds) { break }
    $last = ''
    if (Test-Path $log) { $last = Get-Content $log -Tail 1 -ErrorAction SilentlyContinue }
    Write-Host ('[{0}] {1,3}s / {2}s  {3}' -f (Get-Date -Format 'HH:mm:ss'), $el, $Seconds, $last)
    Start-Sleep -Seconds 2
}
if (-not $p.HasExited) { taskkill /PID $p.Id /T /F | Out-Null }
Start-Sleep -Seconds 1
Write-Host "End   : $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"

$frames = (Select-String $log -Pattern '^0: ').Count
$phone  = (Select-String $log -Pattern 'cell phone').Count
$person = (Select-String $log -Pattern '^0: .*person').Count
$posts  = (Select-String $log -Pattern '^\[ChangeDetection\] 201').Count
Write-Host ''
Write-Host "frames=$frames  person_frames=$person  phone_frames=$phone  posts=$posts" -ForegroundColor Green

if ($Round -eq 1) {
    Start-Process 'http://127.0.0.1:8000/'
    Start-Sleep -Seconds 6
    Save-Screen ('base1_bloglist_{0}.png' -f (Get-Date -Format 'HHmmss'))
}
