# Builds KeyForge.exe (+ its _internal folder) into this folder, beside profiles.json.
#   powershell -ExecutionPolicy Bypass -File build.ps1
# Needs:  python -m pip install pyinstaller
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here

$running = Get-Process -Name KeyForge -ErrorAction SilentlyContinue
if ($running) { Write-Host "KeyForge.exe is running - quit it first (tray icon > Quit KeyForge)." -ForegroundColor Yellow; exit 1 }

# never package a broken build: every file must compile and the tests must pass first
python -m unittest discover -s "$here\tests" -q
if ($LASTEXITCODE -ne 0) { throw "Tests failed - not building" }

python -m PyInstaller --noconfirm --clean --onedir --windowed --name KeyForge `
    --icon "$here\assets\keyforge.ico" --version-file "$here\version_info.txt" `
    --distpath "$here\build\dist" --workpath "$here\build\work" --specpath "$here\build" `
    "$here\KeyForge.pyw"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

if (Test-Path "$here\_internal") { Remove-Item "$here\_internal" -Recurse -Force }
Copy-Item "$here\build\dist\KeyForge\_internal" "$here\_internal" -Recurse
Copy-Item "$here\build\dist\KeyForge\KeyForge.exe" "$here\KeyForge.exe" -Force
Write-Host "Built $here\KeyForge.exe" -ForegroundColor Green
