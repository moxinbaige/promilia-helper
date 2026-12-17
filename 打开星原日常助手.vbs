Option Explicit

Dim files, shell, folder, python, startup
Set files = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
folder = files.GetParentFolderName(WScript.ScriptFullName)
python = files.BuildPath(folder, ".venv\Scripts\pythonw.exe")
startup = files.BuildPath(folder, "gui.py")
shell.CurrentDirectory = folder

If files.FileExists(python) And files.FolderExists(files.BuildPath(folder, ".venv\Lib\site-packages\windows_capture")) _
    And files.FolderExists(files.BuildPath(folder, ".venv\Lib\site-packages\opencv_python-5.1.0.95.dist-info")) Then
    shell.Run Quote(python) & " " & Quote(startup), 1, False
Else
    shell.Run Quote(files.BuildPath(folder, "start.cmd")), 1, False
End If

Function Quote(value)
    Quote = Chr(34) & value & Chr(34)
End Function
