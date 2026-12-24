param(
    [string]$TaskName = "YouTubeShortsSuperAgent",
    [string]$RunTime = "19:00"
)

$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$PythonW = (Get-Command pythonw -ErrorAction SilentlyContinue).Source
if (-not $PythonW) {
    $PythonW = (Get-Command python -ErrorAction Stop).Source
}
$RunnerScript = Join-Path $ProjectDir "run_scheduled.py"

$Action = New-ScheduledTaskAction `
    -Execute $PythonW `
    -Argument "`"$RunnerScript`"" `
    -WorkingDirectory $ProjectDir

$Trigger = New-ScheduledTaskTrigger -Daily -At $RunTime
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Force | Out-Null

Write-Host "Silent scheduled task '$TaskName' registered daily at $RunTime (logs -> data/scheduler.log)." -ForegroundColor Green
