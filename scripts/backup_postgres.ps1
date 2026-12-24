<#
.SYNOPSIS
    Backup do banco PostgreSQL do Presença Clínica (gera dump SQL puro).

.DESCRIPTION
    Gera um dump SQL puro (pg_dump --file) restaurável com psql.

    IMPORTANTE: o dump cobre APENAS o banco PostgreSQL. NAO inclui APP_SECRET_KEY/
    data\app_secret.key nem exports/. Faça backup desses itens separadamente — sem a
    mesma chave/contexto DPAPI, os campos cifrados (enc:v2:...) nao decifram.

    SEGURANCA: a senha do banco NUNCA vai na linha de comando (o argv de um processo
    e visivel via Get-CimInstance Win32_Process / Sysmon). O DSN e decomposto e os
    componentes vao para variaveis de ambiente do processo (PGHOST/PGPORT/PGUSER/
    PGDATABASE e PGPASSWORD), lidas pelo libpq e descartadas ao fim. Recomenda-se que
    o diretorio de backup fique em volume com ACL restrita (ver recomendacoes de
    seguranca) — este script nao reforca ACL por si.
#>
param(
    [string]$BackupRoot = "backups"
)

$ErrorActionPreference = "Stop"

$databaseUrl = [Environment]::GetEnvironmentVariable("PRESENCA_DATABASE_URL", "Process")
if ([string]::IsNullOrWhiteSpace($databaseUrl)) {
    $databaseUrl = [Environment]::GetEnvironmentVariable("PRESENCA_DATABASE_URL", "User")
}
if ([string]::IsNullOrWhiteSpace($databaseUrl)) {
    throw "PRESENCA_DATABASE_URL nao configurado."
}

# Decompoe o DSN em variaveis do libpq, sem expor a senha em argv.
function Set-LibpqEnvFromUrl([string]$url) {
    $uri = [System.Uri]$url
    $userInfo = $uri.UserInfo.Split(":", 2)
    $env:PGUSER = [System.Uri]::UnescapeDataString($userInfo[0])
    if ($userInfo.Count -gt 1) {
        $env:PGPASSWORD = [System.Uri]::UnescapeDataString($userInfo[1])
    }
    $env:PGHOST = $uri.Host
    $env:PGPORT = if ($uri.Port -ge 0) { $uri.Port } else { 5432 }
    $env:PGDATABASE = [System.Uri]::UnescapeDataString($uri.AbsolutePath.TrimStart("/"))
}

$projectRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$target = Join-Path $projectRoot (Join-Path $BackupRoot "postgresql-$timestamp")
New-Item -ItemType Directory -Path $target -Force | Out-Null

$pgDump = Get-Command pg_dump.exe -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Source
if (-not $pgDump) {
    $pgDump = Get-ChildItem "C:\Program Files\PostgreSQL" -Recurse -Filter pg_dump.exe -ErrorAction SilentlyContinue |
        Sort-Object FullName -Descending |
        Select-Object -First 1 -ExpandProperty FullName
}
if (-not $pgDump) {
    throw "pg_dump.exe nao encontrado."
}

$dumpPath = Join-Path $target "backup_postgresql.sql"
try {
    Set-LibpqEnvFromUrl $databaseUrl
    # Conexao vem do ambiente (PG*); nenhuma URL/senha em argv.
    & $pgDump "--file=$dumpPath"
    if ($LASTEXITCODE -ne 0) {
        throw "pg_dump falhou com codigo $LASTEXITCODE."
    }
}
finally {
    # Remove o segredo do ambiente do processo assim que possivel.
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
}

Write-Output $target
Write-Output "Backup inclui somente o dump PostgreSQL. Guarde APP_SECRET_KEY/data\app_secret.key e exports/ em cofres separados."
