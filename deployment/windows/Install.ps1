$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$env:PYTHONIOENCODING = 'utf-8'
function Invoke-Docker {
    & docker @args
    if ($LASTEXITCODE -ne 0) { throw "Docker command failed (exit $LASTEXITCODE). Installation stopped; no existing data will be removed." }
}
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw 'Install Docker Desktop, select Linux containers, start Docker and retry.' }
$dockerOS = & docker info --format '{{.OSType}}'
if ($LASTEXITCODE -ne 0 -or $dockerOS -ne 'linux') { throw 'Docker Desktop must be running in Linux containers mode.' }
$existing = & docker ps -aq --filter 'label=com.docker.compose.project=digital-scientist-izk'
if ($LASTEXITCODE -ne 0) { throw 'Cannot inspect Docker containers.' }
if ($existing) { throw 'This installation already has containers. Use Start.cmd. Reinstalling over existing data is not allowed.' }
foreach ($port in @(8000, 5173)) {
    $probe = New-Object System.Net.Sockets.TcpClient
    try { if ($probe.ConnectAsync('127.0.0.1', $port).Wait(200) -and $probe.Connected) { throw "Port $port is already in use. Stop the other application before installing." } }
    catch [System.AggregateException] { }
    finally { $probe.Dispose() }
}
Write-Host 'Checking archive files...'
$manifest = Get-Content -Raw -Encoding UTF8 manifest.json | ConvertFrom-Json
foreach ($file in $manifest.files) {
    $path = Join-Path $PSScriptRoot $file.path
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Missing backup file: $($file.path)" }
    if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant() -ne $file.sha256) { throw "Backup checksum mismatch: $($file.path)" }
}
if (Test-Path -LiteralPath '.env') { throw '.env already exists. Use Start.cmd for an existing installation; do not overwrite its secrets.' }
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
try {
    $passwordBytes = New-Object byte[] 24; $rng.GetBytes($passwordBytes)
    $password = -join ($passwordBytes | ForEach-Object { $_.ToString('x2') })
    $keyBytes = New-Object byte[] 32; $rng.GetBytes($keyBytes)
    $key = [Convert]::ToBase64String($keyBytes).Replace('+','-').Replace('/','_')
} finally { $rng.Dispose() }
$config = @"
POSTGRES_PASSWORD=$password
DATABASE_URL=postgresql+asyncpg://postgres:$password@db:5432/digital_scientist
LLM_ENCRYPTION_KEY=$key
AI_CONFIG_PATH=private_config/ai-settings.json
AUTH_LOCAL_LOGIN_ENABLED=true
AUTH_LOCAL_LOGIN_USERNAME=
AUTH_COOKIE_SECURE=false
AUTH_ALLOWED_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
CELERY_BROKER_URL=redis://redis:6379/0
UPLOAD_DIR=uploads
EMBEDDING_MODEL_NAME=intfloat/multilingual-e5-base
EMBEDDING_CPU_THREADS=2
RERANKER_MODEL_NAME=BAAI/bge-reranker-v2-m3
RERANKER_CPU_THREADS=4
RERANKER_MAX_LENGTH=768
RERANKER_TOP_K=6
PDF_OCR_CACHE_ENABLED=true
LLM_LOCAL_FALLBACK_ENABLED=false
"@
[System.IO.File]::WriteAllText((Join-Path $PSScriptRoot '.env'), $config, (New-Object System.Text.UTF8Encoding($false)))
New-Item -ItemType Directory -Force -Path 'project/backend/private_config' | Out-Null
Write-Host 'Loading application images (may take several minutes)...'
Invoke-Docker image load --input images.tar
Invoke-Docker compose -f compose.yaml up -d --wait db redis
$tables = & docker compose -f compose.yaml exec -T db psql -U postgres -d digital_scientist -At -c "SELECT count(*) FROM information_schema.tables WHERE table_schema='public';"
if ($LASTEXITCODE -ne 0 -or [int]$tables -ne 0) { throw 'Restore requires a NEW EMPTY database. Nothing will be overwritten.' }
Invoke-Docker compose -f compose.yaml cp database.dump db:/tmp/institute.dump
Invoke-Docker compose -f compose.yaml exec -T db pg_restore -U postgres -d digital_scientist --no-owner --no-acl --exit-on-error /tmp/institute.dump
Invoke-Docker compose -f compose.yaml run --rm --no-deps backend alembic upgrade head
Invoke-Docker compose -f compose.yaml run --rm --no-deps -e PYTHONPATH=/app backend python /transfer-tools/verify_archive.py
Invoke-Docker compose -f compose.yaml run --rm --no-deps backend python -m app.scripts.ensure_institute_admin
Invoke-Docker compose -f compose.yaml up -d
Write-Host 'Waiting for application...'
$ready = $false
for ($attempt=0; $attempt -lt 60; $attempt++) {
    try { $health=Invoke-RestMethod -Uri 'http://127.0.0.1:8000/health' -TimeoutSec 3; if ($health.status -eq 'ok') { $ready=$true; break } } catch { }
    Start-Sleep -Seconds 2
}
if (-not $ready) { throw 'Application did not become ready. Run docker compose -f compose.yaml logs backend.' }
Write-Host 'Installed. Open http://localhost:5173, select izk-admin and sign in without a password. Configure project AI once in administrator settings.'
Start-Process 'http://localhost:5173'
