Option Explicit

Dim fso, folder, q, cmd
Set fso = CreateObject("Scripting.FileSystemObject")
folder = fso.GetParentFolderName(WScript.ScriptFullName)
q = Chr(34)

Tested with Python 3.13. If your Python 3.13 executable is named differently,
edit the command below or run the app with `python study_monitor.py`.

cmd = q & "pythonw3.13.exe" & q
cmd = cmd & " " & q & folder & "\study_monitor.py" & q
CreateObject("WScript.Shell").Run cmd, 0, False