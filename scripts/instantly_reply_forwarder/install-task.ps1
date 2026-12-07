param([Parameter(Mandatory=$true)][string] $RepoRoot)
$ErrorActionPreference = 'Stop'
$taskName = 'OpenOutreach Instantly Reply Copies'
$RepoRoot = (Resolve-Path -LiteralPath $RepoRoot).Path
$python = Join-Path $RepoRoot '.venv\Scripts\python.exe'
$script = Join-Path $PSScriptRoot 'instantly_reply_forwarder.py'
$runner = Join-Path $PSScriptRoot 'run.ps1'
$env:PYTHONUTF8 = '1'
if (!(Test-Path -LiteralPath $python)) { throw 'Existing Windows venv Python not found.' }
if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
    throw 'Task already exists. Inspect it; this installer never overwrites or resets a runner.'
}
if (!(Test-Path -LiteralPath (Join-Path $RepoRoot 'local_notes\instantly-reply-forwarder\state.sqlite3'))) {
    throw 'Run preflight and initialize first, then preview and the one-time setup test.'
}
Set-Location -LiteralPath $RepoRoot
& $python $script preflight --repo $RepoRoot
if ($LASTEXITCODE -ne 0) { throw 'Live preflight failed. Nothing registered.' }
$stateJson = & $python $script status --repo $RepoRoot
if ($LASTEXITCODE -ne 0) { throw 'State identity check failed. Nothing registered.' }
$stateInfo = $stateJson | ConvertFrom-Json
if (!$stateInfo.baseline -or $stateInfo.setup_test.state -ne 'sent') {
    throw 'Initialization or verified one-time setup test is missing. Nothing registered.'
}
$unsafe = @('preparing', 'draft_ready', 'sending', 'sent_unverified', 'uncertain', 'draft_hold')
foreach ($property in $stateInfo.messages.PSObject.Properties) {
    if ($property.Name -in $unsafe -and $property.Value -gt 0) {
        throw 'A notification needs reconciliation. Do not reset it or retry its send.'
    }
}
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument "-NoProfile -NonInteractive -WindowStyle Hidden -File `"$runner`" -RepoRoot `"$RepoRoot`"" `
    -WorkingDirectory $RepoRoot
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
    -RepetitionInterval (New-TimeSpan -Minutes 1)
$logon = New-ScheduledTaskTrigger -AtLogOn -User $user
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 15) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger @($trigger, $logon) `
    -Principal $principal -Settings $settings `
    -Description 'Copies verified SOC2 campaign replies only to ariant@boundera.io; local persistent deduplication.' | Out-Null
$task = Get-ScheduledTask -TaskName $taskName
if ($task.Actions.Execute -ne 'powershell.exe' -or $task.Principal.LogonType -ne 'Interactive') {
    Disable-ScheduledTask -TaskName $taskName | Out-Null
    throw 'Task readback mismatch; disabled for review.'
}
Export-ScheduledTask -TaskName $taskName | Set-Content -Encoding UTF8 `
    -LiteralPath (Join-Path $RepoRoot 'local_notes\instantly-reply-forwarder\scheduled-task.xml')
Start-ScheduledTask -TaskName $taskName
Write-Output "Registered $taskName. Runs while $user is signed in, including while locked. Check task result and runs.log after completion."
