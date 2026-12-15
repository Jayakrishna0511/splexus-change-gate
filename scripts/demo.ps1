# Demo: runs every test suite, then one scenario with a real container restart.
#   powershell -ExecutionPolicy Bypass -File scripts\demo.ps1
#
# It uses its own Docker project (changegate-demo), port and volume, so it never
# touches the data of a service started with a plain "docker compose up".
param([int]$Port = 8090, [int]$Pause = 3)

Set-Location (Join-Path $PSScriptRoot "..")
$env:GATE_PORT = $Port
$url = "http://localhost:$Port"
$scenario = "sample_data/scenarios/s02_tiers.json"
$project = "changegate-demo"

function Show-Step($text) {
    Start-Sleep -Seconds $Pause
    Write-Host ""
    Write-Host "=== $text" -ForegroundColor Cyan
}

function Invoke-Shown($command) {
    Write-Host "> $command" -ForegroundColor Yellow
    Invoke-Expression $command
}

function Wait-ForGate {
    # Any HTTP answer, even a 404, means the service is up.
    for ($i = 0; $i -lt 60; $i++) {
        try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 "$url/" | Out-Null; return }
        catch { if ($_.Exception.Response) { return } }
        Start-Sleep -Milliseconds 500
    }
    throw "The Change Gate did not start on $url"
}

Write-Host "CHANGE GATE: tests, then one scenario with a restart" -ForegroundColor Green

Show-Step "1. All tests of the application"
Invoke-Shown "python -m unittest discover -s tests"

Show-Step "2. Legacy defects: the ORIGINAL code must fail all 7 tests"
$env:LEGACY_TARGET = "original"
Write-Host "> python -m unittest legacy/test_defects.py   (LEGACY_TARGET=original, summary only)" -ForegroundColor Yellow
cmd /c "python -m unittest legacy/test_defects.py 2>&1" | Select-String "^(FAIL:|Ran|FAILED|OK)" | ForEach-Object { ($_.Line -split " \(legacy")[0] }

Show-Step "3. Legacy defects: the FIXED code must pass"
$env:LEGACY_TARGET = "fixed"
Invoke-Shown "python -m unittest legacy/test_defects.py"

Show-Step "4. Start the service in Docker with empty data"
docker compose -p $project down -v --remove-orphans 2>$null
Invoke-Shown "docker compose -p $project up -d --build --quiet-pull"
Wait-ForGate

Show-Step "5. Scenario s02, events 1 to 30"
Invoke-Shown "python scripts/play.py $scenario --url $url --to 30 --brief"

Show-Step "6. RESTART the container in the middle of the scenario"
Invoke-Shown "docker compose -p $project restart"
Wait-ForGate

Show-Step "7. Continue with events 31 to 37: approvals and graph survived"
Invoke-Shown "python scripts/play.py $scenario --url $url --from 31 --brief"

Show-Step "8. Send old event 31 again: same stored answer, although the change runs now"
Invoke-Shown "python scripts/play.py $scenario --url $url --from 31 --to 31 --brief"

Show-Step "Done. Removing the demo container"
docker compose -p $project down -v --rmi local
Write-Host "FINISHED" -ForegroundColor Green
