' Launch_MirrorDroid.vbs
' Launches MirrorDroid directly without opening any command prompt or terminal window.
Dim objShell, fso, scriptDir, exePath

Set objShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
exePath = scriptDir & "\dist\MirrorDroid\MirrorDroid.exe"

If fso.FileExists(exePath) Then
    objShell.CurrentDirectory = scriptDir & "\dist\MirrorDroid"
    objShell.Run Chr(34) & exePath & Chr(34), 1, False
Else
    ' Fallback to pythonw if dist hasn't been built yet
    objShell.CurrentDirectory = scriptDir
    objShell.Run "pythonw.exe mirrordroid_view.py", 1, False
End If
