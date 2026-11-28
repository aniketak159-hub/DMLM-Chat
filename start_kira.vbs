' Kira AI Launcher - Runs server and opens browser
Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = "D:\AKP\Kiraai AI"

' Start the server in a hidden window
Dim objWMIService, objStartup, objProcess, intProcessID
Set objWMIService = GetObject("winmgmts:\\.\root\cimv2")
Set objStartup = objWMIService.Get("Win32_ProcessStartup")
objStartup.ShowWindow = 0  ' Hidden window
Set objProcess = objWMIService.Get("Win32_Process")
objProcess.Create "cmd /c python kira_server.py", null, objStartup, intProcessID

' Wait a moment for server to start
WScript.Sleep 3000

' Open browser
WshShell.Run "http://localhost:5000", 1, False

Set WshShell = Nothing