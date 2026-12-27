param([switch]$SkipWebBuild)
$ErrorActionPreference="Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $root
try {
  if (-not $SkipWebBuild) {
    npm.cmd --prefix web run build
    if ($LASTEXITCODE) {throw "Web build failed"}
  }
  if (-not (Test-Path web/dist/index.html)) {throw "Missing web dist"}
  New-Item -ItemType Directory -Path build -Force | Out-Null
  .\.venv\Scripts\python.exe -m PyInstaller --clean --noconfirm --onedir --name Yuban --python-option "X utf8" --specpath build --paths . --add-data "$root\web\dist;web/dist" --hidden-import sqlalchemy.dialects.sqlite --hidden-import uvicorn.protocols.http.h11_impl --hidden-import uvicorn.lifespan.on --hidden-import uvicorn.loops.asyncio --collect-data alembic launcher.py
  if ($LASTEXITCODE) {throw "Package failed"}
  Copy-Item -LiteralPath README.md -Destination dist\Yuban\
  Compress-Archive -LiteralPath dist\Yuban -DestinationPath dist\Yuban-Windows-x64.zip -Force
} finally { Pop-Location }
