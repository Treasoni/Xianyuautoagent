param([switch]$SkipWebBuild, [switch]$Versioned)
$ErrorActionPreference="Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $root
try {
  if (-not $SkipWebBuild) {
    npm.cmd --prefix web run build
    if ($LASTEXITCODE) {throw "Web build failed"}
  }
  if (-not (Test-Path web/dist/index.html)) {throw "Missing web dist"}
  $output = Join-Path $root 'dist'
  if ($Versioned) {
    $version = (Get-Content -LiteralPath web/package.json -Raw | ConvertFrom-Json).version
    if ($version -notmatch '^[0-9]+\.[0-9]+\.[0-9]+$') {throw "Invalid version"}
    $output = Join-Path $output "v$version"
  }
  New-Item -ItemType Directory -Path build -Force | Out-Null
  .\.venv\Scripts\python.exe -m PyInstaller --clean --noconfirm --onedir --distpath $output --name Yuban --python-option "X utf8" --specpath build --paths . --add-data "$root\web\dist;web/dist" --hidden-import sqlalchemy.dialects.sqlite --hidden-import uvicorn.protocols.http.h11_impl --hidden-import uvicorn.lifespan.on --hidden-import uvicorn.loops.asyncio --collect-data alembic launcher.py
  if ($LASTEXITCODE) {throw "Package failed"}
  $folder = Join-Path $output 'Yuban'
  Copy-Item -LiteralPath README.md -Destination $folder
  $docs = New-Item -ItemType Directory -Path (Join-Path $folder 'docs') -Force
  Copy-Item -LiteralPath docs/assist-guide.md,docs/personal-seller.md,docs/reconcile.md,docs/vault.md,docs/duty.md -Destination $docs.FullName
  Copy-Item -LiteralPath docs/assist-guide.md -Destination (Join-Path $folder 'QuickStart.txt')
  Compress-Archive -LiteralPath $folder -DestinationPath (Join-Path $output 'Yuban-Windows-x64.zip') -Force
} finally { Pop-Location }
