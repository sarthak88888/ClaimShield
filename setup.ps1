# One-command setup for Windows:
#   powershell -ExecutionPolicy Bypass -File setup.ps1
Set-Location $PSScriptRoot
$venvPython = ".\.venv\Scripts\python.exe"

if (-not (Test-Path $venvPython)) {
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { Write-Host "Install Python 3.12 first."; exit 1 }
}
& $venvPython -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { Write-Host "Package install failed."; exit 1 }
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
& $venvPython -m pytest -q
if ($LASTEXITCODE -ne 0) { Write-Host "Some tests failed."; exit 1 }

Write-Host ""
Write-Host "Ready. Start the demo with:"
Write-Host "  .\.venv\Scripts\python.exe -m streamlit run app.py"
