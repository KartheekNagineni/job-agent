# Add, update or remove the daily job search in Windows Task Scheduler.
param(
    [string]$At = "09:00",
    [string]$Project = $PSScriptRoot,
    [switch]$Remove
)
$ErrorActionPreference = "Stop"
$name = "Job Agent Daily Search"

if ($Remove) {
    Unregister-ScheduledTask -TaskName $name -Confirm:$false
    Write-Output "Removed: $name"
    exit
}

# pythonw runs without opening a console window
$python = & python -c "import sys, pathlib; print(pathlib.Path(sys.executable).with_name('pythonw.exe'))"
if (-not (Test-Path $python)) { throw "pythonw.exe was not found next to python.exe" }

$action = New-ScheduledTaskAction -Execute $python -Argument "-m job_agent daily" -WorkingDirectory $Project
$trigger = New-ScheduledTaskTrigger -Daily -At $At
# Try again every hour until midnight: a run that has already finished today stops at once.
$trigger.Repetition = (New-ScheduledTaskTrigger -Once -At $At -RepetitionInterval (New-TimeSpan -Hours 1) `
    -RepetitionDuration (New-TimeSpan -Hours ([int](24 - ([datetime]$At).TimeOfDay.TotalHours)))).Repetition
# StartWhenAvailable catches up if the computer was off at the set time
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 30)
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Write-Output "Scheduled: $name, every day from $At (retried hourly until it succeeds), in $Project"
