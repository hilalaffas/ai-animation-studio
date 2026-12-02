<#
  One-command local start for Windows PowerShell.
    .\scripts\start.ps1            # real providers from .env
    .\scripts\start.ps1 -Mock      # free offline dry run (no API keys, no quota)
    .\scripts\start.ps1 -NoWeb     # backend only
  Never prints .env values. Never runs "docker compose down -v".
#>
param([switch]$Mock, [switch]$NoWeb)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

if (-not (Test-Path .env)) {
  Copy-Item .env.example .env
  Write-Host "Created .env from .env.example. Edit it (passwords, GEMINI_API_KEY, Cloudflare keys), then run this script again." -ForegroundColor Yellow
  exit 1
}
if ($Mock) {
  $env:AI_PROVIDER = "mock"; $env:IMAGE_PROVIDER = "mock"; $env:TTS_PROVIDER = "mock"
  $env:AI_MAX_REQUESTS_PER_MINUTE = "100"; $env:AI_MAX_REQUESTS_PER_DAY = "1000"; $env:AI_PROJECT_MAX_REQUESTS_PER_DAY = "1000"
  Write-Host "MOCK MODE: AI/image/voice are fake placeholders, no quota is used." -ForegroundColor Cyan
}
docker compose config --quiet
docker compose --profile animation up -d --build db rustfs api animation-worker
Write-Host "Waiting for the API ..."
for ($i = 0; $i -lt 40; $i++) {
  try { Invoke-RestMethod http://localhost:8000/health | Out-Null; break } catch { Start-Sleep 2 }
}
python tools/studio.py check
if (-not $NoWeb) {
  Push-Location apps/web
  if (-not (Test-Path node_modules)) { npm install }
  Start-Process powershell -ArgumentList "-NoExit", "-Command", "npm run dev"
  Pop-Location
  Write-Host "Dashboard: http://localhost:3000   API docs: http://localhost:8000/docs"
}
