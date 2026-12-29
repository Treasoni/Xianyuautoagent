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
  # Playwright's hook collects its driver tree. Check the installed wheel first,
  # and keep Node byte-identical to the release wheel. No browser installation.
  .\.venv\Scripts\python.exe -X utf8 scripts/build-check.py --driver
  if ($LASTEXITCODE) {throw "Unexpected Playwright installation"}
  .\.venv\Scripts\python.exe -m PyInstaller --clean --noconfirm --onedir --noupx --distpath $output --name Yuban --python-option "X utf8" --specpath build --paths . --add-data "$root\web\dist;web/dist" --hidden-import playwright.async_api --hidden-import sqlalchemy.dialects.sqlite --hidden-import uvicorn.protocols.http.h11_impl --hidden-import uvicorn.lifespan.on --hidden-import uvicorn.loops.asyncio --collect-data alembic launcher.py
  if ($LASTEXITCODE) {throw "Package failed"}
  $folder = Join-Path $output 'Yuban'
  Copy-Item -LiteralPath README.md -Destination $folder
  $docs = New-Item -ItemType Directory -Path (Join-Path $folder 'docs') -Force
  Copy-Item -LiteralPath docs/assist-guide.md,docs/personal-seller.md,docs/reconcile.md,docs/vault.md,docs/duty.md,docs/login.md,docs/live.md,docs/reception.md,docs/fulfillment.md -Destination $docs.FullName
  Copy-Item -LiteralPath docs/assist-guide.md -Destination (Join-Path $folder 'QuickStart.txt')
  $zip = Join-Path $output 'Yuban-Windows-x64.zip'
  Compress-Archive -LiteralPath $folder -DestinationPath $zip -Force
  .\.venv\Scripts\python.exe -X utf8 scripts/build-check.py --zip $zip
  if ($LASTEXITCODE) {throw "Windows ZIP validation failed"}
} finally { Pop-Location }
