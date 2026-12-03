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
    [int[]]$ShotAt = @(30, 150, 270),
    [int]$Delay = 0,         # countdown before start (time to take the posture)
    [switch]$Arrange,        # console left, detection window right, both on top
    [string]$Note = '',      # instruction shown during the countdown
    [switch]$BlogOnly        # only capture the blog list (no detection run)
)
$ErrorActionPreference = 'Stop'

Add-Type @'
using System;
using System.Runtime.InteropServices;
public class Win {
    [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
    [DllImport("kernel32.dll")] public static extern IntPtr GetConsoleWindow();
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr FindWindow(string cls, string title);
    [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int w, int hgt, uint flags);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int cmd);
    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, System.Text.StringBuilder s, int n);
    public delegate bool EnumProc(IntPtr h, IntPtr l);
    [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr l);
    public static IntPtr[] FindByTitlePrefix(string prefix) {
        var list = new System.Collections.Generic.List<IntPtr>();
        EnumWindows(delegate (IntPtr h, IntPtr l) {
            if (IsWindowVisible(h)) {
                var sb = new System.Text.StringBuilder(512);
                GetWindowText(h, sb, 512);
                if (sb.ToString().StartsWith(prefix)) list.Add(h);
            }
            return true;
        }, IntPtr.Zero);
        return list.ToArray();
    }
}
'@
[Win]::SetProcessDPIAware() | Out-Null
$TOPMOST = [IntPtr](-1); $NOTOPMOST = [IntPtr](-2)

function Set-Win([IntPtr]$h, [IntPtr]$z, [int]$x, [int]$y, [int]$w, [int]$hh, [uint32]$extra = 0) {
    if ($h -ne [IntPtr]::Zero) { [Win]::ShowWindow($h, 9) | Out-Null; [Win]::SetWindowPos($h, $z, $x, $y, $w, $hh, (0x40 -bor $extra)) | Out-Null }
}
# the OpenCV window belongs to a python.exe somewhere under the cmd.exe we started
# (the venv launcher spawns the real interpreter as a child)
function Find-DetWindow([int]$rootPid, [IntPtr]$exclude) {
    $procs = Get-CimInstance Win32_Process -Property ProcessId, ParentProcessId, Name
    $ids = @($rootPid)
    do {
        $new = @($procs | Where-Object { ($ids -contains $_.ParentProcessId) -and ($ids -notcontains $_.ProcessId) } | ForEach-Object { $_.ProcessId })
        $ids += $new
    } while ($new.Count -gt 0)
    foreach ($pr in ($procs | Where-Object { ($ids -contains $_.ProcessId) -and $_.Name -eq 'python.exe' })) {
        $h = (Get-Process -Id $pr.ProcessId -ErrorAction SilentlyContinue).MainWindowHandle
        if ($h -and $h -ne [IntPtr]::Zero -and $h -ne $exclude) { return $h }
    }
    return [IntPtr]::Zero
}
function Get-Rect([IntPtr]$h) { $r = New-Object Win+RECT; [Win]::GetWindowRect($h, [ref]$r) | Out-Null; $r }

# capture area: whole virtual screen, or (when arranged) only the console + detection window
$script:crop = $null
Add-Type -AssemblyName System.Windows.Forms, System.Drawing

$repo   = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$yolo   = Join-Path $repo 'Edge_System\yolov5'
$py     = Join-Path $repo 'Edge_System\venv\Scripts\python.exe'
$logDir = Join-Path $repo 'docs\logs'
$capDir = Join-Path $repo 'docs\captures'
New-Item -ItemType Directory -Force $logDir, $capDir | Out-Null
$log = Join-Path $logDir "base$Round.log"
if ((Test-Path $log) -and -not $BlogOnly) { throw "$log already exists. Delete it first if you want to re-run this round." }

function Save-Screen([string]$name) {
    $b = [System.Windows.Forms.SystemInformation]::VirtualScreen
    if ($script:crop) { $b = $script:crop }
    $bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.CopyFromScreen($b.Left, $b.Top, 0, 0, $bmp.Size)
    $path = Join-Path $capDir $name
    $bmp.Save($path, [System.Drawing.Imaging.ImageFormat]::Png)
    $g.Dispose(); $bmp.Dispose()
    Write-Host "  [capture] $path" -ForegroundColor Cyan
}

# open the blog list in a new browser window, bring it to the front, capture the whole screen
function Save-BlogList {
    $script:crop = $null
    $title = 'Web Service project web-blog'
    $before = @([Win]::FindByTitlePrefix($title))
    try { Start-Process chrome.exe -ArgumentList '--new-window', 'http://127.0.0.1:8000/' }
    catch { Start-Process 'http://127.0.0.1:8000/' }
    $h = [IntPtr]::Zero
    for ($i = 0; $i -lt 20 -and $h -eq [IntPtr]::Zero; $i++) {
        Start-Sleep -Milliseconds 500
        $h = @([Win]::FindByTitlePrefix($title) | Where-Object { $before -notcontains $_ }) | Select-Object -First 1
        if (-not $h) { $h = [IntPtr]::Zero }
    }
    if ($h -eq [IntPtr]::Zero) { Write-Host 'blog window not found, capture skipped' -ForegroundColor Red; return }
    [Win]::ShowWindow($h, 3) | Out-Null                                   # maximize
    [Win]::SetWindowPos($h, $TOPMOST, 0, 0, 0, 0, 0x43) | Out-Null        # on top (no move/size)
    Start-Sleep -Seconds 2
    Save-Screen ('base1_bloglist_{0}.png' -f (Get-Date -Format 'HHmmss'))
    [Win]::SetWindowPos($h, $NOTOPMOST, 0, 0, 0, 0, 0x43) | Out-Null
}

if ($BlogOnly) { Save-BlogList; return }

$con = [Win]::GetConsoleWindow()
$scr = [System.Windows.Forms.Screen]::PrimaryScreen.WorkingArea
$leftW = [int]($scr.Width * 0.4)
if ($Arrange) { Set-Win $con $TOPMOST $scr.Left $scr.Top $leftW $scr.Height }

if ($Note) { Write-Host ''; Write-Host "  >>> $Note <<<" -ForegroundColor Yellow; Write-Host '' }
for ($i = $Delay; $i -gt 0; $i--) {
    Write-Host ("Round {0} starts in {1,2} s ..." -f $Round, $i) -ForegroundColor Magenta
    Start-Sleep -Seconds 1
}

Write-Host "=== Baseline round $Round ($Seconds s) ===" -ForegroundColor Yellow
Write-Host "Path  : $yolo"
Write-Host "Log   : $log"
Write-Host "Start : $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"

$cmdArgs = "/c $py -u detect.py --weights yolov5s.pt --source 0 --view-img > $log 2>&1"
$p = Start-Process cmd.exe -ArgumentList $cmdArgs -WorkingDirectory $yolo -NoNewWindow -PassThru

$start = Get-Date
$done = @{}
$placed = $false
while ($true) {
    $el = [int]((Get-Date) - $start).TotalSeconds
    if ($Arrange -and -not $placed) {
        $det = Find-DetWindow $p.Id $con
        if ($det -ne [IntPtr]::Zero) {
            # move only (SWP_NOSIZE): the OpenCV window on Windows does not scale the image
            Set-Win $det $TOPMOST ($scr.Left + $leftW) $scr.Top 0 0 0x1
            Set-Win $con $TOPMOST $scr.Left $scr.Top $leftW $scr.Height
            Start-Sleep -Milliseconds 300
            $a = Get-Rect $con; $d = Get-Rect $det
            $l = [Math]::Min($a.Left, $d.Left); $t = [Math]::Min($a.Top, $d.Top)
            $r = [Math]::Max($a.Right, $d.Right); $btm = [Math]::Max($a.Bottom, $d.Bottom)
            $script:crop = New-Object System.Drawing.Rectangle $l, $t, ($r - $l), ($btm - $t)
            $placed = $true
        }
    }
    if ((Test-Path $log) -and (Select-String $log -Pattern '^Traceback' -Quiet)) {
        Write-Host 'detect.py crashed (camera busy?). See the log.' -ForegroundColor Red; break
    }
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
$phone  = (Select-String $log -Pattern '^0: .*cell phone').Count
$person = (Select-String $log -Pattern '^0: .*person').Count
$posts  = (Select-String $log -Pattern '^\[ChangeDetection\] 201').Count
Write-Host ''
Write-Host "frames=$frames  person_frames=$person  phone_frames=$phone  posts=$posts" -ForegroundColor Green

if ($Arrange) { Set-Win $con $NOTOPMOST $scr.Left $scr.Top $leftW $scr.Height }

if ($Round -eq 1) {
    if ($Arrange) { [Win]::ShowWindow($con, 6) | Out-Null }   # minimize so the browser is visible
    Save-BlogList
}
