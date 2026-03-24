Set-StrictMode -Version Latest
$ErrorActionPreference = "SilentlyContinue"

$patterns = @(
  "uvicorn app.main:app",
  "start-backend.ps1",
  "start-frontend.ps1",
  "vite"
)

$targets = Get-CimInstance Win32_Process | Where-Object {
  $cmd = $_.CommandLine
  if (-not $cmd) { return $false }
  foreach ($p in $patterns) {
    if ($cmd -match [Regex]::Escape($p)) { return $true }
  }
  return $false
}

foreach ($p in $targets) {
  Stop-Process -Id $p.ProcessId -Force
}

# 兜底：按端口清理残留监听进程，避免“看似重启但仍命中旧服务”
$ports = @(8010, 5173, 5174)
foreach ($port in $ports) {
  $pids = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
    Select-Object -ExpandProperty OwningProcess -Unique
  foreach ($pid in $pids) {
    if ($pid -and $pid -ne 0) {
      Stop-Process -Id $pid -Force
    }
  }
}

Write-Host "Stopped processes:" $targets.Count
