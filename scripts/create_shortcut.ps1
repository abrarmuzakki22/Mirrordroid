$WshShell = New-Object -ComObject WScript.Shell

# 1. MirrorDroid.lnk
$Shortcut1 = $WshShell.CreateShortcut("D:\mirrordroid\MirrorDroid.lnk")
$Shortcut1.TargetPath = "D:\mirrordroid\dist\MirrorDroid\MirrorDroid.exe"
$Shortcut1.WorkingDirectory = "D:\mirrordroid\dist\MirrorDroid"
$Shortcut1.IconLocation = "D:\mirrordroid\dist\MirrorDroid\MirrorDroid.exe,0"
$Shortcut1.Description = "MirrorDroid Android Mirroring Application"
$Shortcut1.Save()

# 2. MirrorDroid - Shortcut.lnk
$Shortcut2 = $WshShell.CreateShortcut("D:\mirrordroid\MirrorDroid - Shortcut.lnk")
$Shortcut2.TargetPath = "D:\mirrordroid\dist\MirrorDroid\MirrorDroid.exe"
$Shortcut2.WorkingDirectory = "D:\mirrordroid\dist\MirrorDroid"
$Shortcut2.IconLocation = "D:\mirrordroid\dist\MirrorDroid\MirrorDroid.exe,0"
$Shortcut2.Description = "MirrorDroid Android Mirroring Application"
$Shortcut2.Save()

Write-Host "Shortcuts created successfully in D:\mirrordroid"

