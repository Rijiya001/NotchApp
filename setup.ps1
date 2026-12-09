$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvPython = Join-Path $Root ".venv\Scripts\python.exe"
$VenvPythonW = Join-Path $Root ".venv\Scripts\pythonw.exe"
$MainPy = Join-Path $Root "NotchApp\main.py"
$WorkDir = Join-Path $Root "NotchApp"

Write-Host "Setting up DynamicNotch in $Root ..." -ForegroundColor Cyan

if (-not (Test-Path $VenvPython)) {
    Write-Host "Creating virtual environment (.venv)..."
    python -m venv (Join-Path $Root ".venv")
}

Write-Host "Installing dependencies..."
& $VenvPython -m pip install --upgrade pip
& $VenvPython -m pip install -r (Join-Path $Root "requirements.txt")

$Desktop = [Environment]::GetFolderPath("Desktop")
$ShortcutPaths = @(
    (Join-Path $Root "DynamicNotch.lnk"),
    (Join-Path $Desktop "DynamicNotch.lnk")
)

$Wsh = New-Object -ComObject WScript.Shell
foreach ($LnkPath in $ShortcutPaths) {
    $Sc = $Wsh.CreateShortcut($LnkPath)
    $Sc.TargetPath = $VenvPythonW
    $Sc.Arguments = "`"$MainPy`""
    $Sc.WorkingDirectory = $WorkDir
    $Sc.Description = "Launch DynamicNotch"
    $Sc.Save()
    Write-Host "Created shortcut: $LnkPath" -ForegroundColor Green
}

Write-Host "Launching DynamicNotch..." -ForegroundColor Cyan
Start-Process -FilePath $VenvPythonW -ArgumentList "`"$MainPy`"" -WorkingDirectory $WorkDir
Write-Host "Done! DynamicNotch is running at the top of your screen." -ForegroundColor Green

