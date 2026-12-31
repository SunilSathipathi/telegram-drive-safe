param([switch]$Test, [switch]$Build, [switch]$Smoke)
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
function Invoke-Checked {
    param([string]$Exe, [string[]]$Arguments)
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Exe failed with code $LASTEXITCODE" }
}
$driver = Get-ItemPropertyValue 'HKLM:\SOFTWARE\WOW6432Node\WinFsp' InstallDir -ErrorAction SilentlyContinue
if (!$driver -or !(Test-Path (Join-Path $driver 'bin\winfsp-x64.dll'))) {
    throw 'Install WinFsp from https://winfsp.dev/rel/ or run winget install -e --id WinFsp.WinFsp, then retry.'
}
$python = Join-Path (Get-Location) '.venv\Scripts\python.exe'
if (!(Test-Path $python)) {
    if (Get-Command py.exe -ErrorAction SilentlyContinue) {
        Invoke-Checked 'py.exe' @('-3.14','-m','venv','.venv')
    } elseif (Get-Command python.exe -ErrorAction SilentlyContinue) {
        Invoke-Checked 'python.exe' @('-m','venv','.venv')
    } else { throw 'Install Python 3.14 x64 from python.org, then restart your terminal.' }
}
Invoke-Checked $python @('-c','import sys, tkinter; assert sys.version_info[:2] == (3, 14) and sys.maxsize > 2**32, "Install Python 3.14 x64 with Tk"')
$stamp = '.venv\installed.sha256'
$hash = (Get-FileHash requirements-cloud.txt).Hash
if (!(Test-Path $stamp) -or (Get-Content $stamp -Raw).Trim() -ne $hash) {
    Invoke-Checked $python @('-m','pip','install','-r','requirements-cloud.txt')
    Set-Content $stamp $hash
}
if ($Test) { Invoke-Checked $python @('-m','unittest','discover','-s','tests','-v') }
if ($Build) {
    Invoke-Checked $python @('-m','PyInstaller','--noconfirm','TeleSafeDriveHybrid.spec')
    $compiler = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($compiler) { $compiler = $compiler.Source }
    else { $compiler = Join-Path "${env:ProgramFiles(x86)}" 'Inno Setup 6\ISCC.exe' }
    if (!(Test-Path $compiler)) { $compiler = Join-Path "$env:LOCALAPPDATA" 'Programs\Inno Setup 6\ISCC.exe' }
    if (!(Test-Path $compiler)) { throw 'Install Inno Setup 6 and add ISCC.exe to PATH.' }
    Invoke-Checked $compiler @('setup\TeleSafeDrive.iss')
    Get-FileHash dist\TeleSafeDriveHybrid.exe,dist\TeleSafeDrive-Setup.exe |
        ForEach-Object { "$($_.Hash.ToLower())  $(Split-Path $_.Path -Leaf)" } |
        Set-Content dist\SHA256SUMS.txt -Encoding ascii
}
if ($Smoke) { Invoke-Checked $python @('hybrid_app.py','--smoke-test') }
if (!$Test -and !$Build -and !$Smoke) { Invoke-Checked $python @('hybrid_app.py') }
