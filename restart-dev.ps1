Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path

powershell -ExecutionPolicy Bypass -File "$root\stop-dev.ps1"
Start-Sleep -Seconds 1

Start-Process powershell -ArgumentList "-ExecutionPolicy Bypass -File `"$root\start-backend.ps1`""
Start-Process powershell -ArgumentList "-ExecutionPolicy Bypass -File `"$root\start-frontend.ps1`""

# 等待后端就绪
$deadline = (Get-Date).AddSeconds(25)
$ok = $false
while ((Get-Date) -lt $deadline) {
  try {
    $resp = Invoke-RestMethod -Uri "http://127.0.0.1:8010/health" -Method Get -TimeoutSec 2
    if ($resp.ok -eq $true) {
      $ok = $true
      break
    }
  } catch {}
  Start-Sleep -Milliseconds 600
}

if ($ok) {
  Write-Host "Backend ready: http://127.0.0.1:8010"
} else {
  Write-Host "Backend start requested, but health check not ready yet."
}
Write-Host "Frontend: http://localhost:5173 (or next available port)"
