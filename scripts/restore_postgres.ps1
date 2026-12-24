<#
.SYNOPSIS
    Restaura um backup PostgreSQL gerado por scripts\backup_postgres.ps1.

.DESCRIPTION
    O backup é um dump SQL puro (pg_dump --file). A restauração roda via psql com
    ON_ERROR_STOP=1 interrompe em erro; comandos anteriores podem estar confirmados.
    Refaça e valide o destino parcial. Use -CreateTarget para criar o banco antes
    de restaurar — recomendado para validar em um banco descartável, NUNCA por cima
    do banco de produção.

    SEGURANCA: a senha do banco NUNCA vai na linha de comando (o argv de um processo
    e visivel via Get-CimInstance Win32_Process / Sysmon). O DSN de destino e
    decomposto e seus componentes vao para variaveis de ambiente do processo
    (PGHOST/PGPORT/PGUSER/PGDATABASE e PGPASSWORD), lidas pelo libpq e descartadas ao fim.

.PARAMETER BackupPath
    Caminho para a pasta postgresql-<timestamp> ou diretamente para o arquivo .sql.

.PARAMETER TargetDatabaseUrl
    URL do banco de DESTINO (ex.: postgresql://postgres:senha@localhost:5432/restore_check).

.PARAMETER CreateTarget
    Cria o banco de destino antes de restaurar (falha se já existir).

.EXAMPLE
    .\scripts\restore_postgres.ps1 -BackupPath backups\postgresql-20260529-020020 `
        -TargetDatabaseUrl "postgresql://postgres:senha@localhost:5432/restore_check" -CreateTarget
#>
param(
    [Parameter(Mandatory = $true)][string]$BackupPath,
    [Parameter(Mandatory = $true)][string]$TargetDatabaseUrl,
    [switch]$CreateTarget
)

$ErrorActionPreference = "Stop"

# Resolve o arquivo .sql: aceita a pasta do backup ou o arquivo diretamente.
if (Test-Path $BackupPath -PathType Container) {
    $dumpPath = Join-Path $BackupPath "backup_postgresql.sql"
} else {
    $dumpPath = $BackupPath
}
if (-not (Test-Path $dumpPath -PathType Leaf)) {
    throw "Dump nao encontrado em: $dumpPath"
}

function Find-PgTool([string]$name) {
    $tool = Get-Command "$name.exe" -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Source
    if (-not $tool) {
        $tool = Get-ChildItem "C:\Program Files\PostgreSQL" -Recurse -Filter "$name.exe" -ErrorAction SilentlyContinue |
            Sort-Object FullName -Descending | Select-Object -First 1 -ExpandProperty FullName
    }
    if (-not $tool) { throw "$name.exe nao encontrado." }
    return $tool
}

# Decompoe o DSN de destino em variaveis do libpq, sem expor a senha em argv.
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

$psql = Find-PgTool "psql"

try {
    Set-LibpqEnvFromUrl $TargetDatabaseUrl

    if ($CreateTarget) {
        $createdb = Find-PgTool "createdb"
        if ([string]::IsNullOrWhiteSpace($env:PGDATABASE)) {
            throw "URL de destino sem nome de banco."
        }
        Write-Output "Criando banco de destino '$($env:PGDATABASE)'..."
        # Nome do banco (nao e segredo) como argumento; conexao de manutencao e
        # credenciais vem do ambiente. maintenance-db=postgres nao expoe senha.
        & $createdb "--maintenance-db=postgres" $env:PGDATABASE
        if ($LASTEXITCODE -ne 0) { throw "createdb falhou com codigo $LASTEXITCODE." }
    }

    Write-Output "Restaurando $dumpPath em $($env:PGDATABASE) ..."
    # Conexao vem do ambiente (PG*); nenhuma URL/senha em argv.
    & $psql --set=ON_ERROR_STOP=1 --quiet "--file=$dumpPath"
    if ($LASTEXITCODE -ne 0) { throw "psql restore falhou com codigo $LASTEXITCODE." }
}
finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
}

Write-Output "Restore concluido com sucesso."
Write-Output "Lembre-se: o dump NAO inclui APP_SECRET_KEY/data\app_secret.key nem exports/."
Write-Output "Sem a mesma chave/contexto DPAPI, os campos cifrados (enc:v2:...) nao decifram."
