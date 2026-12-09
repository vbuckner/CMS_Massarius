# Creates (or replaces) the Windows scheduled task that runs v1\scan.py every day.
# The times and the days back come from config\settings.json (scheduleTimes, days); change them there and run this again:
#     powershell -ExecutionPolicy Bypass -File scripts\schedule_scan.ps1
# Remove the task:  Unregister-ScheduledTask -TaskName "CMS Massarius scan" -Confirm:$false

$TaskName = "CMS Massarius scan"
$Root     = Split-Path $PSScriptRoot -Parent
$Settings = Get-Content (Join-Path $Root "config\settings.json") -Raw | ConvertFrom-Json
$Pythonw  = "C:\Python\python314\pythonw.exe"      # pythonw = no console window pops up
$Script   = Join-Path $Root "scan.py"
$Log      = Join-Path $Root "logs\scan.log"

$action   = New-ScheduledTaskAction -Execute $Pythonw -Argument "`"$Script`" --source schedule --log `"$Log`"" -WorkingDirectory $Root
$triggers = $Settings.scheduleTimes | ForEach-Object { New-ScheduledTaskTrigger -Daily -At $_ }
# Runs as you, only while you are logged on (it needs your Outlook session).
# A run missed because the PC was off or asleep starts as soon as it is back.
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
$settingsSet = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $triggers -Principal $principal -Settings $settingsSet `
    -Description "Scans the mailboxes in config\settings.json into its database (CMS_Massarius\v1\scan.py)" -Force | Out-Null

Get-ScheduledTask -TaskName $TaskName | Get-ScheduledTaskInfo | Select-Object TaskName, NextRunTime
