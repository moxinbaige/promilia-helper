@echo off
setlocal
chcp 65001 >nul
set "PROMILIA_SHORTCUT_DIR=%~dp0"
powershell.exe -NoProfile -Command ^
    "$ErrorActionPreference = 'Stop';" ^
    "$folder = $env:PROMILIA_SHORTCUT_DIR;" ^
    "$launcher = Join-Path $folder '打开星原日常助手.vbs';" ^
    "$icon = Join-Path $folder 'assets\branding\promilia-helper.ico';" ^
    "if (!(Test-Path -LiteralPath $launcher) -or !(Test-Path -LiteralPath $icon)) { throw 'Launch script or icon not found. Extract the complete project first.' };" ^
    "$shell = New-Object -ComObject WScript.Shell;" ^
    "$path = Join-Path $folder '星原日常助手.lnk';" ^
    "$shortcut = $shell.CreateShortcut($path);" ^
    "$shortcut.TargetPath = Join-Path $env:SystemRoot 'System32\wscript.exe';" ^
    "$shortcut.Arguments = [string][char]34 + $launcher + [char]34;" ^
    "$shortcut.WorkingDirectory = $folder;" ^
    "$shortcut.IconLocation = $icon + ',0';" ^
    "$shortcut.Save();" ^
    "Write-Host ('Shortcut created: ' + $path);"
if errorlevel 1 (
    pause
    exit /b 1
)
