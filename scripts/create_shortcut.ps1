param(
    [string]$TargetPath = "",
    [string]$Arguments = "",
    [string]$WorkingDirectory = ""
)

$ProjectRoot = Split-Path -Parent $PSScriptRoot
if (-not $WorkingDirectory) { $WorkingDirectory = $ProjectRoot }
if (-not $TargetPath) {
    $DistExe = Join-Path $ProjectRoot "dist\MirrorDroid\MirrorDroid.exe"
    $RootExe = Join-Path $ProjectRoot "MirrorDroid.exe"
    if (Test-Path $DistExe) {
        $TargetPath = $DistExe
        $WorkingDirectory = Split-Path -Parent $DistExe
    } elseif (Test-Path $RootExe) {
        $TargetPath = $RootExe
    } else {
        $TargetPath = Join-Path $ProjectRoot "Launch_MirrorDroid.vbs"
    }
}

$IconPath = Join-Path $ProjectRoot "assets\icon.ico"
if (-not (Test-Path $IconPath)) {
    $IconPath = "$TargetPath,0"
}

$DesktopDir = [Environment]::GetFolderPath("Desktop")
if (-not $DesktopDir) { $DesktopDir = Join-Path $env:USERPROFILE "Desktop" }
$ShortcutPath = Join-Path $DesktopDir "MirrorDroid.lnk"

$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $TargetPath
if ($Arguments) { $Shortcut.Arguments = $Arguments }
$Shortcut.WorkingDirectory = $WorkingDirectory
$Shortcut.IconLocation = $IconPath
$Shortcut.Description = "MirrorDroid Android Mirroring & Remote PC"
$Shortcut.Save()

Write-Host "Desktop shortcut created: $ShortcutPath -> $TargetPath"
