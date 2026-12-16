' Launch_MirrorDroid.vbs
' Launches MirrorDroid directly without opening a terminal when already set up,
' or runs Launch_MirrorDroid.bat on first run from a GitHub ZIP download.
Dim objShell, fso, scriptDir, exePath, rootExePath, venvPyw, batPath

Set objShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
exePath = scriptDir & "\dist\MirrorDroid\MirrorDroid.exe"
rootExePath = scriptDir & "\MirrorDroid.exe"
venvPyw = scriptDir & "\.venv\Scripts\pythonw.exe"
batPath = scriptDir & "\Launch_MirrorDroid.bat"

If fso.FileExists(exePath) Then
    objShell.CurrentDirectory = scriptDir & "\dist\MirrorDroid"
    objShell.Run Chr(34) & exePath & Chr(34), 1, False
ElseIf fso.FileExists(rootExePath) Then
    objShell.CurrentDirectory = scriptDir
    objShell.Run Chr(34) & rootExePath & Chr(34), 1, False
ElseIf fso.FileExists(venvPyw) Then
    objShell.CurrentDirectory = scriptDir
    objShell.Run Chr(34) & venvPyw & Chr(34) & " " & Chr(34) & scriptDir & "\mirrordroid_view.py" & Chr(34), 0, False
Else
    objShell.CurrentDirectory = scriptDir
    objShell.Run Chr(34) & batPath & Chr(34), 1, False
End If
