# One-command environment setup for Astro Thesaurus v2.2 (Windows).
# Run from the project folder:  powershell -ExecutionPolicy Bypass -File setup.ps1
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

Write-Host '== Checking prerequisites =='
$python = $null
foreach ($candidate in @(@('py', '-3'), @('python'))) {
    if (-not (Get-Command $candidate[0] -ErrorAction SilentlyContinue)) { continue }
    $prefix = @($candidate | Select-Object -Skip 1)
    & $candidate[0] @prefix -c 'import sys; sys.exit(sys.version_info < (3, 11))'
    if ($LASTEXITCODE -eq 0) { $python = $candidate; break }
}
if (-not $python) {
    Write-Host 'ERROR: Python 3.11 or newer was not found. Install it from https://www.python.org/downloads/'
    exit 1
}
$prefix = @($python | Select-Object -Skip 1)
& $python[0] @prefix --version

if (Get-Command ollama -ErrorAction SilentlyContinue) {
    Write-Host 'Ollama: found'
} else {
    Write-Host 'WARNING: Ollama not found. Built-in scenarios work without it; written chat answers'
    Write-Host '         and free-form scenarios need it: https://ollama.com/download'
}

Write-Host "`n== Setting up Python virtual environment (.venv) =="
& $python[0] @prefix -m venv .venv
if ($LASTEXITCODE -ne 0) { exit 1 }
$venv = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
& $venv -m pip install --upgrade pip -q
& $venv -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { Write-Host 'ERROR: installing the packages failed.'; exit 1 }

Write-Host "`n== Verifying project modules import correctly =="
& $venv -c 'import websocket_server, api_server, chat_service, ai_scenario_generator, rebuild_balanced'
if ($LASTEXITCODE -ne 0) { Write-Host 'ERROR: the project modules could not be imported.'; exit 1 }

Write-Host "`n== Done =="
Write-Host 'Next steps:'
Write-Host '  1. ollama pull llama3.1                              (if not already pulled)'
Write-Host '  2. .venv\Scripts\python.exe rebuild_balanced.py      (builds chroma_db, one-time)'
Write-Host '  3. .venv\Scripts\python.exe websocket_server.py'
Write-Host '  4. open http://localhost:8000'
