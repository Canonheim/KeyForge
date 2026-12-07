# KeyForge setup for a new PC. Run Setup.bat (it calls this).
#   1. uses KeyForge.exe if it's here (no Python needed); otherwise checks Python 3.10+ is installed
#   2. installs the Interception keyboard driver (asks for admin; needs ONE reboot after)
#   3. puts a KeyForge shortcut, with its icon, on the desktop
# Safe to run again: it skips whatever is already done.

$ErrorActionPreference = "Continue"   # handle failures ourselves with clear messages
$here = Split-Path -Parent $MyInvocation.MyCommand.Path

function Say($text, $colour = "Gray") { Write-Host $text -ForegroundColor $colour }

Say "`nKeyForge setup`n" Cyan

# --- 1. KeyForge.exe, or Python ---------------------------------------------------------
$exe = Join-Path $here "KeyForge.exe"
$py = $null
if (Test-Path $exe) { Say "Program: $exe" Green } else {
foreach ($cand in @("py", "python")) {
    $cmd = Get-Command $cand -ErrorAction SilentlyContinue
    if ($cmd) {
        $found = $null
        try { $found = & $cand -c "import sys; print(sys.executable if sys.version_info >= (3, 10) else '')" 2>$null } catch { }
        if ($found -and -not (Test-Path ($found.Trim()))) { $found = $null }   # Store placeholder prints junk
        if ($found) { $py = $found.Trim(); break }
    }
}
if (-not $py) {
    Say "Python 3.10 or newer isn't installed." Yellow
    Say "Install it from https://www.python.org/downloads/ - tick 'Add python.exe to PATH' - then run Setup.bat again."
    exit 1
}
$pyw = Join-Path (Split-Path $py) "pythonw.exe"
Say "Python:  $py" Green
}

# --- 2. Interception driver --------------------------------------------------------------
$driverOn = $false
try {
    $filters = (Get-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e96b-e325-11ce-bfc1-08002be10318}").UpperFilters
    $driverOn = $filters -contains "keyboard"
} catch { }
$needReboot = $false
if ($driverOn) {
    Say "Driver:  Interception already installed" Green
} else {
    Say "Driver:  installing Interception (Windows will ask for admin - click Yes)..."
    $inst = Join-Path $here "driver\install-interception.exe"
    $p = $null
    try { $p = Start-Process $inst -ArgumentList "/install" -Verb RunAs -Wait -PassThru -ErrorAction Stop } catch { }
    if (-not $p) { Say "The admin prompt was declined - the driver wasn't installed. Run Setup.bat again to retry." Red; exit 1 }
    if ($p.ExitCode -ne 0) { Say "The driver install didn't finish (exit $($p.ExitCode))." Red; exit 1 }
    Say "Driver:  installed - REBOOT once before KeyForge can see your keys" Yellow
    $needReboot = $true
}

# --- 3. Desktop shortcut -----------------------------------------------------------------
$desk = [Environment]::GetFolderPath("Desktop")
$lnk = Join-Path $desk "KeyForge.lnk"
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
if (Test-Path $exe) {
    $s.TargetPath = $exe
    $s.Arguments = ""
} else {
    $s.TargetPath = $pyw
    $s.Arguments = "`"$here\KeyForge.pyw`""
}
$s.WorkingDirectory = $here
$s.IconLocation = "$here\assets\keyforge.ico,0"
$s.Description = "KeyForge - keyboard macros and remaps"
$s.Save()
Say "Shortcut: $lnk" Green

Say ""
if ($needReboot) {
    Say "Done. Reboot your PC, then open KeyForge from the desktop shortcut." Cyan
} else {
    Say "Done. Open KeyForge from the desktop shortcut." Cyan
}
Say "In KeyForge: Settings > 'Start with Windows' to have it start hidden in the tray."
