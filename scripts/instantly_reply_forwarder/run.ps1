param([Parameter(Mandatory=$true)][string] $RepoRoot)
$ErrorActionPreference = 'Stop'
$RepoRoot = (Resolve-Path -LiteralPath $RepoRoot).Path
$python = Join-Path $RepoRoot '.venv\Scripts\python.exe'
$script = Join-Path $PSScriptRoot 'instantly_reply_forwarder.py'
$state = Join-Path $RepoRoot 'local_notes\instantly-reply-forwarder'
$log = Join-Path $state 'runs.log'
if (!(Test-Path -LiteralPath $python)) { throw 'Existing Windows venv Python not found.' }
if (!(Test-Path -LiteralPath (Join-Path $state 'state.sqlite3'))) { throw 'Initialize first; refusing an uninitialized scheduled run.' }
Set-Location -LiteralPath $RepoRoot
$env:PYTHONUTF8 = '1'
if ((Test-Path -LiteralPath $log) -and (Get-Item -LiteralPath $log).Length -gt 5MB) {
    Move-Item -LiteralPath $log -Destination "$log.1" -Force
}
$oldPreference = $ErrorActionPreference
try {
    $ErrorActionPreference = 'Continue'
    & $python $script run --repo $RepoRoot >> $log 2>&1
    $result = $LASTEXITCODE
} finally { $ErrorActionPreference = $oldPreference }
exit $result
