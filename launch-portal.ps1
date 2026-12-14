# NEXTEST AI - Portal Launcher (PowerShell; works with paths containing apostrophes)
$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
Set-Location -LiteralPath $projectRoot

Write-Host ""
Write-Host "  ============================================================"
Write-Host "    NEXTEST AI - Connected Portal"
Write-Host "  ============================================================"
Write-Host ""

# Docker running?
try {
    docker info | Out-Null
} catch {
    Write-Host "Docker is not running. Start Rancher Desktop, then run this script again."
    Write-Host "Or run:  & 'C:\Program Files\Rancher Desktop\resources\resources\win32\bin\rdctl.exe' start"
    Read-Host "Press Enter to exit"
    exit 1
}

Write-Host "Starting full stack..."

# Build docker-compose path in a way that works on older Windows PowerShell versions
$dockerComposePath = Join-Path $projectRoot "docker-compose.yml"
& docker compose -f $dockerComposePath up -d --build
if ($LASTEXITCODE -ne 0) {
    Write-Host "Failed to start containers."
    Write-Host ""
    Write-Host "Open manually:  http://localhost:5174"
    Read-Host "Press Enter to exit"
    exit 1
}

Write-Host ""
Write-Host "Waiting for frontend (up to 90 seconds)..."
$url = "http://localhost:5174"
$ready = $false
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Seconds 3
    try {
        $r = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 5 -ErrorAction SilentlyContinue
        if ($r.StatusCode -eq 200) { $ready = $true; break }
    } catch {}
}
if (-not $ready) { Write-Host "Frontend may still be starting. Opening browser anyway." }

Write-Host ""
Write-Host "  ============================================================"
Write-Host "    PORTAL URL (open in your browser)"
Write-Host "  ============================================================"
Write-Host ""
Write-Host "      $url"
Write-Host ""
Write-Host "  ============================================================"
Write-Host ""
Write-Host "Opening browser..."
try {
    Start-Process $url
    Write-Host "Browser should open shortly."
} catch {
    Write-Host "Could not start browser. Copy this URL:  $url"
}
Write-Host ""
Write-Host "Backend API:  http://localhost:3001/api"
Write-Host "AI Engine:    http://localhost:8000"
Write-Host ""
Read-Host "Press Enter to close (services keep running)"
