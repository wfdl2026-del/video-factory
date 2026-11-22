param(
    [Parameter(Mandatory)] [string] $Installer,
    [Parameter(Mandatory)]
    [ValidatePattern('^v\d+\.\d+\.\d+(?:-[A-Za-z0-9.]+)?$')] [string] $Version
)

$ErrorActionPreference = 'Stop'
$setupPath = (Resolve-Path -LiteralPath $Installer).Path
$installed = Join-Path $env:LOCALAPPDATA "Programs\VideoWorkbench\$Version"
$env:VIDEO_WORKBENCH_HOME = Join-Path $env:RUNNER_TEMP 'fresh-video-workbench-data'
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
if (Get-Command python.exe,ffmpeg.exe -ErrorAction SilentlyContinue) {
    throw 'A pre-existing Python or FFmpeg is available in the acceptance PATH.'
}
if (Test-Path -LiteralPath $installed) { throw 'Unexpected pre-existing installation.' }
$setup = Start-Process -FilePath $setupPath -ArgumentList '/S' -WindowStyle Hidden -Wait -PassThru
if ($setup.ExitCode -ne 0) { throw "Installer exit code: $($setup.ExitCode)" }
$python = Join-Path $installed 'runtime\python.exe'
& $python -I -X utf8 (Join-Path $installed 'launch.pyw') --check
if ($LASTEXITCODE) { exit $LASTEXITCODE }
& $python -I -X utf8 (Join-Path $PSScriptRoot 'check_installed_draft.py') $installed (Join-Path $env:RUNNER_TEMP 'draft-fixture')
exit $LASTEXITCODE
