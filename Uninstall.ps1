# Removes KeyForge from this PC. Run Uninstall.bat (it calls this), or Settings > Uninstall in the app.
#   1. quits KeyForge
#   2. puts every screen back to its normal brightness
#   3. removes "Start with Windows" and the desktop shortcut
#   4. removes the Interception keyboard driver (asks for admin; reboot after)
# Your KeyForge folder - with your bindings (profiles.json) - is left alone; delete it yourself after.
#
#   -DryRun      show what would happen, change nothing
#   -KeepDriver  leave the Interception driver installed
param([switch]$DryRun, [switch]$KeepDriver)

$ErrorActionPreference = "Continue"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
function Say($text, $colour = "Gray") { Write-Host $text -ForegroundColor $colour }
function Step($what, [scriptblock]$do) {
    if ($DryRun) { Say "  [dry run] would $what" DarkYellow } else { & $do }
}

Say "`nUninstall KeyForge`n" Cyan
if ($DryRun) { Say "DRY RUN - nothing will be changed.`n" Yellow }
Say "This removes KeyForge from this PC. Your KeyForge folder and your bindings are kept."
$ans = Read-Host "Continue? (Y/N)"
if ($ans -notmatch '^[Yy]') { Say "Cancelled - nothing changed."; exit 0 }

# --- 1. quit KeyForge --------------------------------------------------------------------
$procs = @(Get-Process -Name KeyForge -ErrorAction SilentlyContinue)
$procs += @(Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
            Where-Object { $_.CommandLine -match 'KeyForge\.pyw' } |
            ForEach-Object { Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue })
foreach ($p in $procs | Where-Object { $_ }) {
    Step "quit KeyForge (process $($p.Id))" { Stop-Process -Id $p.Id -Force -Confirm:$false; Say "Quit KeyForge (process $($p.Id))" Green }
}
if (-not $procs) { Say "KeyForge isn't running." }
if (-not $DryRun) { Start-Sleep -Milliseconds 800 }

# --- 2. screens back to normal -----------------------------------------------------------
$exe = Join-Path $here "KeyForge.exe"
if (Test-Path (Join-Path $here "brightness.json")) {
    Step "set every screen back to its normal brightness" {
        if (Test-Path $exe) {
            $r = Start-Process $exe -ArgumentList "--restore-brightness" -Wait -PassThru
        } else {
            $py = (Get-Command pythonw -ErrorAction SilentlyContinue).Source
            if ($py) { $r = Start-Process $py -ArgumentList "`"$here\KeyForge.pyw`" --restore-brightness" -Wait -PassThru }
        }
        if ($r -and $r.ExitCode -eq 0) { Say "Screens set back to normal brightness" Green }
        else { Say "Couldn't reach the screens' brightness - use your monitors' own buttons if they're dim." Yellow }
    }
}

# --- 3. autostart + desktop shortcut -------------------------------------------------------
$runKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
if ((Get-ItemProperty $runKey -ErrorAction SilentlyContinue).KeyForge) {
    Step "remove 'Start with Windows'" { Remove-ItemProperty $runKey -Name KeyForge; Say "Removed 'Start with Windows'" Green }
}
$lnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "KeyForge.lnk"
if (Test-Path $lnk) {
    $target = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk).TargetPath
    if ($target -like "$here*" -or $target -like "*pythonw.exe" -or -not $target) {
        Step "remove the desktop shortcut" { Remove-Item $lnk -Force; Say "Removed the desktop shortcut" Green }
    } else {
        Say "Left the desktop shortcut alone - it points somewhere else ($target)." Yellow
    }
}

# --- 4. Interception driver ----------------------------------------------------------------
$filters = (Get-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e96b-e325-11ce-bfc1-08002be10318}" -ErrorAction SilentlyContinue).UpperFilters
$needReboot = $false
if ($KeepDriver) {
    Say "Keeping the Interception driver (-KeepDriver)."
} elseif ($filters -contains "keyboard") {
    Say "`nThe Interception keyboard driver is installed. Other programs (like AutoHotInterception) can use it too."
    $ans = Read-Host "Remove the driver as well? (Y/N)"
    if ($ans -match '^[Yy]') {
        Step "remove the Interception driver (admin prompt), then need a reboot" {
            $inst = Join-Path $here "driver\install-interception.exe"
            $p = $null
            try { $p = Start-Process $inst -ArgumentList "/uninstall" -Verb RunAs -Wait -PassThru -ErrorAction Stop } catch { }
            if (-not $p) { Say "The admin prompt was declined - the driver is still installed." Yellow }
            elseif ($p.ExitCode -eq 0) { Say "Removed the Interception driver" Green; $script:needReboot = $true }
            else { Say "The driver removal didn't finish (exit $($p.ExitCode))." Red }
        }
    } else {
        Say "Kept the Interception driver."
    }
} else {
    Say "The Interception driver isn't installed."
}

Say ""
if ($DryRun) { Say "Dry run finished - nothing was changed." Cyan; exit 0 }
Say "KeyForge is uninstalled." Cyan
if ($needReboot) { Say "Reboot to finish removing the driver." Yellow }
Say "You can now delete the folder:  $here"
Say "(It holds your bindings in profiles.json - keep a copy if you might come back.)"
