param(
    [switch]$Local
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $RepoRoot
try {
    if ($Local) {
        $VenvVoiceguard = Join-Path $RepoRoot ".venv\Scripts\voiceguard.exe"
        if (-not (Test-Path $VenvVoiceguard)) {
            throw "Local virtual environment not found at $VenvVoiceguard. Run 'py -3.12 -m uv sync --locked --group dev' first."
        }
        $GeneratedDir = Join-Path $RepoRoot "data\generated"
        New-Item -ItemType Directory -Force -Path $GeneratedDir | Out-Null
        $DbPath = Join-Path $GeneratedDir "voiceguard-local-run.sqlite3"
        $WalPath = "$DbPath-wal"
        $ShmPath = "$DbPath-shm"
        Remove-Item -Path $DbPath, $WalPath, $ShmPath -Force -ErrorAction SilentlyContinue
        $ReportPath = Join-Path $GeneratedDir "phase11_local_audit_report.json"

        $sw = [System.Diagnostics.Stopwatch]::StartNew()
        & $VenvVoiceguard batch-audit `
            --input "data\sample\phase5_calls.jsonl" `
            --policy "data\policies\demo-v1.1.0.json" `
            --database $DbPath `
            --output $ReportPath
        $exitCode = $LASTEXITCODE
        $sw.Stop()

        Write-Host ("Local batch audit finished in {0:N3} s with exit code {1} (2 = expected FAIL finding in sample dataset)." -f $sw.Elapsed.TotalSeconds, $exitCode)
        Write-Host ("Audit report written to: {0}" -f $ReportPath)
        exit $exitCode
    }

    $pythonLauncher = Get-Command py -ErrorAction SilentlyContinue
    if (-not $pythonLauncher) {
        throw "The Python Launcher for Windows is required to run Python 3.12.10."
    }

    & $pythonLauncher.Source -3.12 (Join-Path $PSScriptRoot "run_docker.py")
    $code = $LASTEXITCODE
    if ($code -eq 127) {
        Write-Host "Docker CLI is not available on this Windows host. Use '.\scripts\run.ps1 -Local' to execute the local sample audit workflow without Docker." -ForegroundColor Yellow
    }
    exit $code
}
finally {
    Pop-Location
}
