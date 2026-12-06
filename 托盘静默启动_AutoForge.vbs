Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
pyw = baseDir & "\backend\.venv\Scripts\pythonw.exe"
script = baseDir & "\backend\app\core\tray_runner.py"
sh.CurrentDirectory = baseDir & "\backend"
sh.Run """" & pyw & """ """ & script & """", 0, False
